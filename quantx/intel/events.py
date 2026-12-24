"""Company filings and policy decisions: what happened, how prices moved, and what followed similar events before.

Filings come from NSE with their publication time. The reaction is the first session that could respond: the same day
if published before the 15:30 close, otherwise the next one. What happened later is measured from the open after that
session, which is the first price anyone could have used after seeing the reaction, against the average NIFTY 200 share.
"""
from __future__ import annotations

import html
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from ..costs import DELIVERY
from ..scanner import MIN_T, TICKET
from ..validation import block_score
from .assess import MIN_BLOCKS, Assessment, ruling
from .sources import DIR, IST, Fetcher, stamp

STORE = DIR / "filings"
URL = "https://www.nseindia.com/api/corporate-announcements"
FIRST = datetime(2017, 1, 1, tzinfo=IST)
AHEAD = (5, 20, 60)
KEEP = ["time", "desc", "text", "link"]
# First match wins. Matched on NSE's own category, and on the filing's one-line summary where the category is general.
KINDS = [
    ("Results", r"financial result|integrated filing- financial", r"outcome of board meeting.*financial result|submitted.*financial results"),
    ("Order win", r"bagging|receiving of order|award of order|order.*contract", r"bagged|has received (?:an |a )?(?:new )?(?:order|contract)"),
    ("Bonus or split", r"^bonus|stock split|sub-?division|face value", r"bonus (?:issue|shares|equity)|stock split|sub-?division"),
    ("Buyback", r"buy ?back", r"buy-?back of"),
    ("Acquisition", r"acquisition", None),
    ("Fund raising", r"fund rais|raising of funds|qualified institution|preferential|rights issue", None),
    ("Regulatory order", r"action\(s\)|orders? passed|fraud|penalt", r"penalty (?:of|imposed)|show cause"),
    ("Legal dispute", r"litigation|dispute", None),
    ("Credit rating", r"credit rating", None),
    ("Management change", r"change in (?:management|director)|resignation|cessation|appointment", None),
    ("New capacity", r"capacity|commencement of commercial", None),
]


def kind(desc: str, text: str) -> str | None:
    d, t = desc.lower(), f"{desc} {text}".lower()
    if re.search(r"auditor|chartered accountant|\bsca\b|secretarial", t):      # routine appointments, not management
        return None
    for name, a, b in KINDS:
        if re.search(a, d) or (b and re.search(b, t)):
            return name
    return None


def _rows(items: list[dict]) -> pd.DataFrame:
    out = []
    for x in items:
        link = x.get("attchmntFile") or ""
        out.append({"symbol": x["symbol"], "time": pd.Timestamp(datetime.strptime(x["an_dt"], "%d-%b-%Y %H:%M:%S")), "desc": x.get("desc") or "",
                    "text": " ".join((x.get("attchmntText") or "").split())[:240], "link": link if link.startswith("https://") else ""})
    return pd.DataFrame(out, columns=["symbol", *KEEP])


def filings(f: Fetcher, symbol: str, now: datetime) -> pd.DataFrame:
    """One company's filings since 2017. The history is downloaded once; later calls ask only for newer ones."""
    STORE.mkdir(parents=True, exist_ok=True)
    p = STORE / f"{re.sub(r'[^A-Za-z0-9]', '_', symbol)}.csv.gz"
    old = pd.read_csv(p, parse_dates=["time"], keep_default_na=False, compression="gzip") if p.exists() else None
    made = datetime.fromtimestamp(p.stat().st_mtime, IST) if p.exists() else FIRST
    if old is not None and now - made < timedelta(hours=6):
        return old
    r = f.http.get(URL, params={"index": "equities", "symbol": symbol, "from_date": f"{made - timedelta(days=2):%d-%m-%Y}", "to_date": f"{now:%d-%m-%Y}"}, timeout=90)
    if r.status_code != 200:
        if old is not None:
            return old
        raise RuntimeError(f"NSE filings for {symbol}: HTTP {r.status_code}")
    new = _rows([x for x in r.json() if x["symbol"] == symbol])[KEEP]
    d = new if old is None else pd.concat([old, new])
    d = d.drop_duplicates(["time", "desc", "text"]).sort_values("time").reset_index(drop=True)
    tmp = p.with_suffix(".tmp")
    d.to_csv(tmp, index=False, compression="gzip")
    tmp.replace(p)
    return d


def collect(f: Fetcher, symbols: list[str], now: datetime | None = None, say=lambda _: None) -> tuple[pd.DataFrame, list[str]]:
    now, failed = now or datetime.now(IST), []

    def one(s):
        try:
            return filings(f, s, now).assign(symbol=s)
        except Exception as e:      # one company's failure must not lose the rest; it is listed
            failed.append(f"{s}: {type(e).__name__}")
            return None
    with ThreadPoolExecutor(3) as pool:
        got = []
        for i, d in enumerate(pool.map(one, symbols)):
            got += [d] if d is not None and len(d) else []
            if i % 50 == 49:
                say(f"{i + 1} companies")
    d = pd.concat(got, ignore_index=True)
    d["kind"] = [kind(a, b) for a, b in zip(d["desc"], d["text"])]
    return d, failed


def reaction_row(dates: pd.DatetimeIndex, when: pd.Timestamp) -> int:
    """Row of the first session able to respond. len(dates) means it has not happened yet."""
    day = when.normalize()
    after = when - day >= pd.Timedelta(hours=15, minutes=30)
    return int(dates.searchsorted(day, side="right" if after else "left"))


def study(d: pd.DataFrame, p) -> tuple[pd.DataFrame, list[dict]]:
    """Every classified event of an index member at the time, and the average outcome by kind."""
    d = d.dropna(subset=["kind"]).sort_values("time")
    r = p.returns
    over = r.sub(r.where(p.member).mean(axis=1), axis=0)
    sigma = over.rolling(60, min_periods=40).std().shift()
    close, open_ = p.close.ffill(), p.open
    later = {}
    for h in AHEAD:
        x = close.shift(-h) / open_.shift(-1) - 1
        x.iloc[len(x) - h:] = np.nan
        later[h] = x.sub(x.where(p.member).mean(axis=1), axis=0).to_numpy(float)
    O, Z, M = over.to_numpy(float), (over / sigma).to_numpy(float), p.member.to_numpy(bool)
    adv, vol = p.turnover.rolling(20).mean().to_numpy(float), r.rolling(20).std().to_numpy(float)
    at = {s: j for j, s in enumerate(p.symbols)}
    rows, last = [], {}
    for x in d.itertuples():
        j, i = at.get(x.symbol), reaction_row(p.dates, x.time)
        if j is None or i < 61 or (i < len(p.dates) and not M[i, j]):
            continue
        if i - last.get((x.symbol, x.kind), -99) < 5:       # follow-ups to the same news
            continue
        last[x.symbol, x.kind] = i
        seen = i < len(p.dates)
        rows.append({"symbol": x.symbol, "kind": x.kind, "time": x.time, "text": x.text, "link": x.link, "row": i, "reaction": O[i, j] if seen else np.nan, "z": Z[i, j] if seen else np.nan,
                     "cost": DELIVERY.round_trip(TICKET, adv[i, j], vol[i, j]) if seen else np.nan, **{f"after{h}": later[h][i, j] if seen else np.nan for h in AHEAD}})
    e = pd.DataFrame(rows)
    out = []
    for k, g in e.groupby("kind"):
        for side, x in (("Any reaction", g), ("Rose more than normal", g[g["z"] > 1]), ("Fell more than normal", g[g["z"] < -1])):
            x = x.dropna(subset=["reaction"])
            row = {"kind": k, "side": side, "events": len(x), "typical_move": float(x["reaction"].abs().median()) if len(x) else None}
            for h in AHEAD:
                y = x.dropna(subset=[f"after{h}"])
                daily = (y[f"after{h}"] - y["cost"]).groupby(y["row"]).mean().reindex(range(len(p.dates)))
                row[f"after{h}"] = float(y[f"after{h}"].mean()) if len(y) else None
                row[f"net{h}"], row[f"score{h}"] = (float(daily.mean()), block_score(daily, 3 * h)) if len(y) else (None, None)
                b = daily.to_numpy()[:len(daily) // (3 * h) * 3 * h].reshape(-1, 3 * h)
                row[f"blocks{h}"] = int(np.isfinite(b).any(axis=1).sum())
            action, why = ruling(row["net20"], row["score20"], row["blocks20"])
            # Staying away costs nothing, so lagging is judged before costs; after costs it would look stronger than it is.
            before = x.dropna(subset=["after20"]).groupby("row")["after20"].mean().reindex(range(len(p.dates)))
            row["drift_score"] = block_score(before, 60) if len(x) else None
            lags = row["blocks20"] >= MIN_BLOCKS and row["after20"] < 0 and row["drift_score"] <= -MIN_T
            out.append(row | {"passes": action == "BUY", "lags": bool(lags), "why": why})
    return e, out


def recent(e: pd.DataFrame, results: list[dict], p, sessions: int = 5, most: int = 25) -> list[dict]:
    """The latest events, each with its reaction so far, what followed the same kind of event, and this company's last ones."""
    by = {(x["kind"], x["side"]): x for x in results}
    new = e[e["row"] >= len(p.dates) - sessions].copy()
    new["size"] = new["z"].abs().fillna(0)
    out = []
    for x in new.sort_values(["size", "time"], ascending=False).head(most).itertuples():
        side = "Rose more than normal" if x.z > 1 else "Fell more than normal" if x.z < -1 else "Any reaction"
        past = e[(e["symbol"] == x.symbol) & (e["kind"] == x.kind) & (e["row"] < x.row)].dropna(subset=["after20"]).tail(3)
        out.append({"symbol": x.symbol, "sector": p.sector.get(x.symbol), "kind": x.kind, "time": x.time.tz_localize(IST).isoformat(timespec="minutes"), "text": x.text, "link": x.link or None,
                    "reaction": x.reaction, "z": x.z, "reacted": "Not yet traded" if not np.isfinite(x.z) else "Yes, a large move" if abs(x.z) > 2 else "Yes, a small move" if abs(x.z) > 1 else "No unusual move",
                    "side": side, "record": by.get((x.kind, side)),
                    "examples": [{"date": str(y.time.date()), "reaction": y.reaction, "after20": y.after20} for y in past.itertuples()]})
    return out


def fomc_dates(f: Fetcher) -> list[pd.Timestamp]:
    t = f.get("policy", "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", hours=24).text
    return [pd.Timestamp(x) for x in sorted(set(re.findall(r"monetary(20\d{6})a\.htm", t)))]


def rbi_dates(f: Fetcher, now: datetime) -> list[pd.Timestamp]:
    """Days RBI published a Monetary Policy Committee resolution. Its page shows one financial year at a time."""
    url, p, out = "https://www.rbi.org.in/Scripts/Annualpolicy.aspx", DIR / "rbi_dates.json", set()
    known = json.loads(p.read_text()) if p.exists() else {}
    this = now.year + (now.month > 3)
    page = None
    for y in range(2018, this + 1):
        if str(y) in known and y < this - 1:
            continue
        page = page or f.http.get(url).text
        hidden = {k: html.unescape(v) for k, v in re.findall(r'<input type="hidden" name="([^"]+)" id="[^"]*" value="([^"]*)"', page)}
        r = f.http.post(url, data={**hidden, "hdnYear": str(y), "UsrFontCntr$btn": ""})
        if r.status_code != 200:
            raise RuntimeError(f"RBI: HTTP {r.status_code}")
        t = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style).*?</\1>", " ", r.text))).split())
        parts = re.split(r"\b([A-Z][a-z]{2} \d{2}, 20\d{2})\b", t)
        known[str(y)] = sorted({str(pd.Timestamp(d).date()) for d, body in zip(parts[1::2], parts[2::2]) if re.search(r"Resolution of (?:the )?Monetary Policy Committee", body)})
    p.write_text(json.dumps(known))
    for v in known.values():
        out |= {pd.Timestamp(x) for x in v}
    return sorted(out)


def us_inflation(f: Fetcher) -> dict:
    """US consumer prices over a year, from the Bureau of Labor Statistics."""
    d = f.get("policy", "https://api.bls.gov/publicAPI/v1/timeseries/data/CUUR0000SA0", hours=24)
    x = {(int(r["year"]), int(r["period"][1:])): float(r["value"]) for r in d.json()["Results"]["series"][0]["data"] if r["period"] != "M13" and _is_number(r["value"])}
    y, m = max(k for k in x if (k[0] - 1, k[1]) in x)
    return {"month": f"{y}-{m:02d}", "yearly": x[y, m] / x[y - 1, m] - 1}


def _is_number(x) -> bool:
    try:
        float(x)
        return True
    except ValueError:
        return False


def policy_study(days: list[pd.Timestamp], nifty: pd.Series, same_day: bool) -> dict | None:
    """Size and direction of the NIFTY 50's move on the session that could respond, against ordinary days."""
    r = nifty.pct_change()
    rows = [int(nifty.index.searchsorted(d, side="left" if same_day else "right")) for d in days if nifty.index[1] <= d <= nifty.index[-1]]
    x = r.iloc[sorted({i for i in rows if i < len(r)})]
    if len(x) < 12:
        return None
    rest = r[(r.index >= x.index[0]) & ~r.index.isin(x.index)]
    return {"events": len(x), "from": str(x.index[0].date()), "average_size": float(x.abs().mean()), "ordinary_size": float(rest.abs().mean()), "rose": float((x > 0).mean()), "ordinary_rose": float((rest > 0).mean()),
            "last": [{"date": str(d.date()), "move": float(v)} for d, v in x.tail(5).items()]}


def flows(f: Fetcher) -> dict:
    """Net buying by foreign and domestic institutions on the latest day, Rs crore, provisional."""
    d = f.get("nse_filings", "https://www.nseindia.com/api/fiidiiTradeReact", hours=2)
    r = d.json()
    return {"date": r[0]["date"], "net": {x["category"]: float(x["netValue"]) for x in r}, "stamp": stamp("nse_filings", datetime.strptime(r[0]["date"], "%d-%b-%Y").replace(hour=18), d)}


def calendar(f: Fetcher, members: set[str], today: pd.Timestamp) -> list[dict]:
    """Board meetings companies have announced, NIFTY 200 only."""
    r = f.get("nse_filings", "https://www.nseindia.com/api/event-calendar", hours=12).json()
    out = [{"symbol": x["symbol"], "date": str(datetime.strptime(x["date"], "%d-%b-%Y").date()), "purpose": html.unescape(x["purpose"])} for x in r if x["symbol"] in members]
    return sorted((x for x in out if x["date"] >= str(today.date())), key=lambda x: x["date"])


def assess(results: list[dict], news: list[dict], st: dict) -> list[Assessment]:
    """One verdict per kind of event: is following the reaction worth it after costs?"""
    out = []
    for k in sorted({x["kind"] for x in results}):
        a, up, down = (next(x for x in results if x["kind"] == k and x["side"] == s) for s in ("Any reaction", "Rose more than normal", "Fell more than normal"))
        best = max((a, up, down), key=lambda x: (x["passes"], x["score20"] if x["score20"] is not None and np.isfinite(x["score20"]) else -9))
        now = [x["symbol"] for x in news if x["kind"] == k and (best["side"] == "Any reaction" or x["side"] == best["side"])]
        if not a["events"] or best["net20"] is None:
            continue
        words = {"Any reaction": "after any reaction", "Rose more than normal": "after an unusual rise", "Fell more than normal": "after an unusual fall"}[best["side"]]
        late = [x for x in (down, up, a) if x["lags"]]
        hit = [x["symbol"] for x in news if x["kind"] == k and any(l["side"] in (x["side"], "Any reaction") for l in late)]
        lagging = [f"{x['side']}: these shares went on to lag by {-x['after20']:.2%} over 20 sessions (score {x['drift_score']:.1f}). Showing it now: {', '.join(hit[:8]) or 'none'}." for x in late]
        side = lambda x: f"{x['after20']:+.2%} over 20 sessions and {x['after60']:+.2%} over 60" if x["after20"] is not None and x["after60"] is not None else "unknown"
        out.append(Assessment(
            "Indian shares", f"Buying after news: {k.lower()}", "20 sessions", "BUY" if best["passes"] and now else "AVOID" if hit else "NO-TRADE",
            f"Buying {words} {'passes the test' if best['passes'] else 'has no tested edge'}. {len(now)} {"share shows" if len(now) == 1 else "shares show"} it now{': ' + ', '.join(now[:6]) if now else ''}.",
            support=[f"{a['events']:,} past events. The share usually moved {a['typical_move']:.1%} against the market on the day."],
            against=lagging + ([] if best["passes"] else [f"{best['why']} After costs: {best['net20']:+.2%} over 20 sessions."]),
            scenarios={x: y for x, y in (("After unusual rises, 20 sessions", up["after20"]), ("After unusual falls, 20 sessions", down["after20"])) if y is not None},
            uncertainty=f"Against the average share, before costs: after a rise {side(up)}; after a fall {side(down)}.", costs="Delivery charges, spread and impact are included in the test.",
            entry_exit="Tested as: buy at the open after the reaction, sell 20 sessions later.", invalid_if="The filing is corrected or withdrawn.", stamps=[st]))
    return out

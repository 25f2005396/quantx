"""The daily report: every section with its evidence, sources and times. Research only; it places no orders.

Findings (what the data shows), outlook (what options imply or past outcomes suggest) and transactions (what the
paper account actually did) are kept in separate parts. A section whose source fails says so and the rest still runs.
"""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import numpy as np
import pandas as pd

from .. import DATA, data, market
from ..paper import clean
from ..scanner import MIN_T, Scanner
from . import bonds, derivs, equity, events, fresh, funds, intraday, ipo, options_lab, outlook, portfolio, providers, world
from .assess import Assessment
from .sources import COVERAGE, IST, Fetcher, latest_session_file, stamp

DIR = DATA / "reports"
CASH_FILE = "cm/BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
FO_FILE = "fo/BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"


def company_names(symbols: list[str]) -> dict[str, str]:
    """Short company names for matching headlines, without the legal ending. Without the list, headlines just go untagged."""
    if not (DATA / "nifty200.csv").exists():
        return {}
    d = pd.read_csv(DATA / "nifty200.csv")
    return {s: re.sub(r"\s+(?:Ltd\.?|Limited)$", "", n) for s, n in zip(d["Symbol"], d["Company Name"]) if s in set(symbols)}


def stored_fixes() -> list[dict]:
    """Index closes `fetch` corrected in the stored data."""
    p = DATA / "corrections.json"
    log = json.loads(p.read_text()) if p.exists() else {}
    return [{"date": x["date"], "index": name, "stored": x.get("vendor"), "official": x.get("official")} for k, name in fresh.INDEX_NAMES.items() for x in log.get(k, [])]


def swing(panel, sc: Scanner, st: dict) -> dict:
    """The audited scanner's view, one line per setup. Same bar as the paper desk."""
    t = len(panel.dates) - 1
    found = sc.scan(t)
    typical = float(np.median([sc.cost(s, t) for s in panel.symbols if panel.member[s].iloc[t]]))
    out = []
    for name in sc.fired:
        e = sc.evidence(name, t, typical)
        ok = e["t"] is not None and min(e["net_edge"], e["vs_universe"]) > 0 and e["t"] >= MIN_T
        names = [o["symbol"] for o in found if o["setup"] == name]
        out.append(Assessment(
            "Indian shares", name.replace("_", " ").capitalize() + " setups", "Up to 20 sessions", "WATCH" if ok else "NO-TRADE",
            ("Passes the evidence bar; the paper desk's committee decides on each stock." if ok else "The measured edge is negative or could be luck.") + f" {len(names)} stocks show it now.",
            support=[] if e["t"] is None else [f"{e['events']:,} past signals averaged {e['net_edge']:+.2%} over cash and {e['vs_universe']:+.2%} over the average stock, after costs."],
            against=[] if ok else [f"Score {e['t'] or 0:.1f}; trading needs {MIN_T:g}."], costs=f"About {typical:.2%} for a round trip.",
            entry_exit="Next open; stop 2.5 average ranges below the close, otherwise out after 20 sessions.", invalid_if="The stop is hit.", stamps=[st]))
    return {"assessments": out, "active": [{"symbol": o["symbol"], "setup": o["setup"], "score": o["score"]} for o in found]}


def paper_activity(slug: str) -> list[dict]:
    """What the paper accounts did, read without opening them for writing."""
    import sqlite3
    out = []
    p = DATA / f"paper_{slug}.db"
    if p.exists():
        with sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True) as db:
            tables = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
            if {"fills", "equity"} <= tables:
                n = db.execute("select count(*) from fills").fetchone()[0]     # this account since its last reset
                last = db.execute("select date, equity, invested from equity order by date desc limit 1").fetchone()
                out.append({"account": f"Paper, {slug.replace('nifty', 'NIFTY ')}", "fills": n, "date": last and last[0], "equity": last and last[1], "invested": last and last[2]})
    return out


def build(f: Fetcher | None = None, say=print) -> dict:
    f = f or Fetcher()
    started = time.time()
    panel = data.load("nifty200")
    sc = Scanner(panel)
    cash_rate = float(pd.read_csv(DATA / "rates.csv")["rate"].iloc[-1]) / 100
    bar_time = panel.dates[-1].to_pydatetime().replace(hour=15, minute=30, tzinfo=IST)
    bar = stamp("nse_cash", bar_time) | {"source": "Stored daily bars, checked against NSE"}
    sections, errors = {}, {}
    fixes = []
    try:
        newest, fixes = fresh.repair_index(panel, f)
        newest, gaps = fresh.extend(newest, f, fresh.stored_closes(panel.symbols))
    except Exception as e:     # the stored data is still good; the forecast just starts from an older day
        newest, gaps = panel, [f"The newest prices could not be added: {type(e).__name__}: {e}"]
    day = newest.dates[-1]
    bar_now = stamp("nse_cash", day.to_pydatetime().replace(hour=15, minute=30, tzinfo=IST))
    members = [s for s in panel.symbols if panel.member[s].iloc[-1]]
    names = company_names(members)

    def section(name, make):
        t = time.time()
        try:
            sections[name] = make()
            say(f"  {name}: done in {time.time() - t:.0f} s")
        except Exception as e:     # one failed source must not lose the report; it is shown on the page
            errors[name] = f"{type(e).__name__}: {e}"
            say(f"  {name}: FAILED, {errors[name]}")

    def bond_section():
        day, d = latest_session_file(f, "nse_cash", CASH_FILE)
        rows = bonds.table(bonds.read_zip(d.content), day)
        return {"rows": rows, "assessments": bonds.assess(rows, day, d, cash_rate), "cash_rate": cash_rate, "stamp": stamp("nse_cash", day, d)}

    def options_section():
        day, d = latest_session_file(f, "nse_fo", FO_FILE)
        fo = bonds.read_zip(d.content)
        index = {"NIFTY": panel.index["^NSEI"], "BANKNIFTY": panel.index["^NSEBANK"]}
        rows, out = [], []
        for s in [*index, *(x for x in panel.symbols if panel.member[x].iloc[-1])]:
            c = derivs.chain(fo, s, day, cash_rate)
            if c:
                rv = derivs.realised(index[s] if s in index else panel.close[s])
                rows.append({k: v for k, v in c.items() if k != "smile" or s in index} | {"realised": rv})
                if s in index:
                    out.append(derivs.assess(c, rv, day, d))
        index = newest.index[list(options_lab.SYMBOLS.values())]
        tested = options_lab.summarise(options_lab.history(f, index))
        now, verdicts = options_lab.current(options_lab.snapshot(f, newest.dates[-1]), newest.dates[-1], index, tested, stamp("nse_fo", day, d))
        for r in now:
            r["greeks"] = derivs.position_greeks(r["legs"], r["spot"], (pd.Timestamp(r["expiry"]) - newest.dates[-1]).days, cash_rate)
        return {"rows": rows, "tested": tested, "contracts": now, "assessments": verdicts + out, "stamp": stamp("nse_fo", day, d)}

    def event_section():
        filed, failed = events.collect(f, panel.symbols)
        seen, tested = events.study(filed, newest)
        news = events.recent(seen, tested, newest)
        st = stamp("nse_filings", filed["time"].max().to_pydatetime().replace(tzinfo=IST))
        out = {"recent": news, "tested": tested, "failed": failed, "filings": len(filed), "assessments": events.assess(tested, news, st), "stamp": st, "notes": []}
        nifty = newest.index["^NSEI"]
        extra = {"rbi": lambda: events.policy_study(events.rbi_dates(f, datetime.now(IST)), nifty, True), "fed": lambda: events.policy_study(events.fomc_dates(f), nifty, False),
                 "flows": lambda: events.flows(f), "calendar": lambda: events.calendar(f, set(members), pd.Timestamp(datetime.now(IST).date()))[:20], "us_inflation": lambda: events.us_inflation(f)}
        for k, make in extra.items():
            try:
                out[k] = make()
            except Exception as e:     # shown on the page
                out["notes"].append(f"{k.replace('_', ' ')}: {type(e).__name__}: {e}")
        return out

    def check_section():
        r = fresh.verify(newest, f, panel.dates[-1])
        p = providers.connect(f=f)
        look = members[:: max(len(members) // 8, 1)][:8]
        closes = pd.Series({s: float(v) for s, v in fresh.session_file(f, day)[0]["ClsPric"].reindex(look).items()})
        return r | {"notes": gaps, "index_fixes": stored_fixes() + fixes, "provider": p.name, "quotes": providers.compare(p.quotes(look), closes), "providers": providers.FACTS, "stamp": bar_now, "assessments": []}

    def ipo_section():
        s, now = ipo.study(f, panel.index["^NSEI"]), ipo.current(f)
        return {"study": s, "issues": now, "assessments": [a for i in now for a in ipo.assess(i, s)]}

    def intraday_section():
        s, st = intraday.run(f, data.load("nifty50"))
        return {"study": s, "stamp": st, "assessments": intraday.assess(s, st)}

    def company_section():
        r = equity.run(f, panel)
        year = panel.close.ffill().iloc[-1] / panel.close.ffill().iloc[-248] - 1
        good = [x for x in r["companies"] if not x["flags"] and np.isfinite(x["rank"])][:10]
        bad = [x for x in r["companies"] if equity.severe(x)]
        out = [equity.assess(x, float(year[x["symbol"]]) if np.isfinite(year[x["symbol"]]) else None) for x in good + bad]
        return {"companies": [{k: v for k, v in x.items() if k != "fetched"} for x in r["companies"]], "skipped": r["skipped"], "assessments": out}

    def fund_section():
        r = funds.run(f)
        return r | {"assessments": funds.assess(r)}

    def holdings_section():
        h = portfolio.load()
        if h is None:
            return {"missing": "No holdings yet. Create data/holdings.csv with the columns symbol, quantity, average_cost.", "assessments": []}
        px = {s: pd.read_csv(DATA / f"{s}.csv", index_col=0)["close"].dropna().iloc[-1] for s in panel.symbols if panel.member[s].iloc[-1]}
        r = portfolio.review(h, panel, pd.Series(px))
        for a in r["assessments"]:
            a.stamps = [bar]
        return r

    jobs = {"quotes": lambda: world.quotes(f), "news": lambda: world.headlines(f, companies=names), "forecasts": lambda: outlook.run(f, newest), "events": event_section, "checks": check_section, "swing": lambda: swing(panel, sc, bar), "intraday": intraday_section,
            "companies": company_section, "ipo": ipo_section, "options": options_section, "funds": fund_section, "bonds": bond_section, "portfolio": holdings_section}
    with ThreadPoolExecutor(3) as pool:      # different sources; each still sees at most four requests at once
        list(pool.map(lambda j: section(*j), jobs.items()))
    sections = {k: sections[k] for k in jobs if k in sections}

    verdicts = [a for s in sections.values() if isinstance(s, dict) for a in s.get("assessments", [])]
    g = sc.regime.iloc[-1]
    r = {"generated_at": datetime.now(IST).isoformat(timespec="minutes"), "seconds": round(time.time() - started), "latest_prices": str(day.date()), "mode": "Research only. No orders are placed.",
         "outlook": {"regime": g["label"], "trend": g["trend"], "breadth": g["breadth"], "volatility_percentile": g["vol_pct"], "date": str(panel.dates[-1].date())},
         "counts": dict(Counter(a.action for a in verdicts)), "alerts": alerts(sections, errors, g, bar),
         "sections": {k: {**v, "assessments": [a.dict() for a in v["assessments"]]} if isinstance(v, dict) and "assessments" in v else v for k, v in sections.items()},
         "errors": errors, "transactions": [x for s in ("nifty200", "nifty50") for x in paper_activity(s)],
         "coverage": [dict(zip(("asset", "prices", "history", "research", "paper"), c)) | {"live_orders": "No"} for c in COVERAGE]}
    return clean(r)


def alerts(sections: dict, errors: dict, regime, bar: dict) -> list[str]:
    out = [f"{k.capitalize()} could not be updated: {v}" for k, v in errors.items()]
    if bar["status"] == "stale":
        out.append(f"Stored share prices end on {bar['as_of'][:10]}. Press Update data, or run: python -m quantx fetch")
    latest = sections.get("bonds", {}).get("stamp", {}).get("as_of", "")[:10]
    if latest > bar["as_of"][:10] and bar["status"] != "stale":
        out.append(f"Stored share prices end on {bar['as_of'][:10]}, but NSE has published {latest}. Press Update data, or run: python -m quantx fetch")
    if regime["label"] in ("bear", "volatile"):
        out.append(f"The market is in a {regime['label']} phase: {regime['breadth']:.0%} of NIFTY 200 stocks are above their 200-day average.")
    for g in sections.get("quotes", {}).values():
        out += [f"{x['name']} moved {x['day']:+.1%} in its last session." for x in g if x.get("day") is not None and abs(x["day"]) > (0.10 if "VIX" in x["name"] else 0.03)]
    old = {s["source"]: s["error"] for sec in sections.values() if isinstance(sec, dict) for a in sec.get("assessments", []) for s in a.stamps if s.get("error")}
    return out + [f"{k}: {v}" for k, v in old.items()]


def markdown(r: dict) -> str:
    pc = lambda v: "n/a" if v is None else f"{v:+.1%}"
    o, L = r["outlook"], []
    L += [f"# QuantX daily report, {r['generated_at'][:16].replace('T', ' ')} IST", "", f"{r['mode']} Verdicts: " + ", ".join(f"{v} {k}" for k, v in sorted(r["counts"].items())) + ".", ""]
    if r["alerts"]:
        L += ["## Alerts", *[f"- {a}" for a in r["alerts"]], ""]
    L += ["## Market", f"Indian shares are in a {o['regime']} phase as of {o['date']}, with {o['breadth']:.0%} of NIFTY 200 stocks above their 200-day average.", ""]
    for group, rows in r["sections"].get("quotes", {}).items():
        L += [f"### {group}", "", "| | Last | Day | Month | Year | As of |", "|---|---|---|---|---|---|"]
        L += [f"| {x['name']} | {x['last']:,.2f} | {pc(x['day'])} | {pc(x['month'])} | {pc(x['year'])} | {x['stamp']['as_of'][:16]} ({x['stamp']['status']}) |" if "last" in x else f"| {x['name']} | unavailable | | | | |" for x in rows] + [""]
    titles = {"forecasts": "Forecasts", "events": "Company news and filings", "swing": "Swing setups", "intraday": "Intraday rules", "companies": "Long-term shares", "ipo": "IPOs", "options": "Futures and options", "funds": "Mutual funds", "bonds": "Bonds", "portfolio": "Your holdings"}
    for k, title in titles.items():
        s = r["sections"].get(k)
        L += [f"## {title}", ""]
        if s is None:
            L += [f"Not available: {r['errors'].get(k)}", ""]
            continue
        if s.get("missing"):
            L += [s["missing"], ""]
        for a in s["assessments"]:
            L += [f"**{a['action']}: {a['instrument']}** ({a['horizon']}). {a['summary']}"]
            L += [f"- For: {x}" for x in a["support"]] + [f"- Against: {x}" for x in a["against"]]
            if a["scenarios"]:
                L += ["- Range: " + "; ".join(f"{n} {pc(v)}" for n, v in a["scenarios"].items())]
            L += [f"- {n}: {a[f]}" for n, f in (("Uncertainty", "uncertainty"), ("Costs", "costs"), ("Entry and exit", "entry_exit"), ("Set aside if", "invalid_if")) if a[f]]
            L += [f"- Source: {x['source']}, as of {x['as_of'][:16]} ({x['status']})" for x in a["stamps"]] + [""]
    if c := r["sections"].get("checks"):
        L += ["## Data checks", f"{c['compared']} NIFTY 200 closes compared with BSE for {c['date']}: the middle gap is {c['median_gap']:.2%}, and {len(c['disagree'])} differ by more than 1%.", *[f"- {x}" for x in c["notes"]], ""]
    if e := r["sections"].get("forecasts"):
        L += ["## Forecast record", f"{e['ledger']['chain'].get('entries', 0)} stored. {e['ledger']['note']}", ""]
    L += ["## News", *[f"- {x['stamp']['as_of'][:16]} {x['kind']}: {x['title']}" for x in r["sections"].get("news", {}).get("items", [])], ""]
    L += ["## Transactions", *([f"- {x['account']}: {x['fills']} trades since the last reset, worth Rs {x['equity'] or 0:,.0f} on {x['date']}." for x in r["transactions"]] or ["- None."]), "- Real orders: none. QuantX has no broker connection.", ""]
    return "\n".join(L)


def save(r: dict) -> str:
    DIR.mkdir(parents=True, exist_ok=True)
    name = r["generated_at"][:10]
    for path, text in ((DIR / f"{name}.md", markdown(r)), (DIR / "latest.json", json.dumps(r))):
        tmp = path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    return str(DIR / f"{name}.md")


def latest() -> dict | None:
    p = DIR / "latest.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

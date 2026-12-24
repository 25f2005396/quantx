"""Joins the forecast models to real data: fetches inputs, records forecasts before the open, scores old ones."""
from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from ..market import regime
from . import forecast, fresh
from .assess import Assessment, ruling
from .ledger import Ledger, TooLate
from .sources import IST, YAHOO, Fetcher, stamp

NEW_YORK = ZoneInfo("America/New_York")
PRESENT = {"NIFTY 50": "rises", "share": "beats the middle share"}


def daily(f: Fetcher, symbol: str) -> pd.DataFrame:
    r = f.get("bars", f"{YAHOO}v8/finance/chart/{symbol}", hours=1, range="10y", interval="1d").json()["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    days = pd.to_datetime(r["timestamp"], unit="s", utc=True).tz_convert(r["meta"]["exchangeTimezoneName"]).tz_localize(None).normalize()
    d = pd.DataFrame({k: q[k] for k in ("open", "close")}, days, dtype=float).dropna()
    return d[~d.index.duplicated(keep="last")]


def finished_us(us: pd.Series, now: datetime) -> pd.Series:
    """Drop today's American bar until that session has closed; before then it is only a price in passing."""
    ny = now.astimezone(NEW_YORK)
    today = pd.Timestamp(ny.date())
    return us[us.index < today] if ny.time() < time(16, 15) else us[us.index <= today]


def us_ready(origin: pd.Timestamp, now: datetime) -> bool:
    """The American session on the same date as the last Indian one has ended, so its close is an input, not a guess."""
    return now.astimezone(NEW_YORK) >= datetime.combine(origin.date(), time(16, 15), NEW_YORK)


def outcome(p, opens: pd.Series, f: dict) -> tuple | None:
    """What a stored forecast turned out to be, once its horizon has passed."""
    origin = pd.Timestamp(f["origin"])
    if origin not in p.dates:
        return None
    i, h = p.dates.get_loc(origin), f["horizon"]
    if i + h >= len(p.dates):
        return None
    if f["instrument"] == "NIFTY 50":
        first = opens.get(p.dates[i + 1], np.nan)
        v = p.index["^NSEI"].iloc[i + h] / first - 1
        return (p.dates[i + h], v, v > 0) if np.isfinite(v) else None
    if f["instrument"] not in p.symbols:
        return None
    r = (p.close.ffill().iloc[i + h] / p.open.iloc[i + 1] - 1).where(p.member.iloc[i])
    v = r[f["instrument"]]
    return (p.dates[i + h], v - r.median(), v > r.median()) if np.isfinite(v) else None


def rows(index: list[dict], share: dict, first: pd.Timestamp) -> list[dict]:
    base = {"version": forecast.VERSION, "first_session": str(first.date())}
    out = []
    for r in index:
        for m, v in {**r["models"], "Combined": r["probability"]}.items():
            out.append(base | {"model": m, "target": PRESENT["NIFTY 50"], "instrument": "NIFTY 50", "origin": r["origin"], "horizon": r["horizon"], "probability": v, "base_rate": r["base_rate"], "inputs": r["inputs"]})
    for x in share["now"]:
        out.append(base | {"model": "Share ranking", "target": PRESENT["share"], "instrument": x["symbol"], "origin": share["origin"], "horizon": share["horizon"], "probability": x["model"], "base_rate": 0.5, "inputs": {}})
    return out


def run(f: Fetcher, p, now: datetime | None = None, ledger: Ledger | None = None) -> dict:
    """p: panel already brought up to the latest session."""
    now = now or datetime.now(IST)
    nifty = daily(f, "%5ENSEI")
    opens = nifty["open"].reindex(p.dates)
    for d in p.dates[-forecast.HORIZONS[-1] - 2:]:       # NSE's own opening level where the vendor's is missing
        if not np.isfinite(opens[d]) and (got := fresh.session_file(f, d)):
            opens[d] = float(got[1].at["Nifty 50", "Open Index Value"])
    origin = p.dates[-1]
    us = finished_us(daily(f, "%5EGSPC")["close"], now)
    index = forecast.index_study(opens, p.index["^NSEI"], p.index["^INDIAVIX"], us, regime(p)["label"])
    share = forecast.share_study(p)
    shut = fresh.holidays(f)
    first = fresh.next_session(origin, shut)
    own = ledger or Ledger()
    try:
        scored = own.resolve(lambda x: outcome(p, opens, x), now)
        if not us_ready(origin, now):
            added, note = 0, "Not recorded yet: the American session that feeds the forecast has not closed. Run the report again before 09:15."
        else:
            try:
                added = own.add(rows(index, share, first), now)
                note = f"{added} forecasts recorded before the open." if added else "Already recorded; the first version stands."
            except TooLate:
                added, note = 0, f"Not recorded: the market has already opened on {first:%d %b}, the first day these cover."
        book = {"chain": own.verify(), "scorecard": own.scorecard(), "recent": [x for x in own.recent(400) if x["instrument"] == "NIFTY 50"][:24], "scored_now": scored, "note": note}
    finally:
        if ledger is None:
            own.db.close()
    st = stamp("nse_cash", origin.to_pydatetime().replace(hour=15, minute=30))
    return {"index": index, "shares": {k: v for k, v in share.items() if k != "now"} | {"highest": share["now"][:10], "lowest": share["now"][-10:]}, "first_session": str(first.date()), "ledger": book,
            "stamp": st, "assessments": assess(index, share, st)}


def assess(index: list[dict], share: dict, st: dict) -> list[Assessment]:
    out = []
    for r in index:
        h, g, s = r["horizon"], next(x for x in r["grades"] if x["model"] == "Combined"), r["similar"]
        tested = [x for x in r["grades"] if x["model"] in forecast.MODELS]
        best = max(tested, key=lambda x: x["score"] if np.isfinite(x["score"]) else -9)
        used = [m for m, w in r["weights"].items() if w > 0]
        # Direction alone never trades: it needs both skill and a profit after costs on the days it would have acted.
        action, why = ruling(g["acted_net"], g["score"], g["acted"] // max(5, 3 * h))
        lift = r["probability"] - r["base_rate"]
        ok = action == "BUY" and g["trusted"] and lift > 0.03
        out.append(Assessment(
            "Indian shares", "NIFTY 50", f"{h} session{'s' if h > 1 else ''}", "BUY" if ok else "NO-TRADE",
            f"Chance of a rise: {r['probability']:.0%}. " + (f"The usual rate is {r['base_rate']:.0%}." if used else "That is just the usual rate, because no model has earned any influence."),
            support=[f"On the {s['n']} most similar past days it rose {s['rose']:.0%} of the time; the middle outcome was {s['median']:+.1%}."],
            against=[f"{best['model']}, the better model, was right {best['hit_rate']:.1%} of the time on {best['days']:,} unseen days. Always expecting the more common result was right {best['base_hit_rate']:.1%}."] + ([] if ok else [why] if used else []),
            scenarios={"Bad case, 1 in 10": s["worst_tenth"], "Middle": s["median"], "Good case, 1 in 10": s["best_tenth"]},
            uncertainty=f"Error (Brier) {best['brier']:.4f} against {best['base_brier']:.4f} for the usual rate; lower is better.", costs="Futures charges and spread are included where the forecast is tested as a trade.",
            entry_exit=f"Measured from the next open to the close {h} session{'s' if h > 1 else ''} later.", invalid_if="A major event before the open.", stamps=[st]))
    ok = share["trusted"]
    out.append(Assessment(
        "Indian shares", "NIFTY 200 ranking model", f"{share['horizon']} sessions", "WATCH" if ok else "NO-TRADE",
        f"Right {share['hit_rate']:.1%} of the time on {share['forecasts']:,} unseen forecasts, about the same as a coin toss." if not ok else f"Right {share['hit_rate']:.1%} of the time on {share['forecasts']:,} unseen forecasts.",
        support=[f"Rank correlation with later returns: {share['rank_correlation']:+.3f}."], against=[] if ok else [f"Its top tenth returned {share['top_tenth']:+.2%} against the average share after costs (score {share['top_score']:.1f})."],
        costs="Delivery charges, spread and impact are included.", entry_exit="Buy at the next open, sell 20 sessions later.", invalid_if="Live results fall behind a coin toss.", stamps=[st]))
    return out

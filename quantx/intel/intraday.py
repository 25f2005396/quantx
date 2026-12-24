"""Intraday rules on two years of hourly bars, bought and sold the same day, after costs.

Stocks are tested only on days they were in the NIFTY 50. The vendor gives no volume for the first hour, so a true
VWAP cannot be computed; the fade rules use the average price so far instead. Hourly bars also hide the path inside
the hour: when a bar touches the stop, the stop is assumed hit.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timezone
from urllib.parse import quote

import numpy as np
import pandas as pd

from ..costs import INTRADAY
from ..validation import block_score
from .assess import Assessment, ruling
from .sources import YAHOO, Fetcher, stamp

HOURS = [time(h, 15) for h in range(9, 16)]     # the 15:15 bar opens in time to be out before the close
TICKET = 5e5
BLOCK = 5            # sessions per block
RULES = {
    "Opening-range breakout, long": "an hourly close above the first hour's high; stop at the first hour's low",
    "Opening-range breakdown, short": "an hourly close below the first hour's low; stop at the first hour's high",
    "Fade a stretched fall, long": "an hourly close 1.5% or more below the day's average price; target that average",
    "Fade a stretched rise, short": "an hourly close 1.5% or more above the day's average price; target that average",
}


def parse(d) -> pd.DataFrame:
    r = d.json()["chart"]["result"][0]
    x = pd.DataFrame(r["indicators"]["quote"][0], index=pd.to_datetime(r["timestamp"], unit="s", utc=True).tz_convert("Asia/Kolkata"))
    return x[["open", "high", "low", "close"]].dropna()


def cube(bars: dict[str, pd.DataFrame], days: pd.DatetimeIndex) -> dict[str, np.ndarray]:
    """day x stock x hour arrays; a day missing any hour is left out for that stock."""
    out = {f: np.full((len(days), len(bars), len(HOURS)), np.nan) for f in ("open", "high", "low", "close")}
    for j, x in enumerate(bars.values()):
        x = x[[t in HOURS for t in x.index.time]]
        date = x.index.normalize().tz_localize(None)
        i, k = days.get_indexer(date), np.array([HOURS.index(t) for t in x.index.time], int)
        ok = i >= 0
        for f in out:
            out[f][i[ok], j, k[ok]] = x[f].to_numpy(float)[ok]
    whole = np.isfinite(sum(out.values())).all(axis=2)
    for f in out:
        out[f][~whole] = np.nan
    return out


def trades(c: dict[str, np.ndarray], rule: str) -> np.ndarray:
    """Return before costs for each day and stock; NaN where the rule did not trade. One trade a day at most:
    decided at an hourly close, filled at the next bar's open, out by the open of the 15:15 bar."""
    O, H, L, C = c["open"], c["high"], c["low"], c["close"]
    side = 1 if rule.endswith("long") else -1
    mean = np.cumsum((H + L + C) / 3, axis=2) / np.arange(1, O.shape[2] + 1)
    out = np.full(O.shape[:2], np.nan)
    open_ = np.isfinite(O[:, :, 0])
    for k in range(1, 5):
        if rule.startswith("Opening"):
            go = C[:, :, k] > H[:, :, 0] if side > 0 else C[:, :, k] < L[:, :, 0]
            stop = L[:, :, 0] if side > 0 else H[:, :, 0]
            target = np.full(stop.shape, np.inf * side)
        else:
            stretch = C[:, :, k] / mean[:, :, k] - 1
            go = stretch <= -0.015 if side > 0 else stretch >= 0.015
            stop, target = C[:, :, k] * (1 - side * 0.015), mean[:, :, k]
        buy = O[:, :, k + 1]
        go = go & open_ & np.isnan(out) & ((buy - stop) * side > 0) & ((target - buy) * side > 0)
        sell, done = np.full(buy.shape, np.nan), ~go
        for m in range(k + 1, 6):
            hit = ~done & ((L[:, :, m] <= stop) if side > 0 else (H[:, :, m] >= stop))
            sell[hit] = (np.minimum(O[:, :, m], stop) if side > 0 else np.maximum(O[:, :, m], stop))[hit]
            done |= hit
            won = ~done & ((H[:, :, m] >= target) if side > 0 else (L[:, :, m] <= target))
            sell[won] = target[won]
            done |= won
        sell[~done] = O[:, :, 6][~done]
        out[go] = (side * (sell / buy - 1))[go]
    return out


def study(bars: dict[str, pd.DataFrame], member: pd.DataFrame, adv: pd.DataFrame, vol: pd.DataFrame) -> dict:
    days = member.index
    c = cube(bars, days)
    names = list(bars)
    inside = member[names].to_numpy(bool)
    a, v = adv[names].shift(1).to_numpy(float), vol[names].shift(1).to_numpy(float)
    fees = float(INTRADAY.fees(TICKET, True) + INTRADAY.fees(TICKET, False)) / TICKET
    cost = np.where(np.isfinite(a), fees + 2 * INTRADAY.slippage(TICKET, a, v), np.nan)
    rules = []
    for name, rule in RULES.items():
        gross = np.where(inside, trades(c, name), np.nan)
        net = gross - cost
        n = np.isfinite(net).sum(axis=1)
        daily = lambda x: np.where(n > 0, np.nansum(np.where(np.isfinite(net), x, np.nan), axis=1) / np.maximum(n, 1), np.nan)
        day = daily(net)    # the same money each day, split equally between that day's trades
        hit = np.isfinite(day)
        blocks = int(np.isfinite(day[:len(day) // BLOCK * BLOCK].reshape(-1, BLOCK)).any(axis=1).sum())
        edge, score = (float(np.nanmean(day)), block_score(day, BLOCK)) if hit.any() else (None, None)
        action, why = ruling(edge, score, blocks)
        x = net[np.isfinite(net)]
        rules.append({"name": name, "rule": rule, "trades": int(n.sum()), "days": int(hit.sum()), "gross": float(np.nanmean(daily(gross))) if len(x) else None,
                      "cost": float(np.nanmean(daily(cost))) if len(x) else None, "net": edge, "score": score,
                      "win_rate": float((x > 0).mean()) if len(x) else None, "worst_tenth": float(np.quantile(x, 0.1)) if len(x) else None,
                      "best_tenth": float(np.quantile(x, 0.9)) if len(x) else None, "action": action, "why": why})
    seen = np.isfinite(c["open"][:, :, 0]) & inside
    full = np.flatnonzero(seen.any(axis=1))
    return {"rules": rules, "first": str(days[full[0]].date()), "last": str(days[full[-1]].date()), "sessions": len(full), "stocks": int(seen.any(axis=0).sum())}


def run(f: Fetcher, panel) -> tuple[dict, dict]:
    """Fetch hourly bars for everyone in the index during the last two years, then test."""
    since = panel.dates >= panel.dates[-1] - pd.Timedelta(days=729)
    member = panel.member.loc[since]
    names = [s for s in panel.symbols if member[s].any()]
    failed = []

    def one(s):
        try:
            return s, f.get("bars", f"{YAHOO}v8/finance/chart/{quote(s)}.NS", hours=18, range="2y", interval="1h")
        except RuntimeError:
            failed.append(s)
            return s, None
    with ThreadPoolExecutor(4) as pool:
        got = {s: d for s, d in pool.map(one, names) if d}
    if not got:
        raise RuntimeError("no hourly bars could be downloaded")
    bars = {s: parse(d) for s, d in got.items()}
    s = study(bars, member, panel.turnover.rolling(20).mean().loc[since], panel.returns.rolling(20).std().loc[since])
    s["failed"] = failed
    last = max(x.index[-1] for x in bars.values()).to_pydatetime()
    return s, stamp("bars", last.astimezone(timezone.utc), min(got.values(), key=lambda d: d.fetched_at))


def assess(s: dict, st: dict) -> list[Assessment]:
    return [Assessment(
        "Intraday shares", r["name"], "Same day", r["action"], r["why"],
        support=[f"{r['trades']:,} trades on {r['days']} days, {s['first']} to {s['last']}.", f"Average before costs {r['gross']:+.3%}."] if r["trades"] else [],
        against=[f"Average after costs {r['net']:+.3%}; {r['win_rate']:.0%} of trades made money."] if r["trades"] else ["It never triggered."],
        scenarios={"Worst tenth of trades": r["worst_tenth"], "Average trade": r["net"], "Best tenth of trades": r["best_tenth"]} if r["trades"] else {},
        uncertainty="Hourly bars hide the order of moves within the hour, and the live spread is assumed, not observed.",
        costs=f"About {r['cost']:.3%} for a round trip of Rs 5 lakh." if r["trades"] else "", entry_exit=f"Signal: {r['rule']}. Out by 15:15.",
        invalid_if="Costs differ from those assumed.", stamps=[st]) for r in s["rules"]]

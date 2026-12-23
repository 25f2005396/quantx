"""Investment committee: specialists argue from measured evidence, risk can veto, default is no trade.

Agents are deterministic. Each returns a stance in [-1, 1], the numbers behind it, and objections.
That keeps decisions reproducible and testable. A language model can later explain or challenge a
decision through the same Opinion type, but must never size or approve an order.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from functools import lru_cache

import numpy as np

from . import DATA
from .risk import max_correlation
from .scanner import HORIZON, MIN_T, Scanner

THRESHOLD = 0.25
FAMILY = {"momentum": "momentum", "breakout": "breakout", "reversal": "reversal"}  # setup -> tested strategy


@dataclass(frozen=True)
class Limits:
    risk_per_trade: float = 0.005    # equity lost if the stop is hit
    max_position: float = 0.10
    max_sector: float = 0.30
    max_gross: float = 0.95
    max_correlation: float = 0.80
    max_names: int = 12
    daily_loss: float = 0.02         # no new entries after a worse day
    max_drawdown: float = 0.12       # trips the kill switch
    min_t: float = MIN_T             # a setup's edge after costs must be this significant to trade


@dataclass
class Opinion:
    agent: str
    stance: float
    weight: float
    summary: str
    evidence: dict = field(default_factory=dict)
    objections: list[str] = field(default_factory=list)
    veto: bool = False


@dataclass
class Book:
    """What the committee needs to know about the account."""
    equity: float
    weights: dict[str, float] = field(default_factory=dict)  # held plus already-ordered
    entries_blocked: str = ""


def market_analyst(sc: Scanner, t: int, o: dict, book: Book) -> Opinion:
    g = sc.regime.iloc[t]
    table = {"momentum": {"bull": 0.7, "sideways": 0.0, "bear": -0.8, "volatile": -0.6},
             "breakout": {"bull": 0.6, "sideways": -0.2, "bear": -0.6, "volatile": -0.4},
             "reversal": {"bull": 0.4, "sideways": 0.4, "bear": -0.4, "volatile": -0.2},
             "volume_thrust": {"bull": 0.4, "sideways": 0.1, "bear": -0.3, "volatile": -0.3}}
    s = table[o["setup"]].get(g["label"], -0.5)
    return Opinion("Market analyst", s, 1.0, f"{g['label'].capitalize()} regime with {g['breadth']:.0%} of stocks above their 200-day average.",
                   {"regime": g["label"], "index_vs_sma200": g["trend"], "volatility_percentile": g["vol_pct"], "breadth": g["breadth"]},
                   [f"A {o['setup'].replace('_', ' ')} entry works against a {g['label']} regime."] if s < 0 else [])


def technical_analyst(sc: Scanner, t: int, o: dict, book: Book) -> Opinion:
    s = o["symbol"]
    px, a, m50, m200, rsi = (float(f[s].iloc[t]) for f in (sc.p.close, sc.atr, sc.sma50, sc.sma200, sc.rsi))
    aligned = 0.5 if px > m50 > m200 else -0.5 if px < m50 < m200 else 0.0
    stretch = (px - m50) / a
    obj = []
    if o["setup"] != "reversal" and stretch > 6:
        aligned -= 0.6
        obj.append(f"Price is {stretch:.1f} ATR above its 50-day average; entries this stretched risk a pullback.")
    if o["setup"] != "reversal" and rsi > 80:
        aligned -= 0.3
        obj.append(f"RSI is {rsi:.0f}.")
    return Opinion("Technical analyst", float(np.clip(aligned + 0.2, -1, 1)), 0.75,
                   f"{'Above' if px > m200 else 'Below'} the 200-day average, {stretch:+.1f} ATR from the 50-day.",
                   {"rsi14": rsi, "atr_pct": a / px, "stretch_atr": stretch}, obj)


@lru_cache(maxsize=2)
def _research(path, stamp: float) -> dict:
    return {s["name"]: s for s in json.loads(path.read_text())["strategies"]}


def quant_researcher(sc: Scanner, t: int, o: dict, book: Book) -> Opinion:
    ev, obj = o["evidence"], []
    if ev["t"] is None:
        return Opinion("Quant researcher", -1.0, 2.0, "Too little history to measure this setup.", ev, ["No evidence, no trade."])
    if ev["net_edge"] <= 0:
        obj.append("The setup has not covered its costs historically.")
    elif ev["vs_universe"] <= 0:
        obj.append("The setup has done no better than the average stock after costs.")
    elif ev["t"] < MIN_T:
        obj.append(f"The edge is not statistically distinguishable from zero (t = {ev['t']:.2f}).")
    path = DATA / f"research_{sc.p.slug}.json"
    if path.exists() and t >= len(sc.p.dates) - 2:  # today's verdict must not leak into a replayed past
        study = _research(path, path.stat().st_mtime).get(FAMILY.get(o["setup"], ""))
        if study and not study["accepted"]:
            obj.append(f"The {study['name']} strategy failed walk-forward validation: {study['failures'][0]}.")
    return Opinion("Quant researcher", float(np.clip(ev["t"] / MIN_T, -1, 1)), 2.0,
                   f"Across {ev['events']:,} past signals this trade averaged {ev['net_edge']:+.2%} over cash and {ev['vs_universe']:+.2%} over the average stock after costs (t = {ev['t']:.2f}).",
                   ev, obj)


def execution_analyst(sc: Scanner, t: int, o: dict, book: Book) -> Opinion:
    edge = o["evidence"]["edge"] or 0
    share = o["cost"] / edge if edge > 0 else np.inf
    return Opinion("Execution analyst", 0.3 if share < 0.33 else 0.0 if share < 0.66 else -0.5, 0.5,
                   f"Estimated round trip costs {o['cost'] * 1e4:.0f} bps." + (f" That is {share:.0%} of the measured gross edge." if edge > 0 else ""),
                   {"round_trip_cost": o["cost"], "daily_traded_value": float(sc.adv[o["symbol"]].iloc[t])},
                   ["Costs exceed the measured edge." if share > 1 else "Costs consume most of the measured edge."] if share >= 0.66 else [])


def risk_manager(sc: Scanner, t: int, o: dict, book: Book, lim: Limits) -> Opinion:
    s, w, obj = o["symbol"], book.weights, []
    sector = sum(x for k, x in w.items() if sc.p.sector[k] == o["sector"])
    if book.entries_blocked:
        obj.append(book.entries_blocked)
    if s in w:
        obj.append(f"{s} is already held or on order.")
    if len(w) >= lim.max_names:
        obj.append(f"The book already holds {len(w)} names, the limit.")
    if sector >= lim.max_sector - 0.01:
        obj.append(f"{o['sector']} is at {sector:.0%} of equity against a {lim.max_sector:.0%} limit.")
    if sum(w.values()) >= lim.max_gross - 0.01:
        obj.append("The book is fully invested.")
    corr = 0.0
    held = [k for k in w if k != s]
    if held:
        r = sc.returns.iloc[max(0, t - 119):t + 1]
        corr = max_correlation(r[held].to_numpy(), r[s].to_numpy())
        if corr > lim.max_correlation:
            obj.append(f"Correlation with an existing holding is {corr:.2f}, above {lim.max_correlation}.")
    return Opinion("Risk manager", -1.0 if obj else 0.0, 0.0, "Vetoed." if obj else "Within every limit.",
                   {"sector_exposure": sector, "gross_exposure": sum(w.values()), "max_correlation": corr}, obj, bool(obj))


def size(downside: float, sector: float, book: Book, lim: Limits) -> float:
    """Weight so that a stop-out costs risk_per_trade of equity, cut to fit every limit."""
    return max(0.0, min(lim.risk_per_trade / -downside, lim.max_position,
                        lim.max_gross - sum(book.weights.values()), lim.max_sector - sector))


def decide(sc: Scanner, t: int, o: dict, book: Book, lim: Limits = Limits()) -> dict:
    """Full committee record for one opportunity."""
    t = range(len(sc.p.dates))[t]
    ops = [f(sc, t, o, book) for f in (market_analyst, technical_analyst, quant_researcher, execution_analyst)]
    risk = risk_manager(sc, t, o, book, lim)
    score = sum(x.stance * x.weight for x in ops) / sum(x.weight for x in ops)
    bulls, bears = [x.agent for x in ops if x.stance > 0.1], [x.agent for x in ops if x.stance < -0.1]
    no = []
    if risk.veto:
        no.append("Risk veto: " + " ".join(risk.objections))
    if not (o["evidence"]["net_edge"] or 0) > 0:
        no.append("Measured edge after costs is not positive.")
    elif not (o["evidence"]["vs_universe"] or 0) > 0:
        no.append("The setup has not beaten the average stock after costs.")
    elif not (o["evidence"]["t"] or 0) >= lim.min_t:   # written so that a NaN t is refused too
        no.append(f"The edge could be luck: t = {o['evidence']['t'] or 0:.2f}, and trading needs {lim.min_t:g}.")
    if score < THRESHOLD:
        no.append(f"Committee score {score:+.2f} is below the {THRESHOLD} needed to act.")
    w = 0.0
    if not no:
        w = size(o["downside"], risk.evidence["sector_exposure"], book, lim)
        if w < 0.01:
            no.append("The size left within limits is too small to be worth its costs.")
            w = 0.0
    return {"symbol": o["symbol"], "setup": o["setup"], "date": str(sc.p.dates[t].date()), "action": "NO TRADE" if no else "BUY",
            "score": score, "weight": w, "reference_price": o["close"], "stop": o["stop"], "horizon_sessions": HORIZON,
            "reasons": no or [f"Committee score {score:+.2f} with positive measured edge and no veto."],
            "conflict": f"{', '.join(bulls)} in favour; {', '.join(bears)} against." if bulls and bears else None,
            "opinions": [asdict(x) for x in ops + [risk]], "opportunity": o}


def convene(sc: Scanner, t: int, book: Book, lim: Limits = Limits()) -> list[dict]:
    """Review every opportunity best first; each approval uses up limits for the next."""
    book = Book(book.equity, dict(book.weights), book.entries_blocked)
    out = []
    for o in sc.scan(t):
        d = decide(sc, t, o, book, lim)
        if d["action"] == "BUY":
            book.weights[o["symbol"]] = d["weight"]
        out.append(d)
    return out

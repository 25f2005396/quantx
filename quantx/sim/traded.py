"""Prices as they were traded on the day, with the splits and payouts that adjusted prices hide.

Adjusted prices are right for judging returns, but nobody could trade at them: a share that later split 1:10 shows a
tenth of the price it had, so whole-share rounding, tick sizes and volume come out wrong. Here prices and volume are NSE's
own for each session, and what adjustment had folded in is given back as events:
  split    shares received for each one held (a 1:1 bonus is 2)
  payout   rupees paid on each share held before the event

They are found by comparing three series: NSE's close, the vendor's split-adjusted close and its fully adjusted one.
Assumptions:
  - Payouts arrive on the ex-date. In practice a dividend is paid some weeks later. Tax on dividends is not deducted.
  - What a demerger or a rights issue is worth is received in cash: the shares of the new company, or the rights, are
    taken as sold that day at the value the price dropped by. Their own prices are not in the data.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .. import DATA, nse_archive
from ..data import ADJUSTMENTS, Panel, _repair, fingerprint

RATIOS = np.array(sorted({a / b for b in range(1, 6) for a in range(1, 101)} | {1.1}))      # splits and bonuses companies declare
SMALLEST = 0.004        # vendor closes differ from NSE's by up to this much without any event
CACHE = "traded_{}.pkl"


@dataclass
class Traded:
    open: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    close: pd.DataFrame
    volume: pd.DataFrame
    split: pd.DataFrame      # 1 where nothing happened
    payout: pd.DataFrame     # 0 where nothing happened


def plain(p: Panel) -> Traded:
    """The panel's own prices, with no events: they are already inside the prices."""
    same = lambda x: pd.DataFrame(x, p.dates, p.symbols)
    return Traded(p.open, p.high, p.low, p.close, p.volume, same(1.0), same(0.0))


def events(traded: pd.Series, vendor: pd.Series, full: pd.Series, demerged: tuple[str, ...] = ()) -> tuple[pd.Series, pd.Series]:
    """Splits and payouts of one share. All three series are closes; dates where any is missing are skipped.
    `demerged` lists days whose step may look like a split and is not."""
    x = pd.DataFrame({"t": traded, "v": vendor, "f": full}).dropna()
    split, paid = pd.Series(1.0, x.index), pd.Series(0.0, x.index)
    k = x["v"] / x["t"]
    step = k / k.shift()
    before = k.rolling(7, min_periods=1).median().shift()
    after = k[::-1].rolling(7, min_periods=1).median()[::-1]
    worth = pd.Series(1.0, x.index)           # value handed out, as a factor
    for d in step.index[(step - 1).abs() > SMALLEST]:
        s, lasting = float(step[d]), float(after[d] / before[d])
        if abs(s / lasting - 1) > 0.005:
            continue                          # a bad vendor price, back to normal soon
        near = float(RATIOS[np.argmin(np.abs(RATIOS / s - 1))])
        if abs(near / s - 1) < 0.003 and near != 1 and str(d.date()) not in demerged:
            split[d] = near
        elif s > 1:
            worth[d] = s
        # A fall that is no reverse split has no meaning for a holder: the traded price already shows the truth.
    dividend = (x["f"] / x["v"]).pipe(lambda r: r / r.shift()).fillna(1.0)
    worth *= dividend.where((dividend - 1).abs() > 1e-6, 1.0).clip(lower=1.0)
    paid = (x["t"].shift() * (1 - 1 / worth)).fillna(0.0)
    return split, paid


def build(p: Panel) -> Traded:
    bars = nse_archive.series(p.symbols)
    known = p.close.notna()
    raw = {c: pd.DataFrame({s: b[c] for s, b in bars.items()}).reindex(index=p.dates, columns=p.symbols).where(known)
           for c in ("open", "high", "low", "close", "volume")}
    if n := int((known & p.member & raw["close"].isna()).sum().sum()):
        raise RuntimeError(f"NSE has no traded price for {n} member sessions")
    split, payout = {}, {}
    for s in p.symbols:
        vendor = _repair(s, pd.read_csv(DATA / f"{s}.csv", index_col=0, parse_dates=True))["close"].reindex(p.dates)
        split[s], payout[s] = events(raw["close"][s], vendor, p.close[s], tuple(d for d, f in ADJUSTMENTS.get(s, []) if f is None))
    fill = lambda x, v: pd.DataFrame(x).reindex(index=p.dates, columns=p.symbols).fillna(v)
    return Traded(**raw, split=fill(split, 1.0), payout=fill(payout, 0.0))


def load(p: Panel) -> Traded:
    """Built from NSE's daily files, which takes half a minute, then kept beside them until the data changes."""
    path, key = DATA / CACHE.format(p.slug), (fingerprint(), len(p.dates), 2)
    if path.exists():
        have, t = pd.read_pickle(path)
        if have == key:
            return t
    t = build(p)
    tmp = path.with_suffix(".tmp")
    pd.to_pickle((key, t), tmp)
    tmp.replace(path)
    return t


def growth(t: Traded) -> pd.DataFrame:
    """Each session's return to a holder, from traded prices and events. It should match the adjusted return."""
    before = t.close.ffill().shift()
    return (t.close * t.split + t.payout) / before - 1

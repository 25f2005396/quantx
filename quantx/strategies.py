"""Strategy library. Each function maps a Panel to target weights decided at each close.

Contract, enforced by tests: row t may depend only on rows <= t, an all-NaN row means "hold", and
nothing outside the index on day t may be ranked or bought.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations, product
from typing import Callable

import numpy as np
import pandas as pd
from statsmodels.tsa.adfvalues import mackinnonp

from .costs import DELIVERY, FUTURES, CostModel
from .data import Panel


def _first_of(dates: pd.DatetimeIndex, period: str) -> np.ndarray:
    """First session of each month or week. (The last session is not knowable in real time.)"""
    key = pd.Series(dates.to_period(period), dates)
    return (key != key.shift()).to_numpy()


def _blank(p: Panel) -> pd.DataFrame:
    return pd.DataFrame(np.nan, p.dates, p.symbols)


def _top(score: pd.DataFrame, n: int, when: np.ndarray, vol: pd.DataFrame | None = None, cap=0.15) -> pd.DataFrame:
    """Hold the n highest finite scores, inverse-volatility weighted if vol is given."""
    pick = score.rank(axis=1, ascending=False, method="first") <= n
    w = pick.astype(float) if vol is None else (1 / vol).where(pick)
    # Scale by names found / n so a thin signal leaves cash idle instead of concentrating.
    w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).mul(pick.sum(axis=1) / n, axis=0).clip(upper=cap)
    w = w.fillna(0.0)
    w[~when] = np.nan
    return w


def equal_weight(p: Panel) -> pd.DataFrame:
    w = (p.member & p.close.notna()).astype(float)
    w = w.div(w.sum(axis=1), axis=0)
    w[~_first_of(p.dates, "M")] = np.nan
    return w


def momentum(p: Panel, lookback=252, n=10) -> pd.DataFrame:
    score = p.close.shift(21) / p.close.shift(lookback) - 1
    return _top(score.where((score > 0) & p.member), n, _first_of(p.dates, "M"), p.returns.rolling(63).std())


def reversal(p: Panel, days=5, n=10) -> pd.DataFrame:
    r = (p.close / p.close.shift(days) - 1).where(p.member)
    z = r.sub(r.mean(axis=1), axis=0) / p.returns.rolling(63).std()
    trend = p.close > p.close.rolling(200).mean()
    return _top((-z).where((z < 0) & trend), n, _first_of(p.dates, "W"))


def low_volatility(p: Panel, lookback=126, n=10) -> pd.DataFrame:
    return _top(-p.returns.rolling(lookback).std().where(p.member), n, _first_of(p.dates, "M"))


def breakout(p: Panel, entry=55, exit=20, risk=0.0015) -> pd.DataFrame:
    """Donchian channel. Each entry is sized so one daily sigma costs `risk` of equity."""
    up = (p.close > p.high.rolling(entry).max().shift(1)) & p.member
    down = (p.close < p.low.rolling(exit).min().shift(1)) | ~p.member
    state = pd.DataFrame(np.select([up, down], [1.0, 0.0], np.nan), p.dates, p.symbols).ffill().fillna(0)
    enter = (state == 1) & (state.shift(fill_value=0) == 0)
    size = (risk / p.returns.rolling(20).std()).clip(upper=0.10).where(enter).ffill()
    w = (size * state).fillna(0)
    w = w.div(w.sum(axis=1).clip(lower=1), axis=0)
    changed = (state != state.shift(fill_value=0)).any(axis=1)
    w[~changed] = np.nan
    return w


# --- Pairs --------------------------------------------------------------------------------------
def engle_granger(y: np.ndarray, x: np.ndarray) -> tuple[float, float, float, float, float]:
    """OLS y = a + b x, then an ADF(1) test on the residual with cointegration critical values.
    Returns (p_value, a, b, residual_sd, half_life_days)."""
    X = np.column_stack([np.ones_like(x), x])
    (a, b), *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - a - b * x
    d = np.diff(e)
    Z = np.column_stack([e[1:-1], d[:-1]])
    coef, *_ = np.linalg.lstsq(Z, d[1:], rcond=None)
    u = d[1:] - Z @ coef
    se = np.sqrt(u @ u / (len(u) - 2) * np.linalg.inv(Z.T @ Z)[0, 0])
    pval = float(mackinnonp(coef[0] / se, regression="c", N=2))
    phi = 1 + coef[0]
    return pval, a, b, float(e.std(ddof=2)), float(-np.log(2) / np.log(phi)) if 0 < phi < 1 else np.inf


def pairs(p: Panel, entry=2.0, max_pairs=8, formation=252, trade=126) -> pd.DataFrame:
    """Same-sector cointegrated pairs: form on one year, trade the next half, then re-form."""
    L = np.log(p.close).to_numpy()
    groups = [g for _, g in pd.Series(range(len(p.symbols)), p.symbols).groupby(p.sector) if len(g) > 1]
    member = p.member.to_numpy()
    W = np.full(L.shape, np.nan)
    for s in range(formation, len(L), trade):
        win = L[s - formation:s]
        ok = np.isfinite(win).all(axis=0) & member[s - 1]
        found = []
        for g in groups:
            for i, j in combinations([k for k in g if ok[k]], 2):
                pv, a, b, sd, hl = engle_granger(win[:, i], win[:, j])
                if pv < 0.05 and 0.3 < b < 3 and 2 < hl < 40:
                    found.append((pv, i, j, a, b, sd))
        found = sorted(found)[:max_pairs]
        state = [0] * len(found)
        stopped = [False] * len(found)
        for t in range(s - 1, min(s + trade - 1, len(L))):  # decided at t, traded from t+1
            first = t == s - 1
            changed = first
            for k, (_, i, j, a, b, sd) in enumerate(found):
                z = (L[t, i] - a - b * L[t, j]) / sd
                new = state[k]
                if not np.isfinite(z) or abs(z) > 4:
                    new, stopped[k] = 0, True      # relationship broke: out until re-formed
                elif state[k] and state[k] * z > -0.5:
                    new = 0
                elif not state[k] and not stopped[k] and abs(z) > entry and member[t, i] and member[t, j]:
                    new = -int(np.sign(z))
                changed |= new != state[k]
                state[k] = new
            if changed:
                W[t] = 0
                for k, (_, i, j, _, b, _) in enumerate(found):
                    unit = state[k] / max_pairs / (1 + b)
                    W[t, i] += unit
                    W[t, j] -= unit * b
    return pd.DataFrame(W, p.dates, p.symbols)


@dataclass(frozen=True)
class Spec:
    name: str
    fn: Callable
    grid: dict
    hypothesis: str
    math: str
    assumptions: str
    costs: CostModel = DELIVERY
    long_only: bool = True

    def configs(self, breadth: int = 1) -> list[dict]:
        """The grid; a wider universe holds proportionally more names, fixed before any result was seen."""
        grid = {k: [x * breadth for x in v] if k in ("n", "max_pairs") else v for k, v in self.grid.items()}
        return [dict(zip(grid, v)) for v in product(*grid.values())]


SPECS = {s.name: s for s in [
    Spec("momentum", momentum, {"lookback": [126, 189, 252], "n": [5, 10, 15]},
         "Winners of the past 6-12 months keep outperforming because information is absorbed slowly.",
         "score = P(t-21) / P(t-L) - 1; hold the top n with score > 0; weight proportional to 1/sigma(63d)",
         "Monthly rebalance. Skips the latest month to avoid short-term reversal."),
    Spec("reversal", reversal, {"days": [3, 5, 10], "n": [5, 10]},
         "Short-term underperformers in an uptrend rebound as liquidity demand fades.",
         "z = (r(d) - cross-sectional mean) / sigma(63d); hold the n most negative z above the 200-day average",
         "Weekly rebalance, so high turnover: costs decide the outcome."),
    Spec("low_volatility", low_volatility, {"lookback": [63, 126, 252], "n": [10, 15]},
         "Leverage-constrained investors overpay for volatile stocks, so calm ones earn more per unit of risk.",
         "score = -sigma(L); hold the n lowest, equal weight", "Monthly rebalance."),
    Spec("breakout", breakout, {"entry": [20, 55, 100], "exit": [10, 20]},
         "New highs mark trends that persist longer than a random walk would allow.",
         "enter if P > max(high, N1); exit if P < min(low, N2); size = 0.15% / sigma(20d), capped at 10%",
         "Holds cash when few names trend."),
    Spec("pairs", pairs, {"entry": [1.5, 2.0, 2.5], "max_pairs": [5, 10]},
         "Same-sector stocks with a common driver share a stationary spread that reverts.",
         "log Py = a + b log Px + e; Engle-Granger p < 0.05; trade |z(e)| > entry, exit at 0.5, stop at 4",
         "Short legs need stock futures. Spot prices stand in for futures, so basis and roll cost are ignored. "
         "About 110 pairs in the NIFTY 50 and 1,800 in the NIFTY 200 are tested per formation, so many pass by chance.",
         FUTURES, False),
]}

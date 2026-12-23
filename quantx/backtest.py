"""Event-driven daily portfolio simulator.

Timing contract: a target decided from data up to the close of day t is executed from the open
of day t+1. Orders are whole shares, pay itemised fees plus spread and square-root impact, and
may not exceed a fixed share of average traded value, so large orders fill over several days.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .costs import DELIVERY, CostModel
from .data import Panel
from .risk import ANN, stats


SETTLE_AFTER = 5  # sessions without a trade before a position is treated as delisted; one gap is not enough


@dataclass(frozen=True)
class Config:
    capital: float = 1e7
    costs: CostModel = DELIVERY
    participation: float = 0.05   # max share of 20-day average traded value per day
    long_only: bool = True        # NSE delivery cannot be held short overnight
    min_trade: float = 0.001      # skip rebalancing trades below this fraction of equity
    max_days: int = 5             # give up on the unfilled remainder of an order after this


@dataclass
class Result:
    returns: pd.Series
    equity: pd.Series
    turnover: pd.Series    # traded value / equity, both sides
    fees: float
    slippage: float
    orders: int
    partial: int
    weights: pd.DataFrame  # realised close-of-day weights
    cash: pd.Series        # what cash earned, session by session

    def summary(self) -> dict:
        yrs = len(self.returns) / ANN
        avg = float(self.equity.mean())
        return stats(self.returns, self.cash) | {
            "annual_turnover": float(self.turnover.sum() / yrs),
            "annual_cost_drag": (self.fees + self.slippage) / avg / yrs,
            "fees": self.fees, "slippage": self.slippage, "orders": self.orders, "partial_fills": self.partial}


def simulate(panel: Panel, targets: pd.DataFrame, cfg: Config = Config(), start: int = 0) -> Result:
    """targets: date x symbol weights. An all-NaN row means "keep the current holdings"."""
    T = targets.reindex(index=panel.dates, columns=panel.symbols).to_numpy(float)
    decide = ~np.isnan(T).all(axis=1)
    T = np.nan_to_num(T)
    if cfg.long_only and (T < 0).any():
        raise ValueError("negative weight in a long-only simulation")
    O = panel.open.to_numpy(float)
    C = panel.close.ffill().to_numpy(float)
    # Both are read at row i-1 for an order executed on day i.
    adv = panel.turnover.rolling(20, min_periods=5).mean().to_numpy(float)
    vol = panel.returns.rolling(20, min_periods=5).std().to_numpy(float)
    earned = panel.cash.to_numpy(float)
    n, m = C.shape
    cash, pos = cfg.capital, np.zeros(m)
    equity, traded = np.full(n, np.nan), np.zeros(n)
    W = np.zeros((n, m))
    fees = slip_cost = 0.0
    orders = partial = age = 0
    want: np.ndarray | None = None  # share target still being worked
    c = cfg.costs
    equity[start] = cash
    traded_on = np.isfinite(panel.close.to_numpy(float))
    final = np.where(traded_on.any(axis=0), n - 1 - traded_on[::-1].argmax(axis=0), -1)  # last session with a price
    for i in range(start + 1, n):
        cash += max(min(cash, equity[i - 1]), 0.0) * earned[i]
        gone = (final <= i - SETTLE_AFTER) & (pos != 0)
        if gone.any():  # delisted or merged away: settle at the last price, paying normal fees
            val = np.where(gone, pos * C[i], 0.0)
            fee = c.fees(val, val < 0) * gone
            cash += float((val - fee).sum())
            fees += float(fee.sum())
            traded[i] += float(np.abs(val).sum())
            pos = np.where(gone, 0.0, pos)
        if decide[i - 1]:
            px = np.where(np.isfinite(O[i]), O[i], C[i - 1])
            eq = cash + np.nansum(pos * px)
            with np.errstate(invalid="ignore", divide="ignore"):
                want = np.where(np.isfinite(px), np.trunc(T[i - 1] * eq / px), 0.0)
                small = np.abs(want - pos) * px < cfg.min_trade * eq
            want = np.where(small & (T[i - 1] != 0), pos, want)
            age = 0
        if want is not None:
            px = O[i]
            live = np.isfinite(px) & (np.nan_to_num(adv[i - 1]) > 0)
            p = np.where(live, px, 1.0)
            need = np.where(live, want - pos, 0.0)
            cap = np.floor(cfg.participation * np.nan_to_num(adv[i - 1]) / p)
            qty = np.clip(need, -cap, cap)
            s = c.slippage(qty * p, np.nan_to_num(adv[i - 1]), vol[i - 1])
            fill = p * (1 + np.sign(qty) * s)
            fee = c.fees(qty * fill, qty > 0) * (qty != 0)
            if cfg.long_only:  # sells fund buys; scale buys down rather than borrow
                buy = qty > 0
                have = cash + float((-qty * fill - fee)[~buy].sum())
                cost = float((qty * fill + fee)[buy].sum())
                if cost > have:
                    qty = np.where(buy, np.floor(qty * max(have, 0) / cost), qty)
                    want = np.where(buy, pos + qty, want)  # the target was unaffordable, not illiquid
                    fee = c.fees(qty * fill, qty > 0) * (qty != 0)
            cash -= float((qty * fill + fee).sum())
            pos = pos + qty
            fees += float(fee.sum())
            slip_cost += float((np.abs(qty) * p * s).sum())
            traded[i] += float((np.abs(qty) * fill).sum())
            orders += int((qty != 0).sum())
            unfilled = np.abs(want - pos) > 0
            partial += int((unfilled & (qty != 0)).sum())
            age += 1
            if not unfilled.any() or age >= cfg.max_days:
                want = None
        val = np.nan_to_num(pos * C[i])
        equity[i] = cash + val.sum()
        if equity[i] <= 0:
            raise RuntimeError(f"account wiped out on {panel.dates[i].date()}")
        W[i] = val / equity[i]
    idx = panel.dates[start:]
    eq = pd.Series(equity[start:], idx)
    return Result(eq.pct_change().iloc[1:], eq, pd.Series(traded[start:], idx) / eq, fees, slip_cost,
                  orders, partial, pd.DataFrame(W[start:], idx, panel.symbols), panel.cash.iloc[start:])

"""Run one strategy through both engines.

`match` gives the simulator exactly the standard backtester's assumptions, so the two must agree. Only then does a
difference seen later, with realistic assumptions switched on, say something about the assumptions and not about a bug.

The standard assumptions, all kept here on purpose:
  - quantities are worked out at the opening price they then trade at, which nobody can do in practice
  - every purchase is cut alike when cash runs short
  - a market-neutral book borrows shares free of charge, without margin, and may spend the proceeds
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd

from .. import backtest
from ..costs import DELIVERY, FUTURES
from ..data import Panel
from .account import Margin
from .charges import DELIVERY_THEN, FUTURES_THEN
from .engine import Config, Modelled, Realistic, Run, View, simulate
from .orders import Target
from .risk import DESK, STOP_ATR, Limits
from .traded import Traded


class Weights:
    """Plays back target weights worked out in advance, one row at each close. A blank row means keep the holdings.
    The rows must not depend on later prices; `weights_use_only_the_past` tests that."""

    def __init__(self, weights: pd.DataFrame):
        self.rows, self.columns, self.values = {d: i for i, d in enumerate(weights.index)}, list(weights.columns), weights.to_numpy(float)

    def on_close(self, view: View) -> Target | list:
        i = self.rows.get(view.date)
        if i is None or np.isnan(self.values[i]).all():
            return []
        return Target({s: float(w) for s, w in zip(self.columns, self.values[i]) if np.isfinite(w) and w})


def standard_rules(panel: Panel, cfg: backtest.Config) -> dict:
    """The standard backtester's assumptions, in the simulator's terms."""
    return {"config": Config(capital=cfg.capital, share_costs=cfg.costs, keep=cfg.max_days, min_trade=cfg.min_trade, settle_after=backtest.SETTLE_AFTER,
                             funding="pro rata" if cfg.long_only else "unlimited",
                             **({} if cfg.long_only else {"borrow_rate": 0.0, "margin": Margin(short=0.0)})),
            "fills": Modelled(panel, cfg.costs, cfg.participation)}


def match(panel: Panel, weights: pd.DataFrame, cfg: backtest.Config = backtest.Config(), start: int = 0) -> dict:
    """Both engines on the same weights and assumptions, and how far apart they end up."""
    old = backtest.simulate(panel, weights, cfg, start)
    new = simulate(panel, Weights(weights), start=start, **standard_rules(panel, cfg))
    return {"standard": old, "event": new} | gaps(old, new)


def gaps(old: backtest.Result, new: Run) -> dict:
    traded = [f for f in new.fills if f.order >= 0]
    partial = 0
    for o in new.orders:     # a day's fill is partial when the order goes on, so the last is not when cash ended it there
        if o.fills:
            partial += len(o.fills) - (o.left == 0 or o.note == "not enough free cash for the rest")
    return {"equity_gap": float((new.curve["equity"] - old.equity).abs().max()),
            "fills": (old.orders, len(traded)), "partial": (old.partial, partial),
            "fees": (old.fees, new.account.fees), "slippage": (old.slippage, sum(abs(f.qty) * abs(f.price - f.reference) for f in traded))}


def weights_use_only_the_past(panel: Panel, make, weights: pd.DataFrame, rows) -> list[str]:
    """Work the weights out again with everything after each chosen row deleted; returns the dates where they differ."""
    bad = []
    for i in rows:
        again = make(panel.until(i + 1)).iloc[i].to_numpy(float)
        if not np.allclose(again, weights.iloc[i].to_numpy(float), rtol=1e-9, atol=1e-12, equal_nan=True):
            bad.append(str(panel.dates[i].date()))
    return bad


def realistic_steps(panel: Panel, cfg: backtest.Config, traded: Traded) -> list[tuple[str, dict]]:
    """The standard assumptions, then each realistic one switched on in turn and left on. What a step changes depends on
    the steps before it, so the differences add up but are not independent."""
    base = standard_rules(panel, cfg)
    then = {DELIVERY.name: DELIVERY_THEN, FUTURES.name: FUTURES_THEN}[cfg.costs.name]
    dated = replace(base["config"], share_costs=then)
    early = replace(dated, sized="close")
    real = lambda ticks: Realistic(panel, traded, cfg.costs, cfg.participation, ticks)
    return [("standard assumptions", base),
            ("traded prices, whole shares, splits and payouts", base | {"traded": traded}),
            ("charges as they were on each date", base | {"traded": traded, "config": dated}),
            ("quantities fixed the evening before", base | {"traded": traded, "config": early}),
            ("stuck prices and the day's real volume", {"traded": traded, "config": early, "fills": real(False)}),
            ("spread at least one price step", {"traded": traded, "config": early, "fills": real(True)})]


def limit_steps(rules: dict, hedged: bool) -> list[tuple[str, dict]]:
    """A run without risk limits, then with each switched on in turn and left on. A hedged book gets no stops: closing one
    side alone would leave a bet on the market in place of a hedge."""
    off = Limits(max_position=None, max_sector=None, max_gross=None, daily_loss=None, max_drawdown=None, stop_ranges=None, risk_per_trade=None)
    sizes = replace(off, max_position=DESK.max_position, max_sector=DESK.max_sector, max_gross=DESK.max_gross)
    calm = replace(sizes, daily_loss=DESK.daily_loss)
    stops = replace(calm, stop_ranges=STOP_ATR, risk_per_trade=DESK.risk_per_trade)
    steps = [("no limits", None), ("share, sector and total limits", sizes), ("no buying after a 2% daily loss", calm)]
    if not hedged:
        steps += [("stops at 2.5 daily ranges, 0.5% at risk", stops), ("targets at 5 daily ranges", replace(stops, target_ranges=2 * STOP_ATR))]
    final = replace(calm if hedged else stops, max_drawdown=DESK.max_drawdown)
    return [(name, rules | {"config": replace(rules["config"], limits=x)}) for name, x in
            steps + [("all but targets, and out after a 12% fall", final), ("only out after a 12% fall", replace(off, max_drawdown=DESK.max_drawdown))]]

"""With the same assumptions, the simulator and the standard backtester must agree."""
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from quantx import backtest
from quantx.backtest import Config
from quantx.costs import DELIVERY
from quantx.sim import engine
from quantx.sim.compare import Weights, match, standard_rules, weights_use_only_the_past
from quantx.sim.engine import simulate
from quantx.strategies import SPECS, equal_weight


def agree(r):
    assert r["equity_gap"] < 0.01, r["equity_gap"]        # a paisa, on Rs 1 crore and over years
    assert r["fills"][0] == r["fills"][1] and r["partial"][0] == r["partial"][1]
    assert r["fees"][0] == pytest.approx(r["fees"][1], abs=0.01) and r["slippage"][0] == pytest.approx(r["slippage"][1], abs=0.01)


@pytest.mark.parametrize("name", SPECS)
def test_every_strategy_gives_the_same_result(panel, name):
    spec = SPECS[name]
    for params in (spec.configs()[0], spec.configs()[-1]):
        r = match(panel, spec.fn(panel, **params), Config(costs=spec.costs, long_only=spec.long_only), 252)
        agree(r)
        assert r["fills"][0] > 20


def test_large_orders_that_take_days_agree(panel):
    r = match(panel, SPECS["reversal"].fn(panel), Config(capital=2e10), 252)
    agree(r)
    assert r["partial"][0] > 100 and any(o.status == "expired" for o in r["event"].orders)


def test_an_order_is_given_up_after_the_same_day(panel):
    w = pd.DataFrame(np.nan, panel.dates, panel.symbols)
    w.iloc[300] = 0.0
    w.iloc[300, 0] = 1.0
    r = match(panel, w, Config(capital=5e9))
    agree(r)
    assert r["fills"] == (5, 5) and r["event"].orders[0].status == "expired"


def test_purchases_cut_for_lack_of_cash_agree(panel):
    w = equal_weight(panel) * 1.5       # asks for more than there is
    r = match(panel, w, Config(costs=DELIVERY.scaled(3)), 100)
    agree(r)
    assert sum("free cash" in o.note for o in r["event"].orders) > 20 and r["event"].curve["cash"].min() >= 0


def test_an_order_part_filled_then_cut_for_cash_is_counted_alike(panel):
    w = pd.DataFrame(np.nan, panel.dates, panel.symbols)
    w.iloc[300] = 0.0
    w.iloc[300, :2] = 0.8        # 160% of the account, bought over several days, so the cash ends part-way
    r = match(panel, w, Config(capital=3e7))
    agree(r)
    assert any(len(o.fills) > 1 and o.note == "not enough free cash for the rest" for o in r["event"].orders)


def test_a_share_that_stops_trading_is_written_off_alike(panel):
    w = pd.DataFrame(np.nan, panel.dates, panel.symbols)
    w.iloc[610] = 0.0
    w.loc[panel.dates[610], ["S09", "S00"]] = 0.4
    r = match(panel, w, Config())
    agree(r)
    gone = r["event"].log.of("DELISTED")
    assert [e.data["symbol"] for e in gone] == ["S09"] and gone[0].time.date() == panel.dates[624].date()


def test_a_short_halt_is_not_a_delisting(panel):
    p = panel.until(700)
    for f in ("open", "high", "low", "close", "volume", "turnover"):
        x = getattr(p, f).copy()
        x.iloc[500:504, 0] = np.nan
        setattr(p, f, x)
    w = pd.DataFrame(np.nan, p.dates, p.symbols)
    w.iloc[490] = 0.0
    w.iloc[490, 0] = 0.9
    r = match(p, w, Config())
    agree(r)
    assert not r["event"].log.of("DELISTED") and "S00" in r["event"].account.positions


def test_an_agreement_is_not_automatic(panel):
    """Each assumption matters: change any one and the engines part."""
    w = equal_weight(panel) * 1.5       # short of cash every month, so the way it is shared out matters too
    cfg = Config()
    old = backtest.simulate(panel, w, cfg, 252).equity
    same = standard_rules(panel, cfg)
    gap = lambda **k: (simulate(panel, Weights(w), start=252, **{**same, **k}).curve["equity"] - old).abs().max()
    assert gap() < 0.01
    for change in ({"delay": 2}, {"min_trade": 0.01}, {"funding": "in order"}, {"share_costs": DELIVERY.scaled(1.1)}):
        assert gap(config=replace(same["config"], **change)) > 100, change
    assert gap(fills=engine.AtOpen(0.0)) > 100


@pytest.mark.parametrize("name", SPECS)
def test_deleting_the_future_changes_no_weight(panel, name):
    make = SPECS[name].fn
    assert weights_use_only_the_past(panel, make, make(panel), (420, 505, 640)) == []


def test_a_strategy_that_peeks_is_named(panel):
    peek = lambda p: (p.close.shift(-1) > p.close).astype(float) / 12
    assert weights_use_only_the_past(panel, peek, peek(panel), (420, 505)) == [str(panel.dates[i].date()) for i in (420, 505)]


def test_a_target_replaces_unfinished_orders(panel):
    w = pd.DataFrame(np.nan, panel.dates, panel.symbols)
    w.iloc[300], w.iloc[302] = 0.0, 0.0
    w.iloc[300, 0] = 1.0
    r = match(panel, w, Config(capital=5e10))
    agree(r)
    assert r["event"].orders[0].note == "replaced by a new target" and r["event"].orders[1].qty == -r["event"].orders[0].filled

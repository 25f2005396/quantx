"""Realistic fills: order types, splits and payouts, stuck prices, day volume, dated charges. Expected values are worked by hand."""
import numpy as np
import pandas as pd
import pytest

from quantx.costs import DELIVERY, FUTURES, CostModel
from quantx.data import Panel
from quantx.sim import charges, traded
from quantx.sim.compare import Weights, gaps, realistic_steps, standard_rules
from quantx.sim.engine import Config, Realistic, simulate
from quantx.sim.orders import Target, Want
from quantx.sim.traded import Traded
from quantx.backtest import Config as Standard

FREE = {"share_costs": CostModel("free", 0, 0, 0, 0, 0, 0, sebi=0)}


def bars(*rows, volume=1e6, start="2025-01-06") -> Panel:
    """One share, X, from Monday 6 January 2025; each row is (open, high, low, close)."""
    d = pd.bdate_range(start, periods=len(rows), name="date")
    o, h, l, c = (pd.DataFrame({"X": [float(r[k]) for r in rows]}, d) for k in range(4))
    v = pd.DataFrame({"X": np.broadcast_to(np.asarray(volume, float), len(rows))}, d)
    return Panel(o, h, l, c, v, v * c, c.notna(), pd.Series("A", ["X"]), pd.DataFrame({"^NSEI": 100.0}, d), cash=pd.Series(0.0, d))


def with_events(p, split=None, payout=None) -> Traded:
    t = traded.plain(p)
    for frame, what in ((t.split, split), (t.payout, payout)):
        for i, v in (what or {}).items():
            frame.iloc[i, 0] = v
    return t


class Plan:
    def __init__(self, plan):
        self.plan, self.day, self.views = plan, -1, []

    def on_close(self, view):
        self.day += 1
        self.views.append(view)
        return self.plan.get(self.day, [])


FLAT = (100, 100, 100, 100)
run = lambda p, plan, capital=10_000, fills=None, t=None, **k: simulate(p, Plan(plan), Config(capital=capital, **{**FREE, **k}), fills=fills, traded=t)
what = lambda r: [(f.qty, f.price, f.time[8:16]) for f in r.fills]


# --- limit and stop orders

@pytest.mark.parametrize("day, expected", [
    ((97, 99, 96, 98), [(10, 97, "07T09:15")]),        # opened better than the limit: the open
    ((100, 101, 96, 100), [(10, 98, "07T15:30")]),     # traded through it: the limit, never better
    ((100, 101, 98, 100), []),                         # only touched: others were in the queue first
    ((100, 101, 99, 100), []),
])
def test_a_limit_to_buy(day, expected):
    assert what(run(bars(FLAT, day), {0: [Want("X", 10, limit=98)]})) == expected


@pytest.mark.parametrize("day, expected", [
    ((103, 104, 100, 101), [(-10, 103, "08T09:15")]),
    ((100, 104, 100, 101), [(-10, 102, "08T15:30")]),
    ((100, 102, 100, 101), []),
])
def test_a_limit_to_sell(day, expected):
    assert what(run(bars(FLAT, FLAT, day), {0: [Want("X", 10)], 1: [Want("X", -10, limit=102)]}))[1:] == expected


@pytest.mark.parametrize("day, expected", [
    ((90, 92, 88, 91), [(-10, 90, "08T09:15")]),       # opened below the stop: no protection from a gap
    ((100, 101, 94, 96), [(-10, 95, "08T15:30")]),
    ((100, 101, 95, 96), [(-10, 95, "08T15:30")]),     # touching a stop does set it off
    ((100, 101, 96, 97), []),
])
def test_a_stop_to_sell(day, expected):
    assert what(run(bars(FLAT, FLAT, day), {0: [Want("X", 10)], 1: [Want("X", -10, stop=95)]}))[1:] == expected


def test_a_stop_to_buy_waits_for_the_rise():
    r = run(bars(FLAT, (100, 104, 99, 103), (103, 107, 102, 106)), {0: [Want("X", 10, stop=105)]})
    assert what(r) == [(10, 105, "08T15:30")] and [e.data["stop"] for e in r.log.of("ORDER_TRIGGERED")] == [105]


def test_slippage_hurts_a_stop_but_never_breaks_a_limit():
    p = bars(FLAT, FLAT, (100, 103, 94, 100))
    r = run(p, {0: [Want("X", 10)], 1: [Want("X", -4, stop=95), Want("X", -4, limit=102)]}, slippage=0.01)
    assert [f.price for f in r.fills] == pytest.approx([101, 95 * 0.99, 102])


def test_when_both_were_reached_the_stop_came_first():
    p = bars(FLAT, FLAT, (100, 111, 89, 105), FLAT)
    pair = [Want("X", -10, limit=110, pair="exit"), Want("X", -10, stop=90, pair="exit")]
    r = run(p, {0: [Want("X", 10)], 1: pair})
    assert what(r)[1:] == [(-10, 90, "08T15:30")]
    assert (r.orders[1].status, r.orders[1].note) == ("cancelled", "the other order of the pair traded")


def test_a_part_filled_order_shrinks_its_pair():
    pair = [Want("X", -40, limit=110, pair="exit"), Want("X", -40, stop=90, pair="exit")]
    p = bars(*[(100, 101, 99, 100)] * 6, (100, 111, 100, 105), (100, 100, 85, 88), volume=[1000] * 6 + [100, 1000])
    r = run(p, {4: [Want("X", 40)], 5: pair}, fills=Realistic(p, traded.plain(p), CostModel("free", 0, 0, 0, 0, 0, 0, half_spread=0, impact=0), ticks=False))
    assert what(r) == [(40, 100, "13T09:15"), (-5, 110, "14T15:30"), (-35, 90, "15T15:30")]       # 5% of 100 shares, then the rest


def test_an_order_part_filled_at_the_open_gets_no_second_chance_that_day():
    class Four:
        def offer(self, order, price, i, used):
            return min(order.left, 4), price
    r = run(bars(FLAT, (97, 99, 90, 95), (97, 99, 90, 95)), {0: [Want("X", 10, limit=98)]}, fills=Four())
    assert what(r) == [(4, 97, "07T09:15"), (4, 97, "08T09:15")]


def test_a_limit_order_lasts_as_long_as_it_says():
    p = bars(FLAT, FLAT, FLAT, (100, 100, 90, 95))
    assert not run(p, {0: [Want("X", 1, limit=95, keep=2)]}).fills
    assert run(p, {0: [Want("X", 1, limit=95, keep=3)]}).fills


@pytest.mark.parametrize("bad", [{"limit": 1.0, "stop": 2.0}, {"limit": 0.0}, {"stop": float("nan")}, {"keep": 0}])
def test_senseless_orders_are_rejected(bad):
    assert run(bars(FLAT, FLAT), {0: [Want("X", 1, **bad)]}).orders[0].status == "rejected"


# --- splits and payouts

def test_a_split_and_a_payout_by_hand():
    p = bars(FLAT, (100, 100, 100, 100), (62, 62, 62, 62), (62, 62, 62, 62))
    r = run(p, {0: [Want("X", 41)]}, t=with_events(p, split={2: 1.5}, payout={2: 4}))
    # 41 shares for 4,100. Then Rs 4 each = 164; the mark falls to 96, and 41 become 61.5 at 64. Half a share is sold for 32
    assert r.account.positions["X"].qty == 61 and r.account.payouts == 164
    assert r.account.cash == 5900 + 164 + 32 and r.curve["equity"].iloc[-1] == 6096 + 61 * 62
    assert [e.kind for e in r.log.events if e.kind in ("PAYOUT", "SPLIT")] == ["PAYOUT", "SPLIT"]


def test_waiting_orders_are_restated_for_a_split():
    p = bars((1000,) * 4, (1000,) * 4, (100, 100, 91, 95), (95,) * 4)
    r = run(p, {0: [Want("X", 3)], 1: [Want("X", -3, stop=920)]}, t=with_events(p, split={2: 10}))
    assert what(r)[1:] == [(-30, 92, "08T15:30")] and not r.account.positions


def test_whoever_is_short_pays_the_payout():
    from quantx.sim.account import Account, Margin
    a = Account(1000, Margin(short=0.0))
    a.trade("", "X", "share", -10, 50, 0)
    a.payout("", "X", 2)
    assert a.cash == 1480 and a.payouts == -20
    a.check(everything=True)


def test_events_are_read_from_the_three_series():
    d = pd.bdate_range("2025-01-06", periods=30)
    t = pd.Series(100.0, d); t.iloc[10:] = 50.0; t.iloc[20:] = 49.0
    vendor = t.copy(); vendor.iloc[:10] = 50.0; vendor.iloc[15] *= 1.03       # one bad vendor price
    full = vendor.copy(); full.iloc[:20] *= 0.98                              # Rs 1 on Rs 50
    split, paid = traded.events(t, vendor, full)
    assert split[split != 1].to_dict() == {d[10]: 2.0} and paid[paid > 0].round(9).to_dict() == {d[20]: 1.0}
    split, paid = traded.events(t, vendor, vendor, (str(d[10].date()),))
    assert (split == 1).all() and paid[d[10]] == 50.0            # the same step on a demerger's day is value paid out


# --- what the day allowed

LIMIT_DOWN = [(100, 101, 99, 100)] * 6 + [(90, 90, 90, 90), (92, 94, 91, 93)]


def test_nothing_can_be_sold_while_stuck_at_the_lower_limit():
    p = bars(*LIMIT_DOWN)
    zero = CostModel("free", 0, 0, 0, 0, 0, 0, half_spread=0, impact=0)
    r = run(p, {4: [Want("X", 10)], 5: [Want("X", -10)]}, fills=Realistic(p, traded.plain(p), zero, ticks=False))
    assert what(r) == [(10, 100, "13T09:15"), (-10, 92, "15T09:15")]
    r = run(p, {5: [Want("X", 10)]}, fills=Realistic(p, traded.plain(p), zero, ticks=False))
    assert what(r) == [(10, 90, "14T09:15")]        # sellers were there, so a buyer is served


def test_orders_share_the_volume_that_really_traded():
    p = bars(*[(100, 101, 99, 100)] * 7, volume=[1000] * 6 + [200])
    r = run(p, {5: [Want("X", 7), Want("X", 7)]}, keep=1, fills=Realistic(p, traded.plain(p), CostModel("free", 0, 0, 0, 0, 0, 0, half_spread=0, impact=0), ticks=False))
    assert [o.filled for o in r.orders] == [7, 3]         # 5% of 200


def test_the_spread_is_at_least_one_price_step():
    p = bars(*[(10, 10.1, 9.9, 10)] * 7, volume=1e9)
    r = run(p, {5: [Want("X", 1)]}, fills=Realistic(p, traded.plain(p), CostModel("free", 0, 0, 0, 0, 0, 0, impact=0)))
    assert r.fills[0].price == pytest.approx(10.005)      # January 2025: a step of one paisa


def test_price_steps_by_date():
    assert [float(charges.tick(d, x)) for d, x in (("2024-06-09", 80), ("2024-06-10", 80), ("2024-06-10", 3000), ("2025-04-15", 3000), ("2025-04-15", 150000))] == [0.05, 0.01, 0.05, 0.1, 5.0]


# --- sizes fixed the evening before

def test_sizes_fixed_at_the_close_do_not_know_the_open():
    p = bars(FLAT, (80, 80, 80, 80), (80, 80, 80, 80))
    held = lambda sized: run(p, {0: Target({"X": 0.5})}, sized=sized).account.positions["X"].qty
    assert held("close") == 50 and held("open") == 62


def test_a_late_target_still_trades_when_a_newer_one_is_on_its_way():
    p = bars(*[FLAT] * 5)
    for sized in ("open", "close"):
        r = run(p, {0: Target({"X": 0.5}), 1: Target({"X": 0.2})}, sized=sized, delay=2)
        assert what(r) == [(50, 100, "08T09:15"), (-30, 100, "09T09:15")]
    assert r.orders[0].decided.startswith("2025-01-07T15:30")          # sized the evening before it trades


# --- charges by date

def test_todays_charges_are_unchanged():
    now = charges.DELIVERY_THEN.on("2026-12-24"), charges.FUTURES_THEN.on("2026-12-24")
    for x, y in zip(now, (DELIVERY, FUTURES)):
        assert x.fees(1e6, True) == y.fees(1e6, True) and x.fees(1e6, False) == y.fees(1e6, False)


def test_charges_in_2018_by_hand():
    c = charges.DELIVERY_THEN.on("2018-03-01")
    # Rs 1 lakh bought: STT 100, stamp 10, exchange 3.25, SEBI 0.20, GST 18% of 3.45 = 0.621
    assert float(c.fees(1e5, True)) == pytest.approx(114.071) and float(c.fees(1e5, False)) == pytest.approx(114.071 + 15.34)
    assert float(charges.FUTURES_THEN.on("2018-03-01").stt_sell) == pytest.approx(0.0001 + 0.00003)


def test_a_run_pays_what_applied_that_day():
    p = bars(FLAT, FLAT, start="2020-06-29")
    q = bars(FLAT, FLAT, start="2020-06-30")
    fee = lambda p: run(p, {0: [Want("X", 90)]}, share_costs=charges.DELIVERY_THEN).fills[0].fee
    assert fee(q) - fee(p) == pytest.approx(9000 * 0.00005)       # stamp duty rose from 0.010% to 0.015% on 1 July 2020
    with pytest.raises(ValueError):
        charges.DELIVERY_THEN.on("2016-01-01")


# --- everything together

def test_steps_begin_where_the_standard_backtester_is(panel):
    from quantx import backtest
    from quantx.strategies import SPECS
    w, cfg = SPECS["momentum"].fn(panel), Standard()
    old = backtest.simulate(panel, w, cfg, 252)
    steps = realistic_steps(panel, cfg, traded.plain(panel))
    first = simulate(panel, Weights(w), start=252, **steps[0][1])
    assert gaps(old, first)["equity_gap"] < 0.01
    last = simulate(panel, Weights(w), start=252, **steps[-1][1])
    last.account.check(everything=True)
    assert abs(last.curve["equity"].iloc[-1] - first.curve["equity"].iloc[-1]) > 1000 and last.curve["cash"].min() >= 0


def test_later_prices_change_no_earlier_realistic_fill(panel):
    from quantx.strategies import SPECS
    w = SPECS["breakout"].fn(panel)
    def fills(p):
        r = simulate(p, Weights(w.iloc[:len(p.dates)]), start=252, **realistic_steps(p, Standard(), traded.plain(p))[-1][1])
        return [(f.time, f.symbol, f.qty, f.price, f.fee) for f in r.fills]
    short = fills(panel.until(500))
    assert short and short == fills(panel)[:len(short)]

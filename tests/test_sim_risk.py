"""Risk limits, stops and targets, margin calls. Expected values are worked by hand."""
import numpy as np
import pandas as pd
import pytest

from quantx import agents
from quantx.backtest import Config as Standard
from quantx.sim import traded
from quantx.sim.account import Margin
from quantx.sim.compare import Weights, limit_steps, realistic_steps
from quantx.sim.engine import Config, Engine, Instrument, simulate
from quantx.sim.orders import Target, Want
from quantx.sim.risk import Limits
from quantx.strategies import SPECS
from test_sim_fills import FREE, Plan, bars, what, with_events

OFF = dict(max_position=None, max_sector=None, max_gross=None, daily_loss=None, max_drawdown=None, stop_ranges=None, risk_per_trade=None)
only = lambda **k: Limits(**{**OFF, **k})
USUAL = (100, 101, 99, 100)            # a daily range of 2, or 2% of the price
WARM = [USUAL] * 6                     # Monday 6 to Monday 13 January 2025
BUY = {5: [Want("X", 10)]}             # trades on Tuesday 14 January


def run(p, plan, limits, capital=10_000, t=None, **k):
    return simulate(p, Plan(plan), Config(capital=capital, limits=limits, **{**FREE, **k}), traded=t)


def test_the_numbers_are_the_practice_accounts():
    a, b = agents.Limits(), Limits()
    assert all(getattr(a, k) == getattr(b, k) for k in ("max_position", "max_sector", "max_gross", "daily_loss", "max_drawdown", "risk_per_trade"))
    with pytest.raises(ValueError):
        Limits(daily_loss=0)


# --- limits on size

def test_weights_are_cut_by_hand():
    lim = only(max_position=0.3, max_sector=0.4, max_gross=0.6)
    out, notes = lim.fit({"A": 0.5, "B": 0.2, "C": 0.3}, {}, {"A": "banks", "B": "banks", "C": "oil"})
    # A to 30%; banks 50% to 40%: A 24, B 16; with C 70%, to 60%: times 6/7
    assert {s: round(w, 6) for s, w in out.items()} == {"A": 0.205714, "B": 0.137143, "C": 0.257143} and len(notes) == 3


def test_a_hedged_pair_in_one_sector_counts_its_larger_side():
    out, notes = only(max_sector=0.3).fit({"A": 0.3, "B": -0.3}, {}, {"A": "banks", "B": "banks"})
    assert out == {"A": 0.3, "B": -0.3} and not notes


def test_the_largest_shares_are_kept():
    assert only(max_names=2).fit({"A": 0.1, "B": 0.3, "C": 0.2}, {}, {})[0] == {"B": 0.3, "C": 0.2}


def test_a_wide_stop_means_a_small_holding():
    lim = Limits()             # 0.5% at risk, stop 2.5 ranges away
    assert lim.share(0.01) == 0.10 and lim.share(0.04) == pytest.approx(0.05) and lim.share(np.nan) == 0


def test_a_single_order_is_cut_or_refused():
    p = bars(*WARM, *[USUAL] * 3)
    r = run(p, {5: [Want("X", 30)], 6: [Want("X", 5)], 7: [Want("X", -10)]}, only(max_position=0.2))
    assert [(o.qty, o.status) for o in r.orders] == [(20, "filled"), (5, "rejected"), (-10, "filled")]
    assert r.log.of("RISK_CHECK")[0].data["reason"] == "cut to 20 by the limit for one share"


def test_two_orders_the_same_evening_share_the_room():
    r = run(bars(*WARM, USUAL), {5: [Want("X", 15), Want("X", 15)]}, only(max_position=0.2))
    assert [o.qty for o in r.orders] == [15, 5]


def test_the_room_left_counts_everything_else_held():
    lim, sector = only(max_position=0.5, max_sector=0.6, max_gross=0.9), {"A": "banks", "B": "banks", "C": "oil", "D": "tea"}
    book = {"A": 0.4, "C": 0.4, "X": 0.0}
    assert lim.room("B", 1, book, 0.02, sector) == (pytest.approx(0.1), "the limit on everything held")
    assert lim.room("B", 1, {"A": 0.4}, 0.02, sector) == (pytest.approx(0.2), "the limit for banks")
    assert lim.room("D", 1, {"A": 0.2}, 0.02, sector) == (0.5, "the limit for one share")
    assert lim.room("A", 1, {"A": 0.4}, 0.02, sector)[0] == 0.5            # its own holding does not count against it


def test_size_uses_only_ranges_already_seen():
    wild = (100, 140, 60, 100)
    for sized in ("open", "close"):
        r = run(bars(*WARM, wild, USUAL), {5: Target({"X": 1.0})}, only(max_position=1.0, stop_ranges=2.5, risk_per_trade=0.005), capital=10_500, sized=sized)
        assert r.fills[0].qty == 10           # 0.5% at risk over a stop 5% away: 10% of 10,500


# --- stops and targets

@pytest.mark.parametrize("days, expected", [
    ([(100, 101, 94, 97)], [(-10, 95, "14T15:30")]),                          # the day it was bought
    ([USUAL, (93, 94, 92, 93)], [(-10, 93, "15T09:15")]),                     # a gap below it
    ([USUAL, (100, 111, 99, 108)], [(-10, 110, "15T15:30")]),
    ([USUAL, (100, 111, 94, 108)], [(-10, 95, "15T15:30")]),                  # both: the stop
    ([USUAL, USUAL], []),
])
def test_what_is_bought_gets_a_stop_and_a_target(days, expected):
    r = run(bars(*WARM, *days, USUAL), BUY, only(stop_ranges=2.5, target_ranges=5))
    got = [(q, round(price, 9), when) for q, price, when in what(r)]
    assert got[0] == (10, 100, "14T09:15") and got[1:] == expected
    assert sum(o.by == "guard" and o.status == "filled" for o in r.orders) == len(expected)


def test_a_short_is_protected_the_other_way_round():
    p = bars(*WARM, USUAL, (100, 106, 99, 104), USUAL)
    r = run(p, {5: [Want("X", -10)]}, only(stop_ranges=2.5), borrow_rate=0.0, margin=Margin(short=0.2))
    assert what(r) == [(-10, 100, "14T09:15"), (10, 105, "15T15:30")] and not r.account.positions


def test_a_holding_that_turns_round_gets_a_new_stop():
    p = bars(*WARM, USUAL, USUAL, (100, 106, 99, 104), USUAL)
    r = run(p, {5: [Want("X", 10)], 6: [Want("X", -20)]}, only(stop_ranges=2.5), borrow_rate=0.0, margin=Margin(short=0.2))
    guards = [(o.qty, round(o.stop, 9), o.status) for o in r.orders if o.by == "guard"]
    assert guards == [(-10, 95, "cancelled"), (10, 105, "filled")] and not r.account.positions


def test_a_stop_follows_splits_and_payouts():
    p = bars(*WARM, USUAL, (48, 48.5, 46.4, 47), (47, 47, 46, 46))
    r = run(p, BUY, only(stop_ranges=2.5), t=with_events(p, split={7: 2}, payout={7: 2}))
    # The stop at 95 becomes 93 after the payout and 46.50 after the split
    assert what(r)[1:] == [(-20, 46.5, "15T15:30")]


def test_what_a_stop_sold_is_not_bought_back_until_the_strategy_lets_go():
    p = bars(*WARM, USUAL, (100, 101, 94, 97), *[USUAL] * 5)
    keep, drop = Target({"X": 0.1}), Target({})
    r = run(p, {5: keep, 7: keep, 8: keep, 9: drop, 10: keep}, only(stop_ranges=2.5))
    assert [f[2][:2] for f in what(r)] == ["14", "15", "21"]


def test_a_stop_and_a_sale_on_the_same_morning_sell_once():
    p = bars(*WARM, USUAL, (93, 94, 92, 93), USUAL)
    r = run(p, {**BUY, 6: [Want("X", -10)]}, only(stop_ranges=2.5), borrow_rate=0.0, margin=Margin(short=0.2))
    assert sum(f.qty for f in r.fills) == 0 and len(r.fills) == 2 and not r.account.positions


def test_a_guard_always_covers_exactly_what_is_held(panel):
    class Watched(Engine):
        seen = 0
        def _value(self, when, i):
            super()._value(when, i)
            for s, x in self.acc.positions.items():
                g = [o for o in self.live if o.by == "guard" and o.symbol == s]
                assert self.killed or [o.left for o in g] == [-x.qty] * 2, (s, x.qty, [(o.left, o.status) for o in g])
                Watched.seen += 1
    rules = realistic_steps(panel, Standard(), traded.plain(panel))[-1][1]
    rules["config"] = Config(**{**vars(rules["config"]), "limits": Limits(target_ranges=5, max_drawdown=None)})
    for name in ("reversal", "breakout"):
        r = Watched(panel, Weights(SPECS[name].fn(panel)), start=252, **rules).run()
        assert min(x.qty for x in r.account.positions.values()) > 0 if r.account.positions else True
        assert sum(o.by == "guard" and o.status == "filled" for o in r.orders) > 10
    assert Watched.seen > 500


# --- limits on losses

def test_buying_waits_until_the_bad_days_are_over():
    p = bars(*WARM, USUAL, (100, 100, 90, 90), (90, 91, 87, 87), (87, 88, 86, 87), (87, 88, 86, 87))
    plan = {5: Target({"X": 0.5}), 7: Target({"X": 0.8})}
    r = run(p, plan, only(daily_loss=0.01))
    # Down 5% on the 15th and 1.6% on the 16th; the 17th is quiet, so the purchase of the 15th is made on the 20th
    assert [f[2][:2] for f in what(r)] == ["14", "20"] and len(r.log.of("PUT_OFF")) == 1


def test_a_bad_day_does_not_stop_a_sale():
    p = bars(*WARM, USUAL, (100, 100, 90, 90), (90, 91, 89, 90))
    r = run(p, {5: Target({"X": 0.5}), 7: Target({"X": 0.1})}, only(daily_loss=0.01))
    assert [q for q, *_ in what(r)] == [50, -40]


def test_too_deep_a_fall_ends_trading_for_good():
    p = bars(*WARM, USUAL, (100, 100, 80, 80), (82, 83, 81, 82), *[USUAL] * 3)
    r = run(p, {5: Target({"X": 0.9}), 8: Target({"X": 0.9}), 9: [Want("X", 5)]}, only(max_drawdown=0.12))
    assert what(r) == [(90, 100, "14T09:15"), (-90, 82, "16T09:15")]       # 18% down at the close; out at the next open, whatever it is
    assert len(r.curve) == 12 and r.curve["equity"].iloc[-1] == 10_000 - 90 * 18 and len(r.log.of("TRADING_STOPPED")) == 1


# --- margin calls

FUT = dict(instruments={"X": Instrument("future", 1)})


def future(p, plan, **k):
    return simulate(p, Plan(plan), Config(capital=10_000, margin=Margin(future=0.2), future_costs=FREE["share_costs"], **k), **FUT)


def test_a_margin_call_closes_just_enough():
    p = bars(USUAL, USUAL, (100, 100, 90, 90), (90, 91, 89, 90), (90, 91, 89, 90))
    r = future(p, {0: [Want("X", 400)]})
    # 400 at 100 need 8,000. At 90 the loss of 4,000 leaves 6,000 against 7,200: Rs 1,200 short. Each unit closed frees 18: 67 units
    assert r.log.of("MARGIN_CALL")[0].data["short"] == pytest.approx(1200)
    assert what(r)[1:] == [(-67, 90, "09T09:15")] and r.orders[1].by == "risk" and r.curve["available"].iloc[-1] >= 0


def test_a_forced_sale_never_sells_more_than_is_left():
    p = bars(USUAL, USUAL, (100, 100, 90, 90), (90, 91, 89, 90), USUAL)
    r = future(p, {0: [Want("X", 400)], 2: [Want("X", -380)]})
    # The strategy sells 380 the same morning the call asks for 67, so only 20 are left to force
    assert [q for q, *_ in what(r)] == [400, -380, -20] and not r.account.positions


def test_a_recovery_before_the_open_settles_the_call():
    p = bars(USUAL, USUAL, (100, 100, 90, 90), (95, 101, 94, 100), USUAL)
    r = future(p, {0: [Want("X", 400)]})
    assert len(r.log.of("MARGIN_CALL")) == 1 and len(r.fills) == 1       # 6,000 and 2,000 gained cover 7,600


def test_the_largest_user_of_margin_is_closed_first():
    d = pd.bdate_range("2025-01-06", periods=4, name="date")
    a = bars(USUAL, USUAL, (100, 100, 90, 90), (90, 91, 89, 90))
    two = {f: pd.DataFrame({"A": getattr(a, f)["X"], "B": getattr(a, f)["X"]}) for f in ("open", "high", "low", "close", "volume", "turnover", "member")}
    p = type(a)(**two, sector=pd.Series("A", ["A", "B"]), index=a.index, cash=a.cash)
    r = simulate(p, Plan({0: [Want("A", 100), Want("B", 300)]}), Config(capital=10_000, margin=Margin(future=0.2), future_costs=FREE["share_costs"]),
                 instruments={s: Instrument("future", 50) for s in "AB"})
    assert [(f.symbol, f.qty) for f in r.fills[2:]] == [("B", -100)]          # two lots of 50, as one frees only 900


def test_a_cash_account_never_gets_a_call(panel):
    r = simulate(panel, Weights(SPECS["reversal"].fn(panel)), start=252, **realistic_steps(panel, Standard(), traded.plain(panel))[-1][1])
    assert not r.log.of("MARGIN_CALL")


# --- together

def test_limits_do_not_look_ahead(panel):
    w = SPECS["breakout"].fn(panel)
    def fills(p):
        rules = dict(limit_steps(realistic_steps(p, Standard(), traded.plain(p))[-1][1], False))["targets at 5 daily ranges"]
        r = simulate(p, Weights(w.iloc[:len(p.dates)]), start=252, **rules)
        return [(f.time, f.symbol, f.qty, f.price) for f in r.fills]
    short = fills(panel.until(500))
    assert len(short) > 50 and short == fills(panel)[:len(short)]

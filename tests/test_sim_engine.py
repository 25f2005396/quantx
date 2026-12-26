"""The simulation loop: order of events, no view of the future, and orders that end for a stated reason."""
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import quantx.sim
from quantx.costs import DELIVERY, FUTURES
from quantx.data import Panel
from quantx.sim.account import FUTURE, Account, Margin
from quantx.sim.engine import Config, Engine, Instrument, simulate
from quantx.sim.events import CLOSE, OPEN, Log, Queue, Stage, at
from quantx.sim.orders import Order, Want

FREE = dict(share_costs=DELIVERY.scaled(0), future_costs=FUTURES.scaled(0))
paisa = lambda x: pytest.approx(x, abs=0.005, rel=0)


def tiny(opens, closes, cash=0.0) -> Panel:
    """A few sessions from Monday 6 January 2025. opens and closes: symbol -> prices."""
    d = pd.bdate_range("2025-01-06", periods=len(next(iter(opens.values()))), name="date")
    o, c = pd.DataFrame(opens, d, dtype=float), pd.DataFrame(closes, d, dtype=float)
    v = pd.DataFrame(1e6, d, o.columns)
    return Panel(o, np.maximum(o, c), np.minimum(o, c), c, v, v * c, c.notna(), pd.Series("A", o.columns), pd.DataFrame({"^NSEI": 100.0}, d), cash=pd.Series(cash, d))


class Script:
    """Asks for fixed orders on fixed days, and remembers what it was shown."""
    def __init__(self, plan):
        self.plan, self.seen, self.day = plan, [], -1

    def on_close(self, view):
        self.day += 1
        self.seen.append(view)
        return [Want(*w) for w in self.plan.get(self.day, [])]


def test_a_week_worked_by_hand():
    p = tiny({"X": [100, 102, 105, 104, 110]}, {"X": [101, 104, 103, 108, 111]}, cash=0.0001)
    r = simulate(p, Script({0: [("X", 100, "enter")], 2: [("X", -100, "leave")]}), Config(capital=20_000))
    # Tuesday: interest 2.00. Buy 100 at 102 = 10,200; STT 10.20, stamp 1.53, exchange 0.3131, SEBI 0.0102, GST 0.0582 = 12.11
    # Wednesday: interest on 9,789.89 = 0.98. Thursday: interest 0.98, then sell at 104 = 10,400;
    # STT 10.40, exchange 0.3193, SEBI 0.0104, GST 0.0593, DP 15.34 = 26.13. Friday: interest on 20,165.72 = 2.02
    assert r.curve["equity"].tolist() == [paisa(x) for x in (20_000, 20_189.89, 20_090.87, 20_165.72, 20_167.73)]
    assert [(f.qty, f.price, f.time[:16]) for f in r.fills] == [(100, 102, "2025-01-07T09:15"), (-100, 104, "2025-01-09T09:15")]
    assert r.account.realised == paisa(200) and r.account.fees == paisa(38.24) and r.account.interest == paisa(5.97)
    assert r.simulated and r.log.events[0].data["simulated"]


def test_events_follow_the_life_of_an_order():
    p = tiny({"X": [100] * 3}, {"X": [100] * 3})
    r = simulate(p, Script({0: [("X", 10)]}), Config(capital=2000, **FREE))
    assert [(e.kind, f"{e.time:%d %H:%M}") for e in r.log.events][:16] == [
        ("RUN_STARTED", "06 09:00"), ("MARKET_DATA", "06 09:15"), ("MARKET_DATA", "06 15:30"), ("MARKED", "06 15:30"), ("INDICATORS", "06 15:30"), ("SIGNAL", "06 15:30"),
        ("RISK_CHECK", "06 15:30"), ("ORDER_CREATED", "06 15:30"), ("ORDER_SUBMITTED", "06 15:30"), ("ORDER_ACCEPTED", "07 09:00"), ("MARKET_DATA", "07 09:15"),
        ("FILL", "07 09:15"), ("ACCOUNT_UPDATED", "07 09:15"), ("MARKET_DATA", "07 15:30"), ("MARKED", "07 15:30"), ("INDICATORS", "07 15:30")]
    assert [e.seq for e in r.log.events] == list(range(len(r.log.events)))


def test_time_cannot_run_backwards():
    q, mon, tue = Queue(), pd.Timestamp("2025-01-06"), pd.Timestamp("2025-01-07")
    q.push(at(tue, OPEN), Stage.EXECUTE, "second")
    q.push(at(tue, OPEN), Stage.PRICES, "first")
    q.push(at(mon, CLOSE), Stage.DECIDE, "zeroth")
    assert [q.pop()[1] for _ in range(3)] == ["zeroth", "first", "second"]
    for when, stage in ((at(mon, CLOSE), Stage.ORDER), (at(tue, OPEN), Stage.PRICES)):
        with pytest.raises(ValueError):
            q.push(when, stage, "late")
    log = Log()
    log.add(at(tue, OPEN), "FILL")
    with pytest.raises(ValueError):
        log.add(at(mon, CLOSE), "FILL")


def test_a_strategy_sees_nothing_after_the_present(panel):
    s = Script({})
    simulate(panel, s, start=300, end=310)
    for i, v in enumerate(s.seen):
        assert v.date == panel.dates[300 + i]
        for name in ("open", "close", "member"):
            assert v.history(name).index[-1] == v.date and len(v.history(name)) == 301 + i
        assert len(v.history("close", 20)) == 20 and v.index().index[-1] == v.date
    v, before = s.seen[0], panel.close.iloc[300, 0]
    copy = v.history("close")
    copy.iloc[-1, 0] = 0          # writing on the copy changes nothing
    assert panel.close.iloc[300, 0] == before
    for n in (0, -1):
        with pytest.raises(ValueError):
            v.history("close", n)


class Chaser:
    """Trades on what it sees, so any leak of the future changes its orders."""
    def on_close(self, view):
        c = view.history("close", 6)
        up = (c.iloc[-1] / c.iloc[0]).dropna().sort_values()
        best, worst = up.index[-1], up.index[0]
        out = [Want(best, 50)] if best not in view.held else []
        return out + ([Want(worst, -view.held[worst])] if worst in view.held else [])


def test_changing_the_future_changes_no_past_event(panel):
    full = simulate(panel, Chaser(), end=600)
    cut = 450
    torn = Panel(**{k: getattr(panel, k).copy() for k in ("open", "high", "low", "close", "volume", "turnover", "member", "index", "sector", "cash")})
    for f in ("open", "high", "low", "close", "volume", "turnover"):
        getattr(torn, f).iloc[cut:] *= np.random.default_rng(1).uniform(0.5, 2, getattr(torn, f).iloc[cut:].shape)
    other = simulate(torn, Chaser(), end=600)
    past = lambda r: [e for e in r.log.events if e.time < at(panel.dates[cut], OPEN)]
    assert past(full) == past(other) and len(full.fills) > 50
    assert full.log.digest() != other.log.digest()


def test_the_same_run_twice_is_identical(panel):
    a, b = (simulate(panel, Chaser(), end=500) for _ in range(2))
    assert a.log.digest() == b.log.digest()
    assert a.log.digest() != simulate(panel, Chaser(), Config(slippage=0.001), end=500).log.digest()


@pytest.mark.parametrize("want, cfg, why", [
    (("X", -10), {}, "cannot be held short"),
    (("X", -10), {"borrow_rate": 0.05}, "no margin rate is set for borrowed"),
    (("F", 50), {}, "no margin rate is set for futures"),
    (("F", 30), {"margin": Margin(future=0.2)}, "lot size, 50"),
    (("X", 0), {}, "whole number"), (("X", 1.5), {}, "whole number"), (("NOPE", 1), {}, "no prices")])
def test_requests_that_cannot_be_sent_are_rejected_with_a_reason(want, cfg, why):
    p = tiny({"X": [100] * 3, "F": [100] * 3}, {"X": [100] * 3, "F": [100] * 3})
    r = simulate(p, Script({0: [want]}), Config(capital=10_000, **cfg), instruments={"F": Instrument(FUTURE, 50)})
    assert r.orders[0].status == "rejected" and why in r.orders[0].note and not r.fills
    assert not r.log.of("RISK_CHECK")[0].data["passed"] and (r.curve["equity"] == 10_000).all()


def test_a_buy_is_cut_to_the_cash_there_is():
    p = tiny({"X": [100, 130, 130]}, {"X": [100, 130, 130]})
    r = simulate(p, Script({0: [("X", 100)]}), Config(capital=10_000))
    # The price jumped to 130. 76 shares cost 9,880 and fees 11.73; a 77th would need 10,021.88 in all
    o = r.orders[0]
    assert (o.filled, o.left, o.status) == (76, 24, "cancelled") and "not enough free cash" in o.note
    assert 0 <= r.account.cash < 130


def test_sales_go_first_and_pay_for_purchases():
    p = tiny({"X": [100] * 4, "Y": [100] * 4}, {"X": [100] * 4, "Y": [100] * 4})
    r = simulate(p, Script({0: [("X", 100)], 1: [("Y", 100), ("X", -100)]}), Config(capital=10_000, **FREE))
    assert [(f.symbol, f.qty) for f in r.fills] == [("X", 100), ("X", -100), ("Y", 100)]


def test_two_sales_of_one_holding_cannot_make_a_short():
    p = tiny({"X": [100] * 4}, {"X": [100] * 4})
    r = simulate(p, Script({0: [("X", 10)], 1: [("X", -10), ("X", -10)]}), Config(capital=10_000, **FREE))
    assert [o.status for o in r.orders] == ["filled", "filled", "cancelled"] and not r.account.positions


def test_an_order_waits_for_a_price_then_expires():
    n = float("nan")
    p = tiny({"X": [100, n, 103, 100]}, {"X": [100, n, 103, 100]})
    r = simulate(p, Script({0: [("X", 1)]}), Config(capital=1000, **FREE))
    assert r.fills[0].time.startswith("2025-01-08") and r.fills[0].price == 103
    gone = tiny({"X": [100, n, n, n]}, {"X": [100, n, n, n]})
    r = simulate(gone, Script({0: [("X", 1)]}), Config(capital=1000, keep=2, **FREE))
    assert r.orders[0].status == "expired" and "no price" in r.orders[0].note


def test_a_holding_without_a_price_keeps_its_value_and_says_so():
    n = float("nan")
    p = tiny({"X": [100, 100, n]}, {"X": [100, 120, n]})
    r = simulate(p, Script({0: [("X", 10)]}), Config(capital=1000, **FREE))
    assert r.curve["equity"].iloc[-1] == 1200 and r.log.of("MARKED")[-1].data["without_price"] == ["X"]


def test_delay_and_slippage():
    p = tiny({"X": [100, 101, 102, 103]}, {"X": [100] * 4})
    r = simulate(p, Script({0: [("X", 10)]}), Config(capital=2000, delay=2, slippage=0.01, **FREE))
    assert r.fills[0].reference == 102 and r.fills[0].price == pytest.approx(103.02)
    with pytest.raises(ValueError):
        Config(delay=0)


class HalfADay:
    def offer(self, order, price, i, used):
        return min(order.left, 4), price


def test_an_order_can_fill_over_several_sessions():
    p = tiny({"X": [100, 100, 110, 120, 130]}, {"X": [100] * 5})
    r = simulate(p, Script({0: [("X", 10)]}), Config(capital=5000, **FREE), fills=HalfADay())
    o = r.orders[0]
    assert [f.qty for f in o.fills] == [4, 4, 2] and o.status == "filled" and o.price == pytest.approx(108)   # (400 + 440 + 240) / 10


def test_an_unfinished_order_expires_on_time():
    p = tiny({"X": [100] * 6}, {"X": [100] * 6})
    r = simulate(p, Script({0: [("X", 20)]}), Config(capital=5000, keep=2, **FREE), fills=HalfADay())
    assert (r.orders[0].filled, r.orders[0].status) == (8, "expired") and r.log.of("ORDER_EXPIRED")[0].time.day == 8


def test_the_strategy_knows_what_is_still_waiting():
    p, s = tiny({"X": [100] * 5}, {"X": [100] * 5}), Script({0: [("X", 10)]})
    simulate(p, s, Config(capital=5000, **FREE), fills=HalfADay())
    assert [v.waiting for v in s.seen] == [{}, {"X": 6}, {"X": 2}, {}, {}] and [v.held.get("X", 0) for v in s.seen] == [0, 4, 8, 10, 10]


@pytest.mark.parametrize("bad", [(11, 100.0), (-1, 100.0), (5, 0.0), (5, float("nan"))])
def test_a_faulty_fill_rule_never_reaches_the_account(bad):
    class Faulty:
        def offer(self, order, price, i, used):
            return bad
    e = Engine(tiny({"X": [100] * 3}, {"X": [100] * 3}), Script({0: [("X", 10)]}), Config(capital=5000), fills=Faulty())
    with pytest.raises(ValueError):
        e.run()
    assert e.acc.cash == 5000 and not e.acc.positions


def test_futures_in_the_loop():
    p = tiny({"F": [1000, 1000, 990, 1010]}, {"F": [1000, 980, 1005, 1010]})
    c = Config(capital=100_000, margin=Margin(future=0.2), **FREE)
    r = simulate(p, Script({0: [("F", -200)], 2: [("F", 200)]}), c, instruments={"F": Instrument(FUTURE, 50)})
    # Short 200 at 1,000: +4,000 at 980, back to -1,000 at 1,005, closed at 1,010 for -2,000
    assert r.curve["equity"].tolist() == [paisa(x) for x in (100_000, 104_000, 99_000, 98_000)]
    assert [e.data["amount"] for e in r.log.of("FUTURES_SETTLED")] == [paisa(4_000), paisa(-5_000)]
    # Margin of 200 a unit allows 500 units, or 10 lots, on 1,00,000
    big = simulate(p, Script({0: [("F", 700)]}), c, instruments={"F": Instrument(FUTURE, 50)})
    assert big.orders[0].filled == 500 and big.orders[0].status == "cancelled"


def test_borrowed_shares_are_charged_by_the_calendar_day():
    p = tiny({"X": [100] * 6}, {"X": [100] * 6})
    r = simulate(p, Script({3: [("X", -365)]}), Config(capital=100_000, borrow_rate=0.10, margin=Margin(short=0.3), **FREE))
    # Sold on Friday; 36,500 owed at 10% a year is 10 a day, so 30 is charged on Monday
    assert [(e.data["days"], e.data["amount"]) for e in r.log.of("BORROWING")] == [(3, paisa(30))]


def test_a_ruined_account_stops_the_run():
    p = tiny({"F": [100, 100, 100, 100]}, {"F": [100, 100, 300, 300]})
    r = simulate(p, Script({0: [("F", -800)]}), Config(capital=100_000, margin=Margin(future=1.0), **FREE), instruments={"F": Instrument(FUTURE)})
    assert r.stopped and len(r.curve) == 3 and r.curve["equity"].iloc[-1] == paisa(-60_000)


def test_an_order_cannot_skip_a_step():
    o = Order(0, "X", 5, "", "")
    for bad in ("filled", "accepted", "expired"):
        with pytest.raises(ValueError):
            o.move(bad)
    o.move("submitted")
    o.move("rejected", "no")
    with pytest.raises(ValueError):
        o.move("accepted")


def test_no_broker_can_be_reached_from_here():
    for f in Path(quantx.sim.__file__).parent.glob("*.py"):
        assert not re.search(r"import.*\b(broker|providers|httpx|requests|socket|urllib)\b", f.read_text(encoding="utf-8")), f.name

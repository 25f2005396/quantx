"""Accounting worked out by hand. Every expected figure is written out; none comes from the code under test."""
from fractions import Fraction as F

import numpy as np
import pytest

from quantx.costs import DELIVERY, FUTURES
from quantx.sim.account import FUTURE, SHARE, Account, Margin, Unbalanced

paisa = lambda x: pytest.approx(x, abs=0.005, rel=0)


def test_a_long_position_from_first_buy_to_part_sale():
    a = Account(100_000)
    # Buy 100 at 500 = 50,000. STT 50 + stamp 7.50 + exchange 1.535 + SEBI 0.05 + GST 18% of 1.585 = 59.3703
    fee = float(DELIVERY.fees(50_000, True))
    assert fee == paisa(59.37)
    a.trade("d1", "X", SHARE, 100, 500, fee)
    assert a.cash == paisa(49_940.63) and a.equity == paisa(99_940.63)
    # Buy 50 more at 530 = 26,500; fees 31.47. Average entry (50,000 + 26,500) / 150 = 510
    a.trade("d2", "X", SHARE, 50, 530, float(DELIVERY.fees(26_500, True)))
    assert a.positions["X"].entry == pytest.approx(510) and a.cash == paisa(23_409.16) and a.invested == paisa(76_500)
    # Sell 60 at 550 = 33,000; fees 33 + 1.0131 + 0.033 + 0.1883 + DP 15.34 = 49.57. Profit 60 x (550 - 510) = 2,400
    assert a.trade("d3", "X", SHARE, -60, 550, float(DELIVERY.fees(33_000, False))) == paisa(2_400)
    assert a.cash == paisa(56_359.59) and a.positions["X"].entry == pytest.approx(510)
    # 90 left, worth 540 each: 48,600, of which 90 x 30 = 2,700 is unrealised
    a.mark({"X": 540})
    assert a.unrealised == paisa(2_700) and a.fees == paisa(140.41)
    assert a.equity == paisa(104_959.59)      # 100,000 + 2,400 + 2,700 - 140.41
    a.check()


def test_a_borrowed_short_cannot_spend_its_proceeds():
    a = Account(100_000, Margin(short=0.25))
    a.trade("d1", "X", SHARE, -200, 250, 100)
    # Cash holds the 50,000 proceeds, but buying back costs 50,000 and margin is 12,500: 149,900 - 50,000 - 12,500
    assert a.cash == paisa(149_900) and a.equity == paisa(99_900)
    assert a.owed == paisa(50_000) and a.collateral == paisa(12_500) and a.available == paisa(87_400)
    # The price rises to 270: owed 54,000, loss 4,000, margin 13,500
    a.mark({"X": 270})
    assert a.unrealised == paisa(-4_000) and a.equity == paisa(95_900) and a.available == paisa(82_400)
    assert a.borrow("d2", 0.001) == paisa(54)
    # Buy back 150 at 240: profit 150 x 10 = 1,500, and 50 stay short
    assert a.trade("d3", "X", SHARE, 150, 240, 80) == paisa(1_500)
    a.mark({"X": 240})
    assert a.cash == paisa(113_766)           # 149,900 - 54 - 36,000 - 80
    assert a.equity == paisa(101_766)         # 100,000 + 1,500 + 500 - 180 - 54
    a.check()


def test_a_short_future_is_paid_daily():
    a = Account(500_000, Margin(future=0.2))
    # Sell 2 lots of 500 at 1,000 = 10,00,000. Brokerage 20 (capped), STT 500, exchange 18.30, SEBI 1, GST 18% of 39.30
    fee = float(FUTURES.fees(1_000_000, False))
    assert fee == paisa(546.37)
    a.trade("d1", "F", FUTURE, -1000, 1000, fee)
    assert a.cash == paisa(499_453.63) and a.collateral == paisa(200_000) and a.available == paisa(299_453.63)
    # Closes at 985: 15,000 is paid in. The next day at 1,010: 25,000 is paid out
    a.mark({"F": 985})
    assert a.equity == paisa(514_453.63) and a.settle("d1") == paisa(15_000) and a.equity == paisa(514_453.63)
    a.mark({"F": 1010})
    assert a.available == paisa(514_453.63 - 202_000 - 25_000)       # the loss counts before it is paid
    assert a.settle("d2") == paisa(-25_000) and a.unrealised == paisa(-10_000)
    # Buy back 1 lot at 1,020: that lot lost 500 x 20 = 10,000 since entry, of which 5,000 is still to be paid
    assert a.trade("d3", "F", FUTURE, 500, 1020, 0) == paisa(-10_000)
    assert a.cash == paisa(484_453.63)        # 514,453.63 - 25,000 - 5,000
    a.mark({"F": 1020})
    assert a.equity == paisa(479_453.63)      # 500,000 - 546.37 - 1,000 x 20
    a.check()


def test_adding_to_a_future_averages_the_entry_but_pays_each_gain_once():
    a = Account(500_000, Margin(future=0.2))
    a.trade("d1", "F", FUTURE, 100, 1000, 0)
    a.mark({"F": 1100})
    a.settle("d1")
    a.trade("d2", "F", FUTURE, 100, 1200, 0)
    a.mark({"F": 1150})
    # First 100: +50 since the last payment. Second 100: -50. Nothing is due, and 100 x 150 - 100 x 50 = 10,000 was made
    assert a.settle("d2") == paisa(0) and a.cash == paisa(510_000)
    assert a.positions["F"].entry == pytest.approx(1100) and a.unrealised == paisa(10_000)
    a.check()


def test_selling_more_than_is_held_closes_then_opens():
    a = Account(100_000, Margin(short=0.5))
    a.trade("d1", "X", SHARE, 100, 100, 0)
    assert a.trade("d2", "X", SHARE, -150, 110, 0) == paisa(1_000)       # only the 100 held can make a profit
    x = a.positions["X"]
    assert (x.qty, x.entry, x.opened) == (-50, 110, "d2") and a.equity == paisa(101_000)
    a.trade("d3", "X", SHARE, 50, 120, 0)
    assert not a.positions and a.equity == a.cash == paisa(100_500)
    a.check()


def test_interest_is_not_earned_on_short_sale_proceeds():
    a = Account(100_000, Margin(short=0.25))
    a.trade("d1", "X", SHARE, -200, 250, 0)
    assert a.cash == paisa(150_000) and a.earn("d2", 0.001) == paisa(100)


def test_a_mistake_in_the_books_is_caught():
    a = Account(1000)
    a.cash += 1
    with pytest.raises(Unbalanced):
        a.check()
    c = Account(1000)
    c.earn("d1", 0.01)
    c.check()
    c.entries[0] = ("start", "capital", 999.0)       # an old entry altered after it was added up
    with pytest.raises(Unbalanced):
        c.check(everything=True)
    b = Account(1000)
    b.fees += 0.02
    with pytest.raises(Unbalanced):
        b.check()


@pytest.mark.parametrize("bad", [(0, 10, 0), (1.5, 10, 0), (1, 0, 0), (1, float("nan"), 0), (1, 10, -1), (1, 10, float("nan"))])
def test_impossible_fills_are_refused(bad):
    a = Account(1000)
    with pytest.raises(ValueError):
        a.trade("d", "X", SHARE, *bad)
    assert a.cash == 1000 and not a.positions


@pytest.mark.parametrize("seed", range(8))
def test_random_trading_matches_exact_arithmetic(seed):
    """400 random steps against a separate ledger in exact fractions that knows only quantities, prices and payments:
    the worth of every trade is what was received less what was paid, plus what is still held."""
    g = np.random.default_rng(seed)
    a = Account(1_000_000, Margin(future=0.2, short=0.3))
    kinds = {"A": SHARE, "B": SHARE, "F": FUTURE, "G": FUTURE}
    qty, price, flow = dict.fromkeys(kinds, 0), dict.fromkeys(kinds, F(100)), F(1_000_000)
    for n in range(400):
        s = str(g.choice(list(kinds)))
        price[s] = F(int(g.integers(5_000, 20_000)), 100)
        if g.random() < 0.6:
            q, fee = int(g.integers(1, 200)) * (1 if g.random() < 0.5 else -1), F(int(g.integers(0, 5000)), 100)
            a.trade(str(n), s, kinds[s], q, float(price[s]), float(fee))
            qty[s] += q
            flow -= q * price[s] + fee
        a.mark({s: float(price[s])})
        if g.random() < 0.3:
            a.settle(str(n))
        a.check()
        assert a.equity == paisa(float(flow + sum(qty[k] * price[k] for k in kinds)))
        assert {k: x.qty for k, x in a.positions.items()} == {k: v for k, v in qty.items() if v}

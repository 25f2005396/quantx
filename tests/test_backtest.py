import numpy as np
import pandas as pd
import pytest

from quantx import data
from quantx.backtest import Config, simulate
from quantx.costs import DELIVERY, FUTURES
from quantx.strategies import SPECS, equal_weight

FREE = DELIVERY.scaled(0)


def hold(p, day, w):
    t = pd.DataFrame(np.nan, p.dates, p.symbols)
    t.iloc[day] = 0.0
    for k, x in w.items():
        t.iloc[day, p.symbols.index(k)] = x
    return t


def test_executes_at_next_open(panel):
    r = simulate(panel, hold(panel, 100, {"S00": 1.0}), Config(costs=FREE, participation=1))
    assert r.weights.iloc[100].sum() == 0 and r.weights["S00"].iloc[101] > 0.99
    c, o = panel.close["S00"], panel.open["S00"]
    assert r.returns.iloc[100] == pytest.approx(c.iloc[101] / o.iloc[101] - 1, abs=1e-3)
    assert r.returns.iloc[101] == pytest.approx(c.iloc[102] / c.iloc[101] - 1, abs=1e-3)


def test_idle_cash_earns_the_cash_rate(panel):
    r = simulate(panel, hold(panel, 0, {}))
    # Rows are business days: one calendar day of interest overnight, three over a weekend.
    assert r.returns.to_numpy() == pytest.approx(panel.cash.iloc[1:].to_numpy())
    assert set((panel.cash.iloc[1:] / (0.06 / 365)).round(6)) == {1.0, 3.0}


def test_cash_uses_only_a_rate_already_published(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "DATA", tmp_path)
    data.save_rates(b"TIME_PERIOD,OBS_VALUE\n2021-02,9\n2021-01,3.65\n")
    c = data.cash_returns(pd.DatetimeIndex(["2021-02-26", "2021-03-01", "2021-03-02", "2021-05-03"]))
    assert c.tolist() == pytest.approx([0, 3 * 0.09 / 365, 0.09 / 365, 62 * 0.09 / 365])
    assert data.cash_returns(pd.DatetimeIndex(["2021-02-01", "2021-02-03"])).iloc[1] == pytest.approx(2 * 0.0365 / 365)
    with pytest.raises(RuntimeError):
        data.save_rates(b"TIME_PERIOD,OBS_VALUE\n2021-01,3\n2021-03,3\n")


def test_costs_reduce_returns_and_are_accounted(panel):
    w = SPECS["reversal"].fn(panel)
    free, paid = simulate(panel, w, Config(costs=FREE)), simulate(panel, w)
    assert free.fees == free.slippage == 0 and paid.fees > 0 and paid.slippage > 0
    assert paid.equity.iloc[-1] < free.equity.iloc[-1]


def test_delivery_fees_by_hand():
    # Rs 1,00,000 buy: STT 100 + stamp 15 + exchange 3.07 + SEBI 0.10 + 18% GST on the last two
    assert float(DELIVERY.fees(1e5, True)) == pytest.approx(100 + 15 + (3.07 + 0.1) * 1.18)
    assert float(DELIVERY.fees(1e5, False)) == pytest.approx(100 + (3.07 + 0.1) * 1.18 + 15.34)
    assert float(FUTURES.fees(1e7, False)) == pytest.approx(5000 + (20 + 183 + 10) * 1.18)


def test_large_orders_fill_partially(panel):
    r = simulate(panel, hold(panel, 100, {"S00": 1.0}), Config(capital=1e9))
    w = r.weights["S00"]
    assert r.partial > 0 and 0 < w.iloc[101] < w.iloc[103]


def test_long_only_never_borrows(panel):
    r = simulate(panel, equal_weight(panel))
    assert (r.weights.sum(axis=1) <= 1 + 1e-9).all()
    with pytest.raises(ValueError):
        simulate(panel, hold(panel, 1, {"S00": -0.5}))


def test_delisted_holding_is_settled_at_its_last_price(panel):
    r = simulate(panel, hold(panel, 610, {"S09": 0.5}), Config(costs=FREE, participation=1))
    assert r.weights["S09"].iloc[623] > 0.4 and (r.weights["S09"].iloc[624:] == 0).all()
    assert r.returns.iloc[623] == pytest.approx(0, abs=1e-3)  # cash replaces stock; no jump in value
    paid = simulate(panel, hold(panel, 610, {"S09": 0.5}), Config(participation=1))
    assert paid.equity.iloc[-1] < r.equity.iloc[-1]


@pytest.mark.parametrize("name", SPECS)
def test_only_index_members_are_bought(panel, name):
    w = SPECS[name].fn(panel).dropna(how="all")
    opened = (w != 0) & (w.shift(fill_value=0) == 0)
    assert opened.to_numpy().sum() > 5 and not (opened & ~panel.member.loc[w.index]).to_numpy().any()


@pytest.mark.parametrize("name", SPECS)
def test_strategy_has_no_lookahead(panel, name):
    """Deleting the future must not change any past decision."""
    spec = SPECS[name]
    full = spec.fn(panel, **spec.configs()[0])
    assert (full.abs().sum(axis=1) > 0).sum() > 5, "strategy never traded; the test would be vacuous"
    for n in (420, 555, 731):
        pd.testing.assert_frame_equal(spec.fn(panel.until(n), **spec.configs()[0]), full.iloc[:n])


def test_spread_widens_for_thinly_traded_stocks():
    quiet = [float(DELIVERY.slippage(0, adv, 0.02)) for adv in (5e9, 1e9, 1e8, 1e4)]
    assert quiet == pytest.approx([0.0002, 0.0002, 0.0002 * 10 ** 0.5, 0.002])


def test_wider_universe_scales_position_counts_only():
    a, b = SPECS["momentum"].configs(1), SPECS["momentum"].configs(2)
    assert [2 * c["n"] for c in a] == [c["n"] for c in b] and [c["lookback"] for c in a] == [c["lookback"] for c in b]
    assert [c["max_pairs"] for c in SPECS["pairs"].configs(2)[:2]] == [10, 20]

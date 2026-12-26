"""Vendor bars are corrected only where NSE's official closes contradict them."""
import numpy as np
import pandas as pd
import pytest

from quantx.nse_archive import reconcile


@pytest.fixture
def bars():
    d = pd.bdate_range("2024-01-01", periods=120)
    c = pd.Series(100 * np.exp(np.cumsum(np.random.default_rng(5).normal(0, 0.015, 120))), d)
    df = pd.DataFrame({"open": c * 1.001, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1e6}, d)
    return df.assign(adj=c * np.linspace(0.97, 1, 120))   # dividends


def test_clean_data_is_untouched(bars):
    out, log = reconcile(bars, bars)
    assert not log
    pd.testing.assert_frame_equal(out, bars)


def test_split_adjusted_history_is_not_an_error(bars):
    """NSE prints unadjusted prices, so before a 1:5 split they are five times the vendor's."""
    official = bars.copy()
    official.iloc[:60, :4] *= 5
    assert not reconcile(bars, official)[1]


def test_stale_bar_is_replaced(bars):
    bad = bars.copy()
    bad.iloc[50, :4] = bars["close"].iloc[49]
    bad.iloc[50, 5] = bars["adj"].iloc[49]
    truth = abs(bars["close"].iloc[50] / bars["close"].iloc[49] - 1)
    assert truth > 0.01, "the fixture must move that day"
    out, log = reconcile(bad, bars)
    assert [x["date"] for x in log] == [str(bars.index[50].date())]
    assert out["close"].iloc[50] == pytest.approx(bars["close"].iloc[50])
    assert out.drop(bars.index[50]).equals(bars.drop(bars.index[50]))


def test_partial_bonus_adjustment_is_extended(bars):
    """The vendor halves prices from row 40 on for a bonus on row 80, and forgets the rows before."""
    official = bars.copy()
    official.iloc[:80, :4] *= 2
    vendor = bars.copy()
    vendor.iloc[:40, [0, 1, 2, 3, 5]] *= 2
    vendor.iloc[:40, 4] /= 2
    out, log = reconcile(vendor, official)
    assert len(log) == 1 and log[0]["factor"] == pytest.approx(0.5)
    pd.testing.assert_frame_equal(out, bars)


def test_a_real_crash_is_kept(bars):
    crash = bars.copy()
    crash.iloc[70:, [0, 1, 2, 3, 5]] *= 0.6
    out, log = reconcile(crash, crash)
    assert not log and out.equals(crash)


def test_missing_session_is_filled(bars):
    out, log = reconcile(bars.drop(bars.index[30]), bars)
    assert [x["fix"] for x in log] == ["bar added"] and out.index.equals(bars.index)
    assert out["close"].iloc[30] == pytest.approx(bars["close"].iloc[30])
    assert out["adj"].iloc[30] == pytest.approx(bars["adj"].iloc[30], rel=1e-3)


def test_missing_latest_session_is_filled(bars):
    out, log = reconcile(bars.iloc[:-2], bars)
    assert [x["fix"] for x in log] == ["bar added"] * 2 and out.index.equals(bars.index)
    assert out["close"].iloc[-1] == pytest.approx(bars["close"].iloc[-1])


def test_a_possible_bonus_on_the_latest_session_is_not_filled(bars):
    """NSE's price falls 9% for a 1:10 bonus. Filled in as it stands, it would look like a loss."""
    official = bars.copy()
    official.iloc[-2:, :4] /= 1.1
    out, log = reconcile(bars.iloc[:-2], official)
    assert out.equals(bars.iloc[:-2]) and [x["fix"][:15] for x in log] == ["latest bar left"]


def test_a_delisted_share_gets_no_new_bars(bars):
    assert not reconcile(bars.iloc[:60], bars.iloc[:60])[1]

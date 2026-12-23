import numpy as np
import pandas as pd
import pytest

from quantx import risk
from quantx.strategies import engle_granger
from quantx.validation import block_score, bootstrap_sharpe, deflated_sharpe, market_adjusted, mean_interval, nw_tstat, pbo, walk_forward

G = np.random.default_rng(11)


def test_nw_tstat():
    x = G.normal(0.1, 1, 2000)
    assert nw_tstat(x, 0) == pytest.approx(x.mean() / x.std() * np.sqrt(2000))
    overlap = np.convolve(G.normal(0, 1, 3000), np.ones(20) / 20, "valid") + 0.02
    assert abs(nw_tstat(overlap, 20)) < abs(nw_tstat(overlap, 0)) / 2  # overlap must not look like evidence


def test_block_score_passes_noise_at_its_stated_rate():
    """Overlapping 21-session outcomes with no edge: the test the paper desk relies on."""
    g, H, n = np.random.default_rng(4), 21, 2400
    c = np.cumsum(g.normal(size=(3000, n + H)), 1)
    y = c[:, H:] - c[:, :-H]
    s = np.array([block_score(x, 63) for x in y])
    assert 0.015 < (s >= 2).mean() < 0.037   # nominal 2.3%
    assert (s >= 3.2).mean() < 0.003         # nominal 0.07%
    old = np.mean([nw_tstat(x, 20) >= 2 for x in y[:1000]])
    assert old > 0.045                       # what this replaced
    assert np.mean([block_score(x + 2.5, 63) >= 3.2 for x in y[:300]]) > 0.9   # an edge of 5.8 standard errors is found


def test_block_score_needs_enough_blocks():
    assert np.isnan(block_score(np.r_[G.normal(size=63 * 11), np.full(630, np.nan)], 63))
    assert np.isnan(block_score(np.ones(63 * 20), 63)) and block_score(-G.normal(1, 1, 63 * 40), 63) < -5


def test_market_adjustment_recovers_beta_and_alpha():
    m = G.normal(0.0005, 0.01, 4000)
    f = market_adjusted(0.0004 + 1.3 * m + G.normal(0, 0.002, 4000), m)
    assert f["beta"] == pytest.approx(1.3, abs=0.02) and f["alpha"] == pytest.approx(0.0004 * risk.ANN, abs=0.02) and f["alpha_t"] > 5
    lo, hi = mean_interval(m)
    assert lo < 0.0005 * risk.ANN < hi and (lo + hi) / 2 == pytest.approx(m.mean() * risk.ANN)


def test_growth_is_measured_over_real_years():
    d = pd.bdate_range("2020-01-01", periods=247 * 3)
    r = pd.Series(1.1 ** (1 / 247) - 1, d)
    assert risk.stats(r)["cagr"] == pytest.approx(0.10)
    cash = pd.Series(G.normal(0.0002, 1e-5, len(d)), d)
    assert risk.sharpe(cash + 0.0, cash) == 0 and risk.sharpe(cash + G.normal(0.001, 0.01, len(d)), cash) > 0


def test_pbo_separates_noise_from_skill():
    noise = np.mean([pbo(G.normal(0, 0.01, (1200, 20))) for _ in range(8)])
    assert 0.3 < noise < 0.7
    skill = G.normal(0, 0.01, (1200, 20))
    skill[:, 3] += 0.0025
    assert pbo(skill) < 0.02


def test_deflated_sharpe_penalises_search():
    trials = G.normal(0, 0.03, 200)
    r = G.normal(0.0008, 0.01, 1500)
    few, many = deflated_sharpe(r, trials[:5]), deflated_sharpe(r, trials)
    assert many["luck_threshold_annual"] > few["luck_threshold_annual"]
    best_of_noise = max((G.normal(0, 0.01, 1000) for _ in range(200)), key=lambda x: x.mean() / x.std())
    assert deflated_sharpe(best_of_noise, G.normal(0, 1 / np.sqrt(1000), 200))["dsr"] < 0.95


def test_bootstrap_covers_truth():
    lo, hi = bootstrap_sharpe(G.normal(0.0006, 0.01, 2500))
    assert lo < 0.0006 / 0.01 * np.sqrt(risk.ANN) < hi


def test_walk_forward_only_uses_the_past():
    a = pd.DataFrame(G.normal(0, 0.01, (1000, 4)))
    folds = walk_forward(a, 0, 500, 100)
    b = a.copy()
    b.iloc[600:] = 9.0 * G.normal(size=(400, 4))
    assert folds[:2] == walk_forward(b, 0, 500, 100)[:2] and folds[0][0] == 500


def test_engle_granger():
    x = np.cumsum(G.normal(0, 0.01, 252)) + 5
    e = np.zeros(252)
    for i in range(1, 252):
        e[i] = 0.8 * e[i - 1] + G.normal(0, 0.005)
    p, a, b, sd, hl = engle_granger(1 + 0.8 * x + e, x)
    assert p < 0.05 and b == pytest.approx(0.8, abs=0.15) and 1.5 < hl < 10
    false = np.mean([engle_granger(np.cumsum(G.normal(size=252)), np.cumsum(G.normal(size=252)))[0] < 0.05 for _ in range(400)])
    assert false < 0.10  # close to its nominal 5% size


def test_var_and_kupiec():
    r = pd.Series(G.normal(0, 0.01, 5000))
    v = risk.var_es(r)
    assert v["hist_var"] == pytest.approx(0.01645, rel=0.06) and v["hist_es"] > v["hist_var"]
    assert v["cornish_fisher_var"] == pytest.approx(v["normal_var"], rel=0.05)
    assert risk.kupiec(r)["p_value"] > 0.01
    assert risk.kupiec(pd.Series(r.to_numpy() * np.linspace(1, 6, 5000)))["breaches"] > 250


def test_allocation():
    A = G.normal(size=(300, 6)) * [1, 1, 2, 2, 3, 3]
    cov = risk.shrunk_cov(pd.DataFrame(A))
    w = risk.allocate(cov, "erc", 1.0)
    assert w.sum() == pytest.approx(1) and np.allclose(risk.risk_contributions(w, cov), 1 / 6, atol=0.01)
    mv = risk.allocate(cov, "minvar", 0.3)
    assert mv.max() <= 0.3 + 1e-9 and mv @ cov @ mv <= w @ cov @ w * 1.05


def test_max_drawdown_counts_the_first_day():
    assert risk.stats(pd.Series([-0.1, 0.02, 0.01]))["max_drawdown"] == pytest.approx(-0.1)


def test_max_correlation_matches_pandas():
    x = pd.DataFrame(G.normal(0, 0.02, (120, 6)))
    x[1] = 0.7 * x[0] + 0.3 * x[1]
    x.iloc[:50, 1] = x.iloc[90:95, 0] = x.iloc[:, 5] = np.nan
    want = x[[1, 2, 3, 4, 5]].corrwith(x[0]).max()
    assert risk.max_correlation(x[[1, 2, 3, 4, 5]].to_numpy(), x[0].to_numpy()) == pytest.approx(want, rel=1e-9)

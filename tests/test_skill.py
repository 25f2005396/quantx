"""The forecast tests, on data where the right answer is known."""
import numpy as np
import pandas as pd
import pytest

from quantx import evidence as E
from quantx.costs import FUTURES
from quantx.intel import forecast as F, skill as S
from tests.test_predict import index_inputs, panel


def inputs(seed=1, n=1500):
    o, c, v, u = index_inputs(seed, n)
    return o, c, F.index_features(c, v, u), v, u


def planted(X, ret, strength, name="5-day return"):
    z = (X[name] - X[name].mean()) / X[name].std()
    return ret * np.sqrt(1 - strength ** 2) + strength * ret.std() * z.where(ret.notna())


@pytest.fixture(scope="module")
def shares():
    p = panel(n=40, days=pd.bdate_range("2017-01-02", periods=2100), seed=3)
    return p, S.share_inputs(p)


# --- losses

def test_losses_by_hand():
    assert S.log_loss(np.array([0.8, 0.8]), np.array([1, 0])) == pytest.approx([-np.log(0.8), -np.log(0.2)])
    assert np.isfinite(S.log_loss(np.array([0.0]), np.array([1]))).all()
    # quantiles -1, 0, 1 and outcome 2: errors 3, 2, 1 weighted by .1, .5, .9; outcome -2: 1, 2, 3 weighted by .9, .5, .1
    q = np.array([[-1.0, 0, 1], [-1, 0, 1]])
    assert S.pinball(q, [2, -2]) == pytest.approx([(0.3 + 1 + 0.9) / 3, (0.9 + 1 + 0.3) / 3])


def test_true_quantiles_have_the_lowest_loss():
    r = np.random.default_rng(1).normal(size=50000)
    q = np.quantile(r, S.Q)
    best = S.pinball(np.tile(q, (len(r), 1)), r).mean()
    for k in range(3):
        for d in (-0.2, 0.2):
            assert S.pinball(np.tile(q + d * (np.arange(3) == k), (len(r), 1)), r).mean() > best


def test_average_covers_the_truth_with_overlap():
    g, hit, sig = np.random.default_rng(2), [], []
    for _ in range(500):
        x = np.convolve(g.normal(size=1519), np.ones(20) / 20, "valid")
        a = S.average(x, 60)
        hit.append(a["low"] <= 0 <= a["high"])
        sig.append(a["p"] < 0.05)
    assert 0.91 < np.mean(hit) < 0.98 and 0.02 < np.mean(sig) < 0.09


def test_slope():
    g = np.random.default_rng(3)
    x = g.normal(0, 0.05, 3000)
    good, loud = (S.slope(x * (g.random(3000) < 0.5 + k * x) - x * 0.5, x * x, 5) for k in (1, 0.0))
    assert good["low"] < 1 < good["high"] and good["low"] > 0 and loud["low"] < 0 < loud["high"] < 1
    assert S.slope(np.zeros(9), np.zeros(9), 5)["slope"] is None


# --- the same forecasts that the page shows

@pytest.mark.parametrize("h", [1, 20])
def test_combined_forecast_is_reproduced(h):
    o, c, X, *_ = inputs(n=1900)
    ret = planted(X, F.index_target(o, c, h), 0.35)
    d = F.walk(X, ret, h)
    assert np.allclose(S.combine(d, h), d["Combined"], equal_nan=True)
    assert h == 20 or (d["w1"] > 0).any()
    say = (d["w1"] + d["w2"]).dropna()
    assert set(say.round(9)) <= {0.0, 1.0}                            # influence is all or nothing
    old = S.combine(d, h, True)                                       # the former rule listened sooner
    base = d["Historical rate"].to_numpy()
    assert ((old != base) & np.isfinite(old)).sum() > (say > 0).sum()


def test_ranges_are_those_of_the_page():
    o, c, X, v, u = inputs()
    for r in F.index_study(o, c, v, u):
        h, s = r["horizon"], r["similar"]
        got = S.ranges(X.to_numpy(float), F.index_target(o, c, h).to_numpy(float), [len(X) - 1], h)[0]
        assert got[:3] == pytest.approx([s["worst_tenth"], s["median"], s["best_tenth"]])


def test_share_forecasts_are_those_of_the_page(shares):
    p, s = shares
    f, page = S.share_forecasts(s), F.share_study(p)
    k = np.isfinite(f["P"]) & np.isfinite(f["y"])
    assert len(f["rows"]) == page["tests"] and k.sum() == page["forecasts"]
    assert S.brier(f["P"][k], f["y"][k]).mean() == pytest.approx(page["brier"], abs=1e-12)
    g = S.per_day(f["P"], f["y"], np.full(f["P"].shape, .5), S.brier)
    assert S.average(g, S.SHARE_BLOCK)["score"] == pytest.approx(page["score"])
    assert S.top_tenth(s, f).mean() == pytest.approx(page["top_tenth"])
    now = {x["symbol"]: x["model"] for x in page["now"]}
    assert all(f["latest"][list(p.symbols).index(k)] == pytest.approx(v) for k, v in now.items())


def test_nothing_uses_later_outcomes(shares):
    o, c, X, *_ = inputs()
    ret, t = F.index_target(o, c, 20), 1300
    wild = ret.copy()
    wild.iloc[t - 19:] = -wild.iloc[t - 19:] * 9                      # outcomes not known at the close of day t
    a, b = (S.ranges(X.to_numpy(float), r.to_numpy(float), [t], 20) for r in (ret, wild))
    assert np.array_equal(a, b)
    wild.iloc[t - 20] = 9                                             # the last one that is known does count
    assert not np.array_equal(a[:, 3:], S.ranges(X.to_numpy(float), wild.to_numpy(float), [t], 20)[:, 3:])
    s = shares[1]
    f, cut = S.share_forecasts(s), 1400
    later = s["ret"].copy()
    later[cut - 20:-20] = np.random.default_rng(0).normal(size=later[cut - 20:-20].shape)
    g, before = S.share_forecasts(s, later), f["rows"] <= cut
    assert before.sum() > 50 and np.array_equal(f["P"][before], g["P"][before], equal_nan=True) and np.array_equal(f["shown"][before], g["shown"][before], equal_nan=True)


# --- the wrong outcomes

def test_wrong_dates_keep_the_outcomes():
    r = pd.Series([1.0, 2, 3, 4, np.nan, np.nan])
    assert S.wrong_dates(r, 1).tolist()[:4] == [4, 1, 2, 3] and S.wrong_dates(r, 1).isna().sum() == 2


def test_wrong_shares_keep_each_day(shares):
    p, s = shares
    r = S.wrong_shares(s["ret"], E.Twin(p, 5))
    assert np.allclose(np.sort(r[500]), np.sort(s["ret"][500])) and not np.allclose(r[500], s["ret"][500])


def test_a_real_signal_beats_wrong_dates_and_noise_does_not():
    o, c, X, *_ = inputs(n=1700)
    ret = F.index_target(o, c, 1)
    def gain(r):
        d = F.walk(X, r, 1).dropna(subset=["y", "Logistic"])
        return (S.log_loss(d["Historical rate"], d["y"]) - S.log_loss(d["Logistic"], d["y"])).to_numpy()
    luck = [gain(S.wrong_dates(ret, k)).mean() for k in range(260, 1400, 60)]
    good = gain(planted(X, ret, 0.3))
    assert E.twin_p(good.mean(), luck) == 0.05 and S.average(good, 5)["p"] < 0.01
    assert E.twin_p(gain(ret).mean(), luck) > 0.05 and np.mean(luck) < 0         # fitting noise costs something


def test_influence_of_the_share_model_uses_known_outcomes_only(shares):
    p, s = shares
    z = s["X"][:, :, 1]
    r = s["ret"] + 0.15 * np.nanstd(s["ret"]) * z / np.nanstd(z)
    f = S.share_forecasts(s, r)
    with np.errstate(all="ignore"):
        use = np.nanmedian((f["shown"] - 0.5) / (f["P"] - 0.5), axis=1)
    g = S.per_day(f["P"], f["y"], np.full(f["P"].shape, .5), S.brier)
    first, given = f["rows"][0], []
    for i, t in enumerate(f["rows"]):
        if (t - first) % 60 == 0:                                      # the days on which it is fitted again
            want = F.weight(g[f["rows"] + 20 < t], S.SHARE_BLOCK)
            given.append(want)
            assert use[i] == pytest.approx(want, abs=1e-9)
    assert set(given) == {0.0, 1.0} and use[0] == 0


def test_a_real_share_signal_is_found(shares):
    p, s = shares
    z = s["X"][:, :, 1]
    r = s["ret"] + 0.15 * np.nanstd(s["ret"]) * z / np.nanstd(z)
    f, n = S.share_forecasts(s, r), S.share_forecasts(s)
    p_of = lambda f: S.average(S.per_day(f["P"], f["y"], np.full(f["P"].shape, .5), S.log_loss), S.SHARE_BLOCK)["p"]
    assert p_of(f) < 0.01 < p_of(n)


# --- grading

def test_without_the_best_year():
    d = pd.to_datetime(["2021-01-01", "2021-01-02", "2022-01-01", "2022-01-02", "2023-01-01", "2023-01-02"])
    c = pd.DataFrame({"a": True}, d)
    assert S.steady(np.array([1.0, 1, 5, 5, -3, -3]), d, 1, c)["without_best_year"] == pytest.approx(-1)


def test_conditions_and_best_year():
    d = pd.bdate_range("2021-01-01", periods=1000)
    g = np.where(d.year == 2022, 1.0, -0.1) + np.random.default_rng(1).normal(0, 0.01, 1000)
    c = pd.DataFrame({"a": d.year == 2022, "b": d.year != 2022}, d)
    x = S.steady(g, d, 5, c)
    assert x["without_best_year"] == pytest.approx(-0.1, abs=0.01) and x["conditions"]["a"]["mean"] == pytest.approx(1, abs=0.01) and x["conditions"]["b"]["high"] < 0


def test_the_rule():
    fine = {"mean": 0.01, "low": 0.004, "high": 0.02}
    good = {"gain": fine, "differs": 1.0, "brier_gain": 0.001, "p_loss": 0.01, "p_placebo": 0.02, "without_best_year": 0.002, "conditions": {"a": fine, "b": {"mean": -1, "low": -2, "high": 0.1}}, "leaks": []}
    assert S.judge(good)["verdict"] == "candidate" and S.judge(good | {"brier_gain": None})["verdict"] == "candidate"
    for bad in ({"p_loss": 0.05}, {"p_placebo": 0.2}, {"brier_gain": -0.001}, {"without_best_year": -0.1}, {"leaks": ["x"]}, {"conditions": {"a": {"mean": -1, "low": -2, "high": -0.1}}}):
        r = S.judge(good | bad)
        assert r["verdict"] == "no skill shown" and len(r["failed"]) == 1, bad
    assert S.judge(good | {"gain": {"mean": -0.01, "low": -0.02, "high": -0.001}})["verdict"] == "worse than the usual rate"
    assert S.judge(good | {"differs": 0})["verdict"] == "says nothing"


# --- money

def test_trade_by_hand():
    """One long and one short decision, held two sessions, half the money each."""
    p = panel(n=2, days=pd.bdate_range("2020-01-01", periods=60))
    c, o = p.index["^NSEI"], p.index["^NSEI"].shift() * 1.001
    x = {"rows": np.arange(30, 50), "base": np.full(20, 0.5), "p": {"m": np.full(20, 0.5)}}
    x["p"]["m"][0], x["p"]["m"][5], x["p"]["m"][9] = 0.6, 0.4, 0.52      # the last is too close to the usual rate
    got = S.trade(p, x, "m", 2, o)
    buy, sell = (float(FUTURES.fees(1e6, b)) / 1e6 + FUTURES.half_spread for b in (True, False))
    d = c.pct_change()
    long = (c.iloc[31] / o.iloc[31] - 1) + d.iloc[32] - 2 * 0.0002 - buy - sell
    short = -(c.iloc[36] / o.iloc[36] - 1) - d.iloc[37] - buy - sell
    assert got["decisions"] == 2 and got["yearly"] == pytest.approx((long + short) / 2 / 29 * 247)
    assert got["hold"] == pytest.approx((d - 0.0002).iloc[31:].mean() * 247)
    x["p"]["m"][:] = 0.5
    assert S.trade(p, x, "m", 2, o)["p"] == 1.0


# --- the live record

def record(days, right):
    g = np.random.default_rng(4)
    y = (g.random(days) < 0.5).astype(float)
    p = np.where(y == 1, 0.7, 0.3) + g.normal(0, 0.02, days) if right else np.full(days, 0.5)
    return pd.DataFrame({"model": "m", "version": "v", "target": "t", "horizon": 1, "origin": pd.bdate_range("2027-01-01", periods=days).astype(str), "p": p, "b": 0.5, "y": y})


def test_early_success_earns_no_verdict():
    x = S.live(record(493, True))[0]
    assert x["status"] == "too early" and "gain" not in x and x["days"] == 493
    x = S.live(record(700, True))[0]
    assert x["status"] == "judged" and x["confirmed"] and x["level"] == pytest.approx(0.01 / 14)
    late = record(700, True)
    late.loc[494:, "p"] = 1 - late.loc[494:, "p"]                      # what came after the planned look is not peeked at
    assert S.live(late)[0]["gain"]["mean"] == pytest.approx(x["gain"]["mean"])
    assert not S.live(record(988, False))[0]["confirmed"]


def test_unknown_outcomes_wait():
    d = record(30, True)
    d.loc[20:, "y"] = np.nan
    x = S.live(d)[0]
    assert (x["stored"], x["waiting"], x["days"]) == (30, 10, 20)

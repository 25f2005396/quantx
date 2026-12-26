"""The evidence layer, on data where the right answer is known."""
import sqlite3
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from quantx import evidence as E
from quantx.backtest import simulate
from quantx.strategies import SPECS, Spec, momentum
from quantx.validation import walk_forward
from tests.conftest import make_panel

G = np.random.default_rng(5)


@pytest.fixture(scope="module")
def big():
    return make_panel(days=1400, names=24, seed=8)


def small(spec):
    return replace(spec, grid={k: v[:2] for k, v in spec.grid.items()})


# --- walk-forward

def test_choice_of_settings_matches_the_published_code():
    a = G.normal(0, 0.01, (1500, 5))
    a[:, 4] = 0.0
    assert E.choose(a, 756, 126) == walk_forward(pd.DataFrame(a), 0)


def test_choice_uses_the_window_before_and_weighs_risk():
    a = np.c_[np.tile([0.001, 0.0012], 450), np.tile([0.001, 0.0011], 450)]
    a[756, 1] = -1.0                      # the first day of the period itself: too late to matter
    assert E.choose(a, 756, 126)[0][2] == 1
    a[755, 1] = -1.0                      # the last day before it does matter
    assert E.choose(a, 756, 126)[0][2] == 0
    b = np.c_[np.tile([0.1, -0.09], 450), np.tile([0.001, 0.002], 450)]          # the first earns more, at far more risk
    assert b[:, 0].mean() > b[:, 1].mean() and E.choose(b, 756, 126)[0][2] == 1


def test_whole_walk_equals_the_published_code(big, monkeypatch):
    """Two programs, written separately, on the same data: same decisions, same start, same returns."""
    from quantx import research
    for name in ("momentum", "breakout"):
        spec = SPECS[name]
        W = [spec.fn(big, **c) for c in spec.configs()]
        bench = E.basket(big)
        x = E.walk(big, spec, W, bench)
        asked, real = [], simulate
        monkeypatch.setattr(research, "load", lambda s: big)
        monkeypatch.setattr(research, "simulate", lambda *a: asked.append(a) or real(*a))
        R = pd.DataFrame(x["grid"], big.dates[253:])
        research._evaluate((("nifty50", name), W, R, pd.Series(bench, big.dates[253:]), [0.0, 0.01, 0.02]))
        _, w, _, start = asked[0]
        assert start == x["start"] and w.equals(x["weights"])


# --- twins

def test_a_twin_makes_the_same_trades_in_other_members(big):
    w = momentum(big, 126, 5)
    t = E.Twin(big, 1)
    v = t.apply(w)
    inside = big.member.to_numpy(bool)
    A, B = np.nan_to_num(w.to_numpy()), np.nan_to_num(v.to_numpy())
    assert (np.isnan(v).all(axis=1) == np.isnan(w).all(axis=1)).all()
    assert np.allclose(np.sort(A, axis=1), np.sort(B, axis=1))                 # same sizes on the same days
    assert (B[~inside] == 0).all() and not np.allclose(A, B)
    for a, to in zip(t.first, t.maps):
        m = inside[a]
        assert sorted(to[m]) == list(np.flatnonzero(m))                       # one to one among the members


def test_a_pairing_changes_only_when_one_of_the_two_leaves(big):
    t = E.Twin(big, 2)
    inside = big.member.to_numpy(bool)
    for a, b, x, y in zip(t.first, t.first[1:], t.maps, t.maps[1:]):
        stay = inside[a] & inside[b] & inside[b][x]
        assert stay.sum() >= 18 and (x[stay] == y[stay]).all()


def test_sector_twins_stay_in_the_sector(big):
    s = pd.factorize(big.sector)[0]
    t = E.Twin(big, 3, within_sector=True)
    for a, to in zip(t.first, t.maps):
        m = big.member.to_numpy(bool)[a]
        assert (s[to[m]] == s[m]).all()
    assert any((to[big.member.to_numpy(bool)[a]] != np.flatnonzero(big.member.to_numpy(bool)[a])).any() for a, to in zip(t.first, t.maps))


def test_every_member_is_an_equally_likely_partner(big):
    got = np.bincount([E.Twin(big, k).maps[0][0] for k in range(2000)], minlength=24)
    n = big.member.iloc[0].sum()
    live = got[big.member.iloc[0].to_numpy(bool)]
    assert live.sum() == 2000 and ((live - 2000 / n) ** 2 / (2000 / n)).sum() < 48       # chi-squared, 21 degrees


def test_twin_p_counts_the_real_run():
    assert E.twin_p(5.0, np.zeros(99)) == 0.01 and E.twin_p(0.0, np.zeros(99)) == 1.0 and E.twin_p(1.0, np.r_[np.ones(4), np.zeros(95)]) == 0.05


# --- market adjustment

def test_adjustment_recovers_exposure_and_edge_and_its_error():
    n, k = 1460, 300
    m = G.normal(0.0005, 0.01, (n, 1)).repeat(k, 1)
    R = 0.0002 + 1.3 * m + G.normal(0, 0.006, (n, k))
    x = E.adjusted(R, m, E.resamples(n, 800, 21))
    assert x["beta"].mean() == pytest.approx(1.3, abs=0.01) and x["alpha"].mean() == pytest.approx(0.0002 * 247, abs=0.005)
    assert x["se"].mean() == pytest.approx(x["alpha"].std(), rel=0.12)       # the resampled error is the real one
    import statsmodels.api as sm
    f = sm.OLS(R[:, 0], sm.add_constant(m[:, 0])).fit()
    assert x["alpha"][0] == pytest.approx(f.params[0] * 247) and x["beta"][0] == pytest.approx(f.params[1])


def test_noise_passes_at_the_stated_rate():
    n, k = 1460, 1500
    e = G.normal(size=(n, k)) * np.repeat(np.exp(G.normal(0, 0.6, n // 20)), 20)[:, None]        # calm and wild months
    m = G.normal(0, 0.01, (n, 1)).repeat(k, 1)
    p = E.adjusted(0.006 * e + m, m, E.resamples(n, 999, 21))["p"]
    assert 0.03 < (p < 0.05).mean() < 0.075


def test_resamples_keep_blocks_and_length():
    C = E.resamples(1000, 400, 21, 1)
    assert (C.sum(axis=1) == 1000).all() and C.mean(axis=0) == pytest.approx(np.ones(1000), abs=0.35)
    assert np.corrcoef(C[:, 500], C[:, 501])[0, 1] > 0.8 and abs(np.corrcoef(C[:, 200], C[:, 700])[0, 1]) < 0.2


def test_part_of_the_sessions():
    m = G.normal(0, 0.01, (1000, 1))
    r = m + G.normal(0, 0.001, (1000, 1))
    r[:500] += 0.001
    use = np.arange(1000) < 500
    C = E.resamples(1000, 300, 21)
    assert E.adjusted(r, m, C, use)["alpha"][0] == pytest.approx(0.247, abs=0.03) and abs(E.adjusted(r, m, C, ~use)["alpha"][0]) < 0.04
    alone = E.adjusted(r[:500], m[:500], E.resamples(500, 300, 21))
    assert E.adjusted(r, m, C, use)["se"][0] == pytest.approx(alone["se"][0], rel=0.25) and abs(E.adjusted(r, m, C, use)["T"].mean()) < 0.3


# --- searching

def test_holm_by_hand():
    assert E.holm([0.01, 0.04, 0.03]).tolist() == pytest.approx([0.03, 0.06, 0.06])
    assert E.holm([0.01, 0.04], of=18).tolist() == pytest.approx([0.18, 0.68]) and E.holm([0.9, 0.2]).max() <= 1


def test_romano_wolf():
    T = G.normal(size=(4000, 1)).repeat(10, 1)                # ten copies of one test need no correction
    assert E.romano_wolf(np.r_[1.7, np.zeros(9)], T)[0] == pytest.approx(0.045, abs=0.012)
    T = G.normal(size=(4000, 10))                            # ten different ones do
    p = E.romano_wolf(np.r_[1.7, 3.5, np.zeros(8)], T)
    assert p[0] == pytest.approx(1 - 0.9554 ** 9, abs=0.04) and p[1] < 0.01 and (p[2:] >= p[0]).all()


def test_spa_finds_an_edge_and_not_luck():
    C = E.resamples(1000, 500, 21)
    lucky = [E.spa(G.normal(0, 0.01, (1000, 40)), C) < 0.05 for _ in range(150)]
    assert np.mean(lucky) < 0.11
    d = G.normal(0, 0.01, (1000, 40))
    d[:, 7] += 0.002
    assert E.spa(d, C) < 0.01
    bad = G.normal(-0.01, 0.01, (1000, 200))                  # hopeless ones must not hide a good one
    assert E.spa(np.c_[d[:, 7], bad], C) < 0.01


# --- conditions and timing

def test_conditions_are_known_the_evening_before(big):
    x = E.conditions(big)
    assert not x.iloc[:252].to_numpy().any()
    assert (x.iloc[300:, :2].sum(axis=1) == 1).all() and (x.iloc[300:, 2:].sum(axis=1) == 1).all()
    q = E.scramble(big, 900)
    assert x.iloc[:902].equals(E.conditions(q).iloc[:902]) and not x.equals(E.conditions(q))


def test_timing(big):
    n = len(big.dates)
    market = G.normal(0, 0.01, n - 301)
    know = pd.DataFrame(0.0, big.dates, big.symbols)
    know.iloc[300:-1, 0] = (market > 0).astype(float)
    assert E.timing(know, 300, market)["p"] < 0.01
    luck = [E.timing(pd.DataFrame({"S00": np.r_[np.zeros(300), np.repeat(G.random(n // 20 + 1), 20)[:n - 300]]}, big.dates), 300, G.normal(0, 0.01, n - 301), 299)["p"] for _ in range(100)]
    assert 0.2 < np.mean(np.array(luck) < 0.5) < 0.8


# --- leaks

def test_scrambling_leaves_the_past_alone(big):
    q = E.scramble(big, 1000)
    for f in ("open", "high", "low", "close", "volume", "turnover", "member", "cash", "index"):
        a, b = getattr(big, f), getattr(q, f)
        assert a.iloc[:1001].equals(b.iloc[:1001].astype(a.dtypes.iloc[0] if a.ndim == 2 else a.dtype)) and not a.iloc[1001:].equals(b.iloc[1001:]), f
    assert (q.close.iloc[1001] != big.close.iloc[1001])[big.close.iloc[1001].notna()].all()


@pytest.mark.parametrize("name", ["momentum", "breakout", "pairs"])
def test_real_strategies_do_not_leak(big, name):
    assert E.leaks(big, small(SPECS[name]), [1150, 1290]) == []


def peek(p, days=1, n=5):
    """Cheats openly: ranks on the coming days."""
    w = (p.close.shift(-days) / p.close - 1).where(p.member).rank(axis=1, ascending=False) <= n
    return w.astype(float) / n


def scaled(p, lookback=126, n=5):
    """Cheats quietly: the score is divided by a figure that includes later years."""
    score = (p.close / p.close.shift(lookback) - 1) / p.returns.std()
    return (score.where(p.member).rank(axis=1, ascending=False) <= n).astype(float) / n


@pytest.mark.parametrize("fn,grid", [(peek, {"days": [1, 5]}), (scaled, {"lookback": [63, 126]})])
def test_planted_cheats_are_caught(big, fn, grid):
    assert E.leaks(big, Spec("cheat", fn, grid, "", "", ""), [1150])


def test_a_cheat_in_the_choice_of_settings_is_caught(big, monkeypatch):
    real = E.choose
    monkeypatch.setattr(E, "choose", lambda a, tr, te: [(x, y, int(a[x:].mean(axis=0).argmax())) for x, y, _ in real(a, tr, te)])
    assert E.leaks(big, SPECS["momentum"], [1010, 1136, 1262])          # just after each choice, where it shows


# --- the whole thing

def test_skill_beats_every_twin(big):
    bench = E.basket(big)
    def score(spec, W):
        r = E.walk(big, spec, W, bench)["returns"]
        cash = big.cash.reindex(r.index).to_numpy()
        return E.appraisal((r.to_numpy() - cash)[:, None], (bench[-len(r):] - cash)[:, None])[0]
    cheat = Spec("cheat", peek, {"days": [5, 10]}, "", "", "")
    W = [cheat.fn(big, **c) for c in cheat.configs()]
    twins = [score(cheat, [E.Twin(big, k).apply(w) for w in W]) for k in range(19)]
    assert E.twin_p(score(cheat, W), twins) == 0.05


def test_the_rule():
    good = {"p_market": 0.01, "p_twins": 0.01, "alpha": 0.08, "se": 0.02, "stress": {"costs x2": 0.05, "late": 0.04, "limits": 0.03}, "without_best_year": 0.03,
            "regimes": {"rising market": (0.1, 0.03), "falling market": (-0.01, 0.05)}, "leaks": [], "published": True}
    assert E.judge(good)["verdict"] == "candidate"
    for change in ({"p_market": 0.06}, {"p_twins": 0.2}, {"stress": {"costs x2": 0.05, "late": -0.01}}, {"without_best_year": -0.01}, {"leaks": ["x"]}, {"published": False},
                   {"regimes": {"falling market": (-0.2, 0.05)}}):
        got = E.judge(good | change)
        assert got["verdict"] == "unproven" and len(got["failed"]) == 1, change
    assert E.judge(good | {"alpha": -0.1})["verdict"] == "harmful"


def test_later_data_stays_locked_until_a_planned_look():
    d = pd.bdate_range("2026-01-01", periods=1500)
    m = pd.Series(G.normal(0, 0.01, 1500), d)
    r = m + G.normal(0.001, 0.005, 1500)
    seen = int((d <= E.PROTOCOL["seen_until"]).sum())
    x = E.later(r.iloc[:seen + 493], m)
    assert x == {"status": "locked", "sessions": 493, "next_look": 494}
    x = E.later(r.iloc[:seen + 700], m)
    assert x["sessions"] == 494 and x["level"] == 0.01 and x["confirmed"]          # not a session more than planned
    assert E.later(r, m)["sessions"] == 988


def test_the_record_cannot_be_changed(tmp_path):
    f = tmp_path / "r.db"
    a = E.Record(f)
    for k in range(3):
        a.add("run", f"n{k}", {"alpha": k}, "code", "data")
    for sql in ("delete from runs", "update runs set body='{}'"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            a.db.execute(sql)
    assert a.intact()
    a.db.execute("drop trigger keep_values")
    a.db.execute("update runs set body='{\"alpha\": 9}' where id=2")
    assert not a.intact()


def test_detectable_edge():
    assert E.detectable(0.04, 0.05) == pytest.approx(0.04 * (1.645 + 0.842), abs=1e-3)

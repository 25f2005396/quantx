"""The simulator page's service: measurements against sums done by hand, what may be asked, both engines side by side, and
the permanent record. Runs on the synthetic market; nothing here opens data/."""
import json
import sqlite3
import time
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from quantx import backtest, research, simulator as S
from quantx.costs import DELIVERY, FUTURES
from quantx.evidence import conditions
from quantx.sim import measure, traded
from quantx.sim.compare import Weights, realistic_steps
from quantx.sim.engine import AtOpen, Config, simulate
from quantx.sim.orders import Want
from quantx.strategies import SPECS, equal_weight

FREE = DELIVERY.scaled(0)


@pytest.fixture
def market(panel, monkeypatch):
    """The service on the synthetic market, with a walk-forward test whose settings change half way."""
    t = traded.plain(panel)
    monkeypatch.setattr(S, "_market", lambda slug, data: (panel, t))
    monkeypatch.setattr(S, "fingerprint", lambda: "made-up")
    day = lambda i: str(panel.dates[i].date())
    known = {n: s.configs(panel.breadth) for n, s in SPECS.items()}
    monkeypatch.setattr(S, "folds", lambda slug, name: [{"from": day(400), "to": day(525), "params": known[name][0]}, {"from": day(526), "to": day(651), "params": known[name][-1]},
                                                       {"from": day(652), "to": day(899), "params": known[name][1]}])
    monkeypatch.setattr(S, "LAST", day(899))
    S._cut.cache_clear()
    yield panel
    S._cut.cache_clear()


def ask(p, **k):
    return S.check(S.Request(**k), p)


class Script:
    """Sends given orders on given sessions."""
    def __init__(self, panel, orders):
        self.at = {panel.dates[i]: w for i, w in orders.items()}

    def on_close(self, view):
        return self.at.get(view.date, [])


def tiny(prices, **events):
    """One share at these prices, opening where it closes; interest is nil."""
    d = pd.bdate_range("2024-01-01", periods=len(prices))
    x = pd.DataFrame({"X": np.array(prices, float)}, d)
    one = pd.DataFrame(1e9, d, ["X"])
    p = S.Panel(x, x, x, x, one, one, one > 0, pd.Series({"X": "A"}), pd.DataFrame({"^NSEI": 1.0}, d), cash=pd.Series(0.0, d))
    t = traded.plain(p)
    for name, (i, v) in events.items():
        getattr(t, name).iloc[i, 0] = v
    return p, t


# --- measurements

def test_trades_by_hand():
    """Buy 10 at 100, 10 more at 110, sell 5 at 120, sell 15 at 90: average price 105, so +75 and -225.
    Then buy 10 at 90 and sell them at 99: +90. A last purchase is still open."""
    p, t = tiny([100, 100, 110, 120, 90, 90, 99, 100, 104])
    r = simulate(p, Script(p, {0: [Want("X", 10)], 1: [Want("X", 10)], 2: [Want("X", -5)], 3: [Want("X", -15)], 4: [Want("X", 10)], 5: [Want("X", -10)], 6: [Want("X", 10)]}),
                 Config(capital=10_000, share_costs=replace(FREE, exchange=0.001)))
    done, still = measure.trades(r)
    fee = lambda v: v * 0.001 * 1.18
    assert [x["gain"] for x in done] == pytest.approx([-150, 90])
    assert done[0]["fees"] == pytest.approx(fee(1000 + 1100 + 600 + 1350)) and done[0]["spent"] == 2100 and done[0]["bought"] == 20
    assert done[0]["profit"] == pytest.approx(-150 - fee(4050)) and done[0]["return"] == pytest.approx(done[0]["profit"] / 2100)
    assert (done[0]["opened"][:10], done[0]["closed"][:10], done[0]["ended"], done[0]["side"]) == ("2024-01-02", "2024-01-05", "strategy", "long")
    assert len(still) == 1 and still[0]["profit"] == pytest.approx(40 - fee(1000)) and still[0]["value"] == 1040
    m = measure.metrics(r, p.cash)
    a, b = done[1]["profit"], -done[0]["profit"]
    assert m["trades"] == 2 and m["win_rate"] == 0.5 and m["profit_factor"] == pytest.approx(a / b)
    assert m["average_win"] == pytest.approx(a) and m["average_loss"] == pytest.approx(-b) and m["average_win_return"] == pytest.approx(a / 900)
    assert m["traded"] == 1000 + 1100 + 600 + 1350 + 900 + 990 + 1000 and m["fees"] == pytest.approx(fee(m["traded"]))
    assert m["total"] == pytest.approx((-150 + 90 + 40 - fee(m["traded"])) / 10_000) and m["fills"] == 7


def test_turning_from_long_to_short_ends_one_trade_and_starts_another():
    p, _ = tiny([100, 100, 120, 110, 110])
    from quantx.sim.account import Margin
    r = simulate(p, Script(p, {0: [Want("X", 10)], 1: [Want("X", -30)], 2: [Want("X", 20)]}),
                 Config(capital=100_000, share_costs=replace(FREE, exchange=0.001, gst=0.0), borrow_rate=0.0, margin=Margin(short=0.2)))
    done, still = measure.trades(r)
    assert [(x["side"], x["gain"], x["bought"]) for x in done] == [("long", 200, 10), ("short", 200, 20)] and not still
    assert [x["fees"] for x in done] == pytest.approx([1.0 + 3.6 / 3, 3.6 * 2 / 3 + 2.2])      # the fee of the turning sale is shared out


def test_payouts_and_splits_belong_to_the_trade():
    """10 shares at 100, Rs 4 paid on each, split 1:2, then 20 sold at 48: 40 in payouts and no other gain or loss."""
    p, t = tiny([100, 100, 100, 48, 48, 48], payout=(3, 4.0), split=(3, 2.0))
    r = simulate(p, Script(p, {0: [Want("X", 10)], 3: [Want("X", -20)]}), Config(capital=10_000, share_costs=FREE), traded=t)
    (x,), still = measure.trades(r)
    assert not still and x["payouts"] == 40 and x["gain"] == pytest.approx(-40) and x["profit"] == pytest.approx(0)
    gains, other = measure.by_share(r)
    assert gains["X"] == pytest.approx(0) and r.account.equity == pytest.approx(10_000)


def test_exposure_utilisation_and_slippage_by_hand():
    p, _ = tiny([100, 100, 100, 100, 100])
    r = simulate(p, Script(p, {0: [Want("X", 50)], 2: [Want("X", -50)]}), Config(capital=10_000, share_costs=FREE), fills=AtOpen(0.01))
    m = measure.metrics(r, p.cash)
    assert m["slippage"] == pytest.approx(100) and m["slippage_rate"] == pytest.approx(100 / (50 * 101 + 50 * 99))
    held = 5000 / 9950
    assert m["exposure"] == pytest.approx(held * 2 / 5) and m["most_exposure"] == pytest.approx(held) == m["most_utilisation"] and m["time_invested"] == 0.4
    assert m["turnover"] == pytest.approx(10_000 / r.curve["equity"].mean() / (4 / 247))
    assert measure.metrics(simulate(p, Script(p, {}), Config()), p.cash)["profit_factor"] is None


def test_months_and_years():
    d = pd.to_datetime(["2023-12-28", "2023-12-29", "2024-01-01", "2024-02-01"])
    a, b = measure.calendar(pd.Series([0.1, 0.1, -0.5, 0.2], d))
    assert a["year"] == 2023 and a["months"][11] == pytest.approx(0.21) == a["total"] and a["months"][0] is None
    assert b["months"][:3] == pytest.approx([-0.5, 0.2, None], nan_ok=True) and b["total"] == pytest.approx(-0.4)


def test_conditions_use_only_their_own_sessions_and_need_enough_of_them():
    d = pd.bdate_range("2024-01-01", periods=100)
    r = pd.Series(np.where(np.arange(100) < 70, 0.001, -0.002), d)
    when = pd.DataFrame({"early": np.arange(100) < 70, "late": np.arange(100) >= 70}, d)
    a, b = measure.by_condition(r, r * 2, when)
    assert a["strategy"] == pytest.approx(0.247) and a["market"] == pytest.approx(0.494) and a["sessions"] == 70
    assert b["strategy"] is None and b["sessions"] == 30


def test_sources_add_up_and_find_a_planted_exposure():
    g = np.random.default_rng(0)
    d = pd.bdate_range("2020-01-01", periods=1500)
    cash, market = pd.Series(0.0002, d), pd.Series(g.normal(0.0006, 0.01, 1500), d)
    free = cash + 0.5 * (market - cash) + 0.0003 + g.normal(0, 1e-4, 1500)
    x = measure.sources(free - 0.0001, free, market, cash)
    assert x["cash"] + x["market"] + x["choice"] + x["costs"] == pytest.approx(x["total"], abs=1e-12)
    assert x["beta"] == pytest.approx(0.5, abs=0.01) and x["choice"] == pytest.approx(0.0003 * 247, abs=0.003) and x["costs"] == pytest.approx(-0.0247)
    assert measure.sources(cash, cash, market, cash)["market"] == 0


def test_profit_by_share_accounts_for_every_rupee(market):
    p = market
    w = SPECS["momentum"].fn(p, **SPECS["momentum"].configs()[0])
    r = simulate(p, Weights(w), start=300, **realistic_steps(p, backtest.Config(), traded.plain(p))[-1][1])
    gains, other = measure.by_share(r)
    assert sum(gains.values()) + sum(other.values()) == pytest.approx(r.curve["equity"].iloc[-1] - 1e7, abs=0.01)
    done, still = measure.trades(r)
    assert sum(t["profit"] for t in done + still) + sum(other.values()) == pytest.approx(r.curve["equity"].iloc[-1] - 1e7, abs=0.01)
    rows = measure.order_rows(r)
    assert len(rows) == len(r.orders) and sum(o["fees"] for o in rows) <= r.account.fees + 1e-6
    for o in rows:
        kinds = [k for _, k, _ in o["steps"]]
        assert kinds[:3] == ["RISK_CHECK", "ORDER_CREATED", "ORDER_SUBMITTED"] and kinds.count("FILL") == len(r.orders[o["id"]].fills)
    assert sum(x["orders"] for x in measure.endings(r)) == sum(o.status != "filled" for o in r.orders)


def test_a_gain_smaller_than_its_fees_is_a_loss():
    p, _ = tiny([100, 100, 100.1, 100, 100])
    m = measure.metrics(simulate(p, Script(p, {0: [Want("X", 10)], 1: [Want("X", -10)]}), Config(capital=10_000, share_costs=replace(FREE, exchange=0.001))), p.cash)
    assert m["trades"] == 1 and m["win_rate"] == 0 and m["average_win"] is None and m["average_loss"] < 0


def test_orders_that_did_not_complete_say_why():
    """A sale of shares not held is rejected, a purchase beyond the cash is cut, and one at an unreachable price runs out of time."""
    p, _ = tiny([100] * 6)
    r = simulate(p, Script(p, {0: [Want("X", 1), Want("X", -5), Want("X", 500), Want("X", 3, limit=50.0, keep=2)]}), Config(capital=10_000, share_costs=FREE))
    got = {(x["status"], x["orders"]): x["reason"] for x in measure.endings(r)}
    assert "short overnight" in got["rejected", 1] and "free cash" in got["cancelled", 1] and "2 sessions" in got["expired", 1] and len(got) == 3
    checks = [o["steps"][0][2] for o in measure.order_rows(r)]
    assert [c["passed"] for c in checks] == [True, False, True, True] and "short overnight" in checks[1]["reason"] and checks[2]["reason"] == ""


# --- what may be asked

def test_blanks_are_filled_in(market):
    q = ask(market)
    assert (q.first, q.last, q.keep, q.book) == (str(market.dates[399].date()), str(market.dates[899].date()), 5, "")
    q = ask(market, strategy="momentum", setting="2")
    assert q.first == str(market.dates[S.WARMUP].date())
    assert ask(market, strategy="pairs").book == "futures" and ask(market, strategy="pairs").keep == 3
    assert ask(market, strategy="pairs", rules="standard").book == "shares"
    assert ask(market, shares=("S02", "S01", "S02")).shares == ("S01", "S02")


@pytest.mark.parametrize("bad, words", [
    ({"strategy": "magic"}, "no such strategy"), ({"setting": "99"}, "no such setting"), ({"setting": "-1"}, "no such setting"), ({"shares": ("NOPE",)}, "NOPE"),
    ({"sector": "Z"}, "no such sector"), ({"sector": "A", "shares": ("S01",)}, "not both"), ({"book": "futures"}, "Only the pairs"), ({"first": "2019-02-01"}, "at the earliest"),
    ({"strategy": "pairs", "book": "futures", "rules": "standard"}, "realistic"), ({"strategy": "pairs", "limits": True}, "futures"), ({"strategy": "pairs", "book": "shares", "shares": ("S01",)}, "two shares"),
    ({"first": "2022-05-02", "last": "2022-06-01"}, "at least 60"), ({"first": "2022-01-03", "last": "2021-01-04"}, "at least 60"), ({"shares": ("S11",)}, None), ({"shares": ("S11",), "first": "2021-06-01"}, "was in the list")])
def test_impossible_requests_are_refused_in_words(market, bad, words):
    if words is None:
        assert ask(market, **bad)
        return
    with pytest.raises(S.Refused, match=words):
        ask(market, **bad)


def test_sessions_kept_for_the_final_test_are_never_simulated(market, monkeypatch):
    end = str(market.dates[800].date())
    monkeypatch.setattr(S, "LAST", end)
    assert ask(market).last == end and S._inputs(ask(market))[0].dates[-1] == market.dates[800]
    with pytest.raises(S.Refused, match="kept unseen"):
        ask(market, last=str(market.dates[801].date()))


def test_the_real_lock_is_the_one_the_evidence_was_judged_on():
    from quantx.evidence import PROTOCOL
    assert S.PROTOCOL is PROTOCOL and PROTOCOL["seen_until"] == "2026-12-24"


# --- the run

def test_joined_weights_are_those_of_the_published_walk_forward(panel, monkeypatch):
    monkeypatch.setattr(research, "load", lambda slug: panel)
    monkeypatch.setattr(S, "_market", lambda slug, data: (panel, None))
    asked, real = [], research.simulate
    W, R = research._grid(("test", "momentum"))
    bench = backtest.simulate(panel, equal_weight(panel), backtest.Config(), research.WARMUP).returns
    monkeypatch.setattr(research, "WARMUP", 252)
    short = lambda active, warm: __import__("quantx.validation", fromlist=["x"]).walk_forward(active, warm, 200, 63)
    monkeypatch.setattr(research, "walk_forward", short)
    monkeypatch.setattr(research, "simulate", lambda *a: asked.append(a) or real(*a))
    got = research._evaluate((("test", "momentum"), W, R, bench, [0.0, 0.01, 0.02]))
    _, want, cfg, start = asked[0]
    monkeypatch.setattr(S, "folds", lambda *a: got["folds"])
    monkeypatch.setattr(S, "fingerprint", lambda: "x")
    q = S.Request(last=str(panel.dates[-1].date()))
    parts = S._parts(q, panel)
    assert len({x["setting"] for x in parts}) > 1 or len(parts) > 3
    pd.testing.assert_frame_equal(S.join(panel, parts, dict(enumerate(W)), start), want)


def test_a_run_starting_mid_month_adopts_what_the_rule_was_holding(market):
    w = SPECS["momentum"].fn(market, **SPECS["momentum"].configs()[0])
    i = next(i for i in range(500, 520) if w.iloc[i].isna().all())
    out = S.join(market, [{"from": 1, "to": 900, "setting": 0}], {0: w}, i)
    pd.testing.assert_series_equal(out.iloc[i], w.iloc[:i + 1].dropna(how="all").iloc[-1], check_names=False)
    pd.testing.assert_frame_equal(out.drop(index=market.dates[i]), w.drop(index=market.dates[i]))


@pytest.fixture
def result(market, tmp_path):
    q = ask(market, strategy="reversal", slippage_times=2.0, limits=True)
    return q, S.execute(q, str(tmp_path / "x.db")), tmp_path / "x.db"


def test_one_run_from_end_to_end(market, result):
    q, x, _ = result
    assert x["same"]["agree"] and x["same"]["gap"] < 0.01 and x["same"]["fills"][0] > 20
    # The standard result is the standard backtester's, on the weights of the walk-forward test.
    p, parts = market, S._parts(q, market)
    W = {k: SPECS["reversal"].fn(p, **SPECS["reversal"].configs()[k]) for k in {a["setting"] for a in parts}}
    old = backtest.simulate(p, S.join(p, parts, W, 399), backtest.Config(), 399)
    assert x["standard"]["cagr"] == pytest.approx(old.summary()["cagr"]) and x["standard"]["fills"] == old.orders
    assert x["steps"][0]["cagr"] == pytest.approx(x["standard"]["cagr"]) and x["steps"][-1]["cagr"] == pytest.approx(x["metrics"]["cagr"])
    assert sum(s["change"] for s in x["steps"]) == pytest.approx(x["metrics"]["cagr"] - x["standard"]["cagr"])
    assert [s["name"] for s in x["steps"]][-2:] == ["Your multiple of slippage", "Risk limits"] and len(x["steps"]) == 8
    assert sum(s["profit"] for s in x["shares"] + x["other"]) == pytest.approx(x["metrics"]["end"] - q.capital, abs=0.05)
    assert sum(s["profit"] for s in x["sectors"]) == pytest.approx(sum(s["profit"] for s in x["shares"]))
    assert x["curve"]["event"][0] == 1 == x["curve"]["market"][0] and x["curve"]["dates"][-1] == q.last and x["period"]["sessions"] == 500
    s = x["sources"]
    assert s["cash"] + s["market"] + s["choice"] + s["costs"] == pytest.approx(s["total"])
    assert x["costs"]["free"] > x["costs"]["paid"] and x["costs"]["material"] == (x["costs"]["taken"] > 0.01)
    json.dumps(x, allow_nan=False)


def test_the_same_request_gives_the_same_run(market, result, tmp_path):
    q, x, f = result
    again = S.execute(q, str(tmp_path / "y.db"))
    assert again == x and (tmp_path / "y.db").read_bytes() == f.read_bytes()


def test_nothing_after_the_last_session_changes_a_run(market, monkeypatch, tmp_path):
    """The strongest check against looking ahead: spoil every later price, and the result must stay as it was."""
    q = ask(market, strategy="breakout", last=str(market.dates[700].date()))
    x = S.execute(q, str(tmp_path / "a.db"))
    spoil = lambda f: f.where(np.tile(np.arange(len(f))[:, None] <= 700, f.shape[1]), f * 7 + 3)
    bad = replace(market, **{k: spoil(getattr(market, k)) for k in ("open", "high", "low", "close", "volume", "turnover")}, member=market.member & (np.arange(900) <= 700)[:, None])
    monkeypatch.setattr(S, "_market", lambda slug, data: (bad, traded.plain(bad)))
    S._cut.cache_clear()
    assert S.execute(q, str(tmp_path / "b.db")) == x


def test_only_the_chosen_shares_are_bought(market, tmp_path):
    q = ask(market, shares=("S01", "S02", "S04"))
    x = S.execute(q, str(tmp_path / "x.db"))
    assert {s["name"] for s in x["shares"]} <= {"S01", "S02", "S04"} and x["metrics"]["fills"]
    assert any("picked these shares" in n for n in x["notes"]) and any("whole list" in n for n in x["notes"])
    q = ask(market, sector="B")
    x = S.execute(q, str(tmp_path / "y.db"))
    assert {market.sector[s["name"]] for s in x["shares"]} == {"B"}


def test_standard_rules_change_nothing(market, tmp_path):
    x = S.execute(ask(market, rules="standard", charges="today"), str(tmp_path / "x.db"))
    assert len(x["steps"]) == 1 and x["metrics"]["cagr"] == pytest.approx(x["standard"]["cagr"]) and x["why"][-1].startswith("Nothing else was changed")


def test_every_choice_reaches_the_engine(market):
    q = ask(market, participation=0.01, delay=2, keep=9, fee_times=3.0, slippage_times=0.0, limits=True, capital=5e6)
    names, _, s = zip(*S.ladder(q))
    run, _ = S._run(q, S._weights(q, 0), s[-1])
    c = run.config
    assert (c.capital, c.delay, c.keep, c.sized) == (5e6, 2, 9, "close") and c.limits is not None
    day = str(market.dates[500].date())
    from quantx.sim.charges import DELIVERY_THEN
    assert c.share_costs.on(day).stt_sell == pytest.approx(3 * DELIVERY_THEN.on(day).stt_sell)
    assert measure.slippage(run) == 0 and not s[-1]["ticks"]
    assert len(names) == len(set(names)) == 11


def test_a_smaller_part_of_volume_fills_less_under_either_rule(market):
    q = ask(market, capital=1e9)
    w = S._weights(q, 0)
    for real in (False, True):
        few, many = (S._run(q, w, S.SAME | {"volume": real, "participation": x})[0] for x in (0.001, 0.05))
        first = lambda r: sum(abs(f.qty) * f.price for f in r.fills if f.time == r.fills[0].time)
        assert first(few) == pytest.approx(first(many) / 50, rel=0.05)


def test_the_free_run_differs_only_in_costs(market, result):
    q, x, _ = result
    s = S.ladder(q)[-1][2] | {"fees": 0.0, "slippage": 0.0, "ticks": False}
    p, parts = market, S._parts(q, market)
    w = S.join(p, parts, {a["setting"]: S._weights(q, a["setting"]) for a in parts}, 399)
    run, _ = S._run(q, w, s)
    assert run.account.fees == 0 and x["costs"]["free"] == pytest.approx(measure.metrics(run, p.cash)["cagr"])


def test_disagreeing_engines_are_reported(market, monkeypatch, tmp_path):
    """If the standard backtester ever stopped matching, the page must say so and explain nothing else."""
    real = backtest.simulate

    def off(*a, **k):
        r = real(*a, **k)
        return replace(r, equity=r.equity + 50)
    monkeypatch.setattr(S.backtest, "simulate", off)
    x = S.execute(ask(market), str(tmp_path / "x.db"))
    assert not x["same"]["agree"] and x["same"]["gap"] == pytest.approx(50) and "cannot be trusted" in x["why"][0]


def test_charges_and_slippage_scale_apart():
    c = S.priced(FUTURES, 2, 3)
    assert c.stt_sell == 2 * FUTURES.stt_sell and c.brokerage_cap == 40 and c.half_spread == 3 * FUTURES.half_spread and c.impact == 1.5 and c.gst == FUTURES.gst
    assert S.priced(FUTURES, 1, 1) is FUTURES


def test_explanations_say_what_the_numbers_say(market, result):
    _, x, _ = result
    text = " ".join(x["why"])
    assert ("lower" if x["metrics"]["cagr"] < x["standard"]["cagr"] else "higher") in text
    broken = S.why(x | {"same": {"agree": False, "gap": 5e4, "fills": [1, 2]}})
    assert len(broken) == 1 and "did not agree" in broken[0] and "50,000" in broken[0]
    up = S.why(x | {"metrics": x["metrics"] | {"cagr": x["standard"]["cagr"] + 0.05}})
    assert "does not mean that the strategy is better" in " ".join(up)
    q = ask(market, strategy="pairs", setting="0", book="shares")
    assert any("could not have been traded" in n for n in S.notes(q, x)) and any("knowing how the past" in n for n in S.notes(q, x))


# --- the record

def test_the_record_can_only_grow(tmp_path):
    s = S.Store(tmp_path / "s.db")
    a = s.add("asked", {"request": {"x": 1}, "versions": {}}, key="k")
    s.add("failed", {"error": "no"}, a, "k")
    b = s.add("asked", {"request": {"x": 2}, "versions": {}}, key="m")
    s.add("done", {"line": {"cagr": 0.1}, "result": {"r": 1}, "detail": "d"}, b, "m")
    c = s.add("asked", {"request": {"x": 3}, "versions": {}}, key="n")
    assert [(x["run"], x["state"]) for x in s.runs()] == [(c, "interrupted"), (b, "done"), (a, "failed")] and s.runs()[1]["cagr"] == 0.1
    assert (a, b, c) == (1, 2, 3)
    assert s.result(b) == {"r": 1} and s.result(a) is None and s.same("m") == b and s.same("k") is None and s.intact()
    db = sqlite3.connect(tmp_path / "s.db")
    for order in ("delete from rows", "update rows set body = '{}'"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute(order)
    db.executescript("drop trigger keep_values; update rows set body = '{\"line\": {\"cagr\": 9}}' where id = 4;")
    db.close()
    assert not s.intact()


class Here:
    """A pool that works in this process."""
    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass
    map = staticmethod(map)

    def kill_workers(self):
        pass


@pytest.fixture
def runner(market, tmp_path, monkeypatch):
    r = S.Runner(S.Store(tmp_path / "s.db"), tmp_path / "runs")
    monkeypatch.setattr(r, "_pool", Here)
    return r


def finish(r):
    for _ in range(600):
        if not r.state["running"] and not r.busy.locked():
            return
        time.sleep(0.05)
    raise AssertionError("the run did not end")


def test_a_run_is_kept_and_not_repeated(market, runner):
    q = ask(market)
    n = runner.start(q)
    finish(runner)
    assert n == {"run": 1, "again": False} and runner.start(q) == {"run": 1, "again": True}
    x = runner.store.runs()
    assert len(x) == 1 and x[0]["state"] == "done" and x[0]["versions"]["data"] == "made-up" and x[0]["request"]["strategy"] == "momentum" and runner.untouched(1)
    got = runner.listing(1, "orders", size=5)
    assert got["total"] == sum(got["counts"].values()) == x[0].get("orders", got["total"]) and len(got["rows"]) == 5
    assert runner.listing(1, "orders", page=1, size=5)["rows"][0]["id"] == 5
    lost = runner.listing(1, "trades", "lost", worst=True)["rows"]
    assert lost and all(t["profit"] < 0 for t in lost) and [t["profit"] for t in lost] == sorted(t["profit"] for t in lost)
    one = lost[0]["share"]
    assert {t["share"] for t in runner.listing(1, "trades", share=one)["rows"]} == {one}
    assert runner.listing(9, "orders") is None
    f = runner.detail / "1.db"
    f.write_bytes(f.read_bytes()[:-1] + b"x")
    assert not runner.untouched(1)


def test_failures_and_stops_are_kept_too(market, runner, monkeypatch):
    def fails(*a):
        raise ZeroDivisionError("C:/secret/place")
    real = S.execute
    monkeypatch.setattr(S, "execute", fails)
    runner.start(ask(market))
    finish(runner)
    x = runner.store.runs()[0]
    assert x["state"] == "failed" and x["kind"] == "ZeroDivisionError" and "secret" not in json.dumps(x) and "secret" not in runner.state["error"]

    def slow(q, detail, say, run):
        while True:
            time.sleep(0.02)
            say("working", 1, 2)
    monkeypatch.setattr(S, "execute", slow)
    runner.start(ask(market))
    with pytest.raises(RuntimeError, match="Another simulation"):
        runner.start(ask(market, strategy="reversal"))
    runner.stop()
    finish(runner)
    assert [x["state"] for x in runner.store.runs()] == ["stopped", "failed"] and runner.store.intact()
    monkeypatch.setattr(S, "execute", real)
    runner.start(ask(market))            # a failed or stopped run may be tried again
    finish(runner)
    assert runner.store.runs()[0]["state"] == "done" and not list(runner.detail.glob("*.tmp"))


def test_a_result_is_thrown_away_when_prices_change_under_it(market, monkeypatch, tmp_path):
    q = ask(market)
    n = iter(range(10 ** 6))
    monkeypatch.setattr(S, "fingerprint", lambda: f"v{next(n)}")
    with pytest.raises(S.Refused, match="thrown away"):
        S.execute(q, str(tmp_path / "x.db"))


def test_choices_in_words():
    from dataclasses import asdict
    q = S.Request(strategy="pairs", setting="0", shares=tuple("ABCDEF"), book="futures", keep=3, delay=2, limits=True, slippage_times=2.0, participation=0.1)
    text = S.describe(asdict(q))
    for x in ("Fixed setting: entry 1.5, max pairs 10", "A, B, C, D and 2 more", "real futures", "2 times the usual slippage", "10.0% of a day", "2 sessions late", "risk limits on"):
        assert x in text
    assert "wait" not in text and S.describe(asdict(S.Request(keep=5))) == "Settings chosen as it went; all shares; realistic rules"

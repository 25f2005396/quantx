import copy
import sqlite3
from contextlib import closing
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from conftest import make_panel
from quantx import agents, broker
from quantx.agents import Book, Limits
from quantx.paper import CalendarMismatch, PaperDesk
from quantx.scanner import HORIZON, MIN_T, SETUPS, Scanner


@pytest.fixture(scope="module")
def sc(panel):
    return Scanner(panel)


@pytest.fixture
def desk(panel, sc, tmp_path):
    d = PaperDesk(panel, sc, tmp_path / "p.db")
    d.reset(200)
    return d


def test_scanner_has_no_lookahead(panel, sc):
    for n in (500, 760):
        cut = Scanner(panel.until(n))
        assert cut.scan() == sc.scan(n - 1) and cut.avoid() == sc.avoid(n - 1)


def test_evidence_waits_for_outcomes(sc):
    """Outcomes finishing after t must not affect evidence at t."""
    t = 880
    before = sc.evidence("breakout", t, 0.003)
    assert before["t"] is not None
    for frames in (sc.events, sc.results):
        saved = frames["breakout"].copy()
        try:
            frames["breakout"].iloc[t - HORIZON:] = 99.0
            assert sc.evidence("breakout", t, 0.003) == before
            frames["breakout"].iloc[t - HORIZON - 1] = 99.0
            assert sc.evidence("breakout", t, 0.003) != before
        finally:
            frames["breakout"] = saved


@pytest.mark.parametrize("atrs", [2.5, 0.6])
def test_evidence_is_the_trade_the_desk_makes(panel, sc, tmp_path, monkeypatch, atrs):
    """Each closed trade must earn exactly what the scanner recorded for its signal."""
    monkeypatch.setattr("quantx.scanner.STOP_ATR", atrs)
    free = replace(panel, cash=panel.cash * 0)
    s = Scanner(free)
    names = ("S00", "S01", "S02", "S04")
    monkeypatch.setattr("quantx.paper.convene", lambda q, t, book, lim: [
        {"symbol": k, "setup": "test", "action": "BUY", "weight": 0.05, "reference_price": float(free.close[k].iloc[t]), "stop": float(s.stop[k].iloc[t])}
        for k in names if k not in book.weights])
    d = PaperDesk(free, s, tmp_path / "t.db")
    d.reset(200)
    while d.step():
        pass
    with closing(sqlite3.connect(d.path)) as db:
        f = pd.read_sql("select * from fills order by id", db)
    seen = {"stop": 0, "time exit": 0}
    for k in names:
        rows = f[f.symbol == k].to_dict("records")
        for buy, sell in zip(rows[::2], rows[1::2]):
            signal = panel.dates.get_loc(pd.Timestamp(buy["date"])) - 1
            assert buy["side"] == "BUY" and sell["side"] == "SELL"
            if signal >= len(panel.dates) - HORIZON - 1:
                assert np.isnan(s.trades[k].iloc[signal])   # not counted until its full holding period has passed
                continue
            assert s.trades[k].iloc[signal] == pytest.approx(sell["reference"] / buy["reference"] - 1)
            seen[sell["reason"]] += 1
    assert seen["stop"] > 5 and (atrs < 1 or seen["time exit"] > 5)


def test_evidence_is_measured_against_cash(panel, sc):
    rich = Scanner(replace(panel, cash=panel.cash * 3))
    a, b = sc.trades.iloc[300:800].mean().mean(), rich.trades.iloc[300:800].mean().mean()
    assert b < a and a - b < 2 * 0.06 * 31 / 365


def test_a_setup_must_beat_both_cash_and_the_universe(sc, monkeypatch):
    n = len(sc.p.dates)
    g = np.random.default_rng(1)
    up = pd.Series(g.normal(0.03, 0.01, n), sc.p.dates)
    for good, weak in ((sc.results, sc.events), (sc.events, sc.results)):
        with monkeypatch.context() as m:
            m.setitem(good, "breakout", up)
            m.setitem(weak, "breakout", up - 0.03)
            e = sc.evidence("breakout", n - 1, 0.003)
            assert e["t"] < MIN_T and min(e["net_edge"], e["vs_universe"]) < 0
            m.setitem(weak, "breakout", up)
            assert sc.evidence("breakout", n - 1, 0.003)["t"] > MIN_T


def test_account_on_the_wrong_calendar_is_refused(desk, panel):
    for _ in range(3):
        assert desk.step()
    assert desk.summary()["calendar_problem"] is None
    with closing(sqlite3.connect(desk.path)) as db, db:
        db.execute("insert into equity values('2022-01-01', 1e7, 1e7, 0)")   # a Saturday
        db.execute("update equity set date='2022-01-02' where date=(select max(date) from equity)") 
    assert "exchange was shut" in desk.summary()["calendar_problem"]
    before = desk._load()
    with pytest.raises(CalendarMismatch):
        desk.step()
    assert desk._load() == before
    desk.analytics()
    desk.reset(50)
    assert desk.summary()["calendar_problem"] is None and desk.step()


def test_curve_benchmarks_line_up_and_pay_their_way(desk, panel):
    for _ in range(40):
        desk.step()
    c = desk.analytics()["curve"]
    assert len({len(c[k]) for k in ("dates", "equity", "benchmark", "cash")}) == 1
    assert c["benchmark"][0] == c["cash"][0] == 1 and None not in c["benchmark"] + c["cash"]
    start, end = panel.dates.get_loc(pd.Timestamp(c["dates"][0])), panel.dates.get_loc(pd.Timestamp(c["dates"][-1]))
    assert c["cash"][-1] == pytest.approx((1 + panel.cash.iloc[start + 1:end + 1]).prod())
    assert abs(c["benchmark"][1] - 1) > 1e-4   # invested from the first morning, not from the next month


def test_only_members_are_scanned_and_failures_count(panel, sc):
    assert not any((f & ~panel.member).to_numpy().any() for f in sc.fired.values())
    assert all(o["symbol"] != "S09" for t in range(600, 900, 25) for o in sc.scan(t) + sc.avoid(t))
    # Signals shortly before S09 stopped trading must still have an outcome.
    for k, f in sc.fired.items():
        assert sc.events[k].iloc[590:600][f["S09"].iloc[590:600]].notna().all()


def test_paper_desk_settles_a_delisted_holding(panel, sc, tmp_path, monkeypatch):
    d = PaperDesk(panel, sc, tmp_path / "d.db")
    d.reset(len(panel.dates) - 1 - 612)
    monkeypatch.setattr("quantx.paper.convene", lambda s, t, b, l: [] if b.weights else [
        {"symbol": "S09", "setup": "test", "action": "BUY", "weight": 0.05, "reference_price": float(s.p.close["S09"].ffill().iloc[t]), "stop": 0.01}])
    for _ in range(13):
        d.step()
    s = d.summary()
    assert "S09" not in [x["symbol"] for x in s["positions"]] and s["trades_closed"] == 1
    assert d.audit(50, "FILL", "S09")[0]["payload"]["reason"] == "delisted"


def opportunity(sc, row, **ev):
    e = {"n": 500, "events": 900, "edge": 0.02, "net_edge": 0.017, "vs_universe": 0.01, "t": 4.0, "hit_rate": 0.55} | ev
    px = float(sc.p.close["S00"].iloc[row])
    return {"symbol": "S00", "setup": "momentum", "sector": "A", "close": px, "stop": px * 0.95, "downside": -0.05, "cost": 0.003, "evidence": e}


@pytest.fixture
def friendly(monkeypatch):
    monkeypatch.setattr(agents, "market_analyst", lambda *a: agents.Opinion("Market analyst", 0.5, 1.0, ""))


def test_committee_approves_and_sizes(sc, friendly):
    d = agents.decide(sc, 700, opportunity(sc, 700), Book(1e7))
    assert d["action"] == "BUY" and d["weight"] == pytest.approx(0.10)  # 0.5% risk over a 5% stop


@pytest.mark.parametrize("book,word", [
    (Book(1e7, {"S00": 0.05}), "already held"), (Book(1e7, {"S03": 0.15, "S06": 0.15}), "limit"),
    (Book(1e7, {}, "halted"), "halted"), (Book(1e7, {"S01": 0.5, "S02": 0.45}), "fully invested")])
def test_risk_veto_is_final(sc, friendly, book, word):
    d = agents.decide(sc, 700, opportunity(sc, 700), book)
    assert d["action"] == "NO TRADE" and d["weight"] == 0 and word in d["reasons"][0]


def test_no_trade_without_measured_edge(sc, friendly):
    assert agents.decide(sc, 700, opportunity(sc, 700, net_edge=-0.001), Book(1e7))["action"] == "NO TRADE"
    d = agents.decide(sc, 700, opportunity(sc, 700, vs_universe=-0.001), Book(1e7))
    assert d["action"] == "NO TRADE" and "average stock" in " ".join(d["reasons"])
    assert agents.decide(sc, 700, opportunity(sc, 700, net_edge=None, edge=None, t=None), Book(1e7))["action"] == "NO TRADE"


@pytest.mark.parametrize("t,action", [(0.7, "NO TRADE"), (2.0, "NO TRADE"), (3.19, "NO TRADE"), (float("nan"), "NO TRADE"), (MIN_T, "BUY")])
def test_an_edge_that_could_be_luck_is_not_traded(sc, friendly, t, action):
    d = agents.decide(sc, 700, opportunity(sc, 700, t=t), Book(1e7))
    assert d["action"] == action and (action == "BUY" or "could be luck" in " ".join(d["reasons"]))


def force(monkeypatch, sc, stop=0.93, weight=0.05):
    """Make the committee buy S00..S03 every night so the desk's mechanics get exercised."""
    def fake(s, t, book, lim):
        if book.entries_blocked:
            return []
        return [{"symbol": k, "setup": "test", "action": "BUY", "weight": weight, "reference_price": float(s.p.close[k].iloc[t]),
                 "stop": float(s.p.close[k].iloc[t]) * stop} for k in ("S00", "S01", "S02", "S03") if k not in book.weights]
    monkeypatch.setattr("quantx.paper.convene", fake)


def test_cash_reconciles_with_fills(desk, sc, monkeypatch):
    force(monkeypatch, sc)
    desk.p = replace(desk.p, cash=desk.p.cash * 0)
    for _ in range(80):
        assert desk.step()
    with closing(sqlite3.connect(desk.path)) as db:
        f = pd.read_sql("select * from fills", db)
    flow = np.where(f.side == "BUY", -1, 1) * f.qty * f.price - f.fees
    s = desk.summary()
    assert len(f) > 10 and {"BUY", "SELL"} <= set(f.side)
    assert s["cash"] == pytest.approx(1e7 + flow.sum(), abs=0.01)
    assert s["equity"] - 1e7 == pytest.approx(s["realised_pnl"] + sum(x["pnl"] for x in s["positions"]), abs=0.01)


def test_stop_fills_no_better_than_stop_or_open(desk, sc, monkeypatch):
    force(monkeypatch, sc, stop=0.99)
    for _ in range(40):
        desk.step()
    with closing(sqlite3.connect(desk.path)) as db:
        f = pd.read_sql("select * from fills where reason='stop'", db)
    assert len(f)
    for x in f.itertuples():
        assert x.price < x.reference <= sc.p.high[x.symbol].loc[x.date]


def test_kill_switch_flattens_and_stays_off(desk, sc, monkeypatch):
    force(monkeypatch, sc)
    for _ in range(3):
        desk.step()
    assert desk.summary()["positions"]
    desk.kill()
    orders = desk.summary()["orders"]
    assert orders and all(o["qty"] < 0 for o in orders)
    desk.step()
    for _ in range(3):
        desk.step()
    s = desk.summary()
    assert s["killed"] and not s["positions"] and not s["orders"]


def test_drawdown_trips_kill_without_duplicate_orders(panel, sc, tmp_path, monkeypatch):
    force(monkeypatch, sc)
    d = PaperDesk(panel, sc, tmp_path / "k.db", Limits(max_drawdown=0.0001))
    d.reset(200)
    for _ in range(30):
        d.step()
        s = d.summary()
        names = [o["symbol"] for o in s["orders"]]
        assert len(names) == len(set(names))
        if s["killed"]:
            break
    assert s["killed"]


def test_audit_detects_tampering(desk):
    for _ in range(5):
        desk.step()
    assert desk.verify()["intact"]
    with closing(sqlite3.connect(desk.path)) as db, db:
        db.execute("update audit set payload=payload||' ' where seq=2")
    assert desk.verify()["broken_at"] == 2
    with closing(sqlite3.connect(desk.path)) as db, db:
        db.execute("update audit set date='1999-01-01' where seq=1")
    assert desk.verify() == {"intact": False, "entries": 0, "broken_at": 1}


def test_account_survives_readjusted_history(panel, sc, tmp_path, monkeypatch):
    force(monkeypatch, sc)
    d = PaperDesk(panel, sc, tmp_path / "r.db")
    d.reset(200)
    for _ in range(5):
        d.step()
    s, t = d._load(), len(panel.dates) - 196
    before = s["cash"] + sum(x["qty"] * x["mark"] for x in s["positions"].values())
    half = replace(panel, **{k: getattr(panel, k) * 0.5 for k in ("open", "high", "low", "close")})
    d.p = half
    d._rebase(s, t)
    after = s["cash"] + sum(x["qty"] * x["mark"] for x in s["positions"].values())
    assert after == pytest.approx(before, rel=1e-6)


def test_live_trading_is_impossible():
    with pytest.raises(broker.LiveTradingDisabled):
        broker.place_order("RELIANCE", 1)


def test_every_setup_is_described(sc):
    assert set(sc.fired) == set(sc.strength) == set(SETUPS)


@pytest.mark.parametrize("why", ["stop", "kill switch"])
def test_a_missing_price_cannot_block_a_sale(tmp_path, monkeypatch, why):
    """One missing day blanks the 20-day volume and volatility averages. Selling must still work."""
    p = make_panel()
    t = len(p.dates) - 10
    for x in (p.open, p.high, p.low, p.close, p.volume, p.turnover):
        x.iloc[t, 0] = np.nan
    s = Scanner(p)
    d = PaperDesk(p, s, tmp_path / "g.db")
    d.reset(len(p.dates) - 1 - (t - 3))
    force(monkeypatch, s, stop=0.5)
    d.step()
    d.step()
    d.step()                              # the day without a price: S00 is still held at its last price
    held = {x["symbol"]: x for x in d.summary()["positions"]}
    assert held["S00"]["mark"] == pytest.approx(float(p.close["S00"].iloc[t - 1])) and np.isnan(s.adv["S00"].iloc[t])
    if why == "stop":
        p.low.iloc[t + 1, 0] = held["S00"]["stop"] * 0.99
    else:
        d.kill()
    d.step()
    f = d.audit(50, "FILL", "S00")[0]["payload"]
    assert f["side"] == "SELL" and f["reason"] == why and f["price"] > 0
    assert "S00" not in [x["symbol"] for x in d.summary()["positions"]] and d.verify()["intact"]


def test_an_order_with_no_known_liquidity_is_refused(desk, sc):
    desk.sc, s, t = copy.copy(sc), desk._load(), 750
    desk.sc.adv = sc.adv * np.nan
    with closing(desk._db()) as db, db:
        assert desk._fill(db, s, t, "S00", 10, 100.0, "test", 90.0) == 0
    assert not s["positions"] and desk.audit(1)[0]["kind"] == "REJECT"

"""Forecasts, their permanent record, options rules, filings and price sources. Synthetic data only; no network."""
import io
import json
import sqlite3
import zipfile
from datetime import datetime, timedelta, timezone

import httpx
import numpy as np
import pandas as pd
import pytest

from quantx.data import Panel
from quantx.intel import events, forecast, fresh, options_lab, outlook, providers
from quantx.intel.assess import OPTION_ACTIONS, Assessment
from quantx.intel.ledger import Ledger, TooLate, calibration
from quantx.intel.sources import IST, Download, stamp
from quantx.scanner import MIN_T

DAYS = pd.bdate_range("2017-01-02", periods=2000)


def panel(n=30, days=DAYS, seed=0, drift=None):
    g = np.random.default_rng(seed)
    names = [f"S{i}" for i in range(n)]
    r = g.normal(0.0003, 0.015, (len(days), n)) + (0 if drift is None else drift)
    c = pd.DataFrame(100 * np.exp(np.cumsum(r, 0)), days, names)
    o = c.shift().fillna(100) * np.exp(g.normal(0, 0.002, c.shape))
    v = pd.DataFrame(1e6, days, names)
    level = pd.DataFrame({s: 10000 * np.exp(np.cumsum(g.normal(0.0003, 0.01, len(days)))) for s in ("^NSEI", "^NSEBANK")}, days).assign(**{"^INDIAVIX": 15 + g.normal(0, 1, len(days))})
    fields = dict(close=c, open=o, high=np.maximum(c, o) * 1.001, low=np.minimum(c, o) * 0.999, volume=v, turnover=v * c, member=pd.DataFrame(True, days, names), index=level,
                  cash=pd.Series(0.0002, days), sector={s: "A" if i % 2 else "B" for i, s in enumerate(names)})
    have = Panel.__dataclass_fields__
    return Panel(**{k: x for k, x in fields.items() if k in have})


# --- forecasts

def index_inputs(seed=1, n=1500):
    g = np.random.default_rng(seed)
    days = DAYS[:n]
    close = pd.Series(10000 * np.exp(np.cumsum(g.normal(0.0003, 0.01, n))), days)
    return close.shift().fillna(10000) * np.exp(g.normal(0, 0.001, n)), close, pd.Series(15 + g.normal(0, 1, n), days), pd.Series(3000 * np.exp(np.cumsum(g.normal(0, 0.01, n))), days)


def test_forecasts_do_not_change_when_the_future_does():
    o, c, v, u = index_inputs()
    F = forecast.index_features(c, v, u)
    a = forecast.walk(F, forecast.index_target(o, c, 5), 5)
    cut = 1200
    c2, o2, v2, u2 = (x.copy() for x in (c, o, v, u))
    for x in (c2, o2, v2, u2):
        x.iloc[cut + 1:] *= np.linspace(1, 3, len(x) - cut - 1)
    b = forecast.walk(forecast.index_features(c2, v2, u2), forecast.index_target(o2, c2, 5), 5)
    cols = ["Historical rate", "Logistic", "Similar days", "Combined"]
    pd.testing.assert_frame_equal(a[cols].iloc[:cut + 1], b[cols].iloc[:cut + 1])
    assert not np.allclose(a["Logistic"].iloc[cut + 60:], b["Logistic"].iloc[cut + 60:])      # the change does matter afterwards


def test_a_real_signal_earns_influence_and_noise_does_not():
    g = np.random.default_rng(3)
    x = g.normal(size=1500)
    D = DAYS[:1500]
    F = pd.DataFrame({"x": x, "z": g.normal(size=1500)}, D)
    real = pd.Series(np.where(g.random(1500) < 1 / (1 + np.exp(-1.5 * x)), 0.01, -0.01), D)
    d = forecast.walk(F, real, 1)
    top = {r["model"]: r for r in forecast.grade(d, 1)}
    assert top["Logistic"]["trusted"] and d["w1"].iloc[-1] > 0.4 and top["Combined"]["brier"] < top["Combined"]["base_brier"]
    noise = [forecast.walk(F, pd.Series(np.where(np.random.default_rng(s).random(1500) < 0.5, 0.01, -0.01), D), 1) for s in range(6)]
    assert not any(r["trusted"] for d in noise for r in forecast.grade(d, 1))
    assert not any(d[["w1", "w2"]].to_numpy()[np.isfinite(d["Combined"])].any() for d in noise)


def test_influence_starts_at_the_evidence_bar():
    """A lucky run is not enough: below the bar a model has no say at all."""
    g = np.random.default_rng(0).normal(0, 1, 1000)
    scores = [forecast.block_score(g + k, 5) for k in np.linspace(0, 0.3, 40)]
    given = [forecast.weight(g + k, 5) for k in np.linspace(0, 0.3, 40)]
    assert any(1 < s < MIN_T for s in scores) and any(s > MIN_T for s in scores)
    assert given == [float(s >= MIN_T) for s in scores]
    assert forecast.weight(g[:59] + 9, 5) == 0 and forecast.weight(np.zeros(1000), 5) == 0       # too few days; no score


def test_share_forecasts_ignore_the_future(monkeypatch):
    seen = []
    monkeypatch.setattr(forecast, "calibration", lambda p, y: seen.append(p) or [])
    p, q, cut = panel(days=DAYS[:1400]), panel(days=DAYS[:1400]), 1250
    r = forecast.share_study(p)
    swing = np.exp(np.cumsum(np.random.default_rng(9).normal(0, 0.05, (len(DAYS[:1400]) - cut, 30)), 0))
    for name in ("close", "open"):
        getattr(q, name).iloc[cut:] *= swing
    forecast.share_study(q)
    days = np.arange(1399, 251, -5)[::-1]
    days = days[(days >= 252 + forecast.START) & (days + 20 < 1400)]
    before = int((days < cut).sum()) * 30
    assert np.allclose(seen[0][:before], seen[1][:before]) and not np.allclose(seen[0][before + 600:], seen[1][before + 600:])
    assert not r["trusted"] and abs(r["hit_rate"] - 0.5) < 0.05


def test_a_persistent_winner_is_found():
    drift = np.linspace(-0.004, 0.004, 30)
    r = forecast.share_study(panel(days=DAYS, drift=drift))
    assert r["hit_rate"] > 0.6 and r["score"] > MIN_T and r["now"][0]["symbol"] in {f"S{i}" for i in range(20, 30)}


def test_logistic_matches_statsmodels():
    import statsmodels.api as sm
    g = np.random.default_rng(0)
    X = g.normal(size=(400, 3))
    y = (g.random(400) < 1 / (1 + np.exp(-(0.3 + X @ [1, -0.5, 0])))).astype(float)
    assert np.allclose(forecast.logistic(X, y, 0), sm.Logit(y, sm.add_constant(X)).fit(disp=0).params, atol=1e-5)


# --- the permanent record

ROW = {"model": "M", "version": "1", "target": "rises", "instrument": "NIFTY 50", "origin": "2026-12-23", "first_session": "2026-12-24", "horizon": 1, "probability": 0.6, "base_rate": 0.5, "inputs": {"a": 1.0}}
EARLY = datetime(2026, 12, 24, 4, tzinfo=IST)


def test_a_forecast_cannot_be_made_after_the_open(tmp_path):
    with Ledger(tmp_path / "f.db") as L:
        with pytest.raises(TooLate):
            L.add([ROW], datetime(2026, 12, 24, 9, 15, tzinfo=IST))
        with pytest.raises(TooLate):
            L.add([ROW], datetime(2026, 12, 24, 3, 45, tzinfo=timezone.utc))      # 09:15 in India
        assert L.verify()["entries"] == 0
        assert L.add([ROW], EARLY) == 1


def test_the_first_forecast_stands_and_cannot_be_edited(tmp_path):
    p = tmp_path / "f.db"
    with Ledger(p) as L:
        L.add([ROW], EARLY)
        assert L.add([ROW | {"probability": 0.9}], EARLY) == 0
        L.add([ROW | {"horizon": 5}], EARLY)
        for q in ("update forecast set probability=0.9", "delete from forecast"):
            with pytest.raises(sqlite3.IntegrityError):
                L.db.execute(q)
        assert L.recent()[-1]["probability"] == 0.6 and L.verify()["ok"]
        L.db.execute("drop trigger keep_f")          # even with the lock removed, an edit shows
        L.db.execute("update forecast set probability=0.9 where id=1")
        assert L.verify() == {"ok": False, "broken_at": 1}


def test_outcomes_wait_for_the_horizon_then_score_once(tmp_path):
    p = panel(days=pd.bdate_range("2026-11-02", periods=40))
    o = p.index["^NSEI"].shift().fillna(1e4)
    rows = [ROW | {"origin": str(p.dates[-2].date()), "horizon": h, "first_session": str(p.dates[-1].date())} for h in (1, 5)]
    with Ledger(tmp_path / "f.db") as L:
        L.add(rows, datetime.combine(p.dates[-1].date(), datetime.min.time(), IST))
        find = lambda f: outlook.outcome(p, o, f)
        assert L.resolve(find) == 1 and L.resolve(find) == 0
        done = {r["horizon"]: r for r in L.recent()}
        true = p.index["^NSEI"].iloc[-1] / o.iloc[-1] - 1
        assert done[1]["value"] == pytest.approx(true) and done[1]["happened"] == (true > 0) and done[5]["happened"] is None
        with pytest.raises(sqlite3.IntegrityError):
            L.db.execute("update outcome set happened=1")
        s = {r["horizon"]: r for r in L.scorecard()}
        assert s[1]["brier"] == pytest.approx((0.6 - (true > 0)) ** 2) and s[1]["days"] == 1 and s[5]["waiting"] == 1


def test_american_close_must_be_final():
    day = pd.Timestamp("2026-12-23")
    evening = datetime(2026, 12, 23, 23, 30, tzinfo=IST)      # New York is mid-session
    morning = datetime(2026, 12, 24, 4, 0, tzinfo=IST)
    s = pd.Series([1.0, 2.0], [day - pd.Timedelta(days=1), day])
    assert not outlook.us_ready(day, evening) and len(outlook.finished_us(s, evening)) == 1
    assert outlook.us_ready(day, morning) and len(outlook.finished_us(s, morning)) == 2


def test_calibration_counts():
    c = calibration([0.6, 0.6, 0.4, 0.6], [1, 0, 0, 1])
    assert [(x["n"], round(x["happened"], 3)) for x in c] == [(1, 0.0), (3, 0.667)]


# --- keeping prices right

@pytest.mark.parametrize("text,k,d", [("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share", 5, 0), ("Bonus 3:1", 4, 0), ("Bonus 1:2", 1.5, 0), ("Dividend - Rs 6 Per Share", 1, 6),
                                       ("Interim Dividend - Rs 5.50 Per Share", 1, 5.5), ("Annual General Meeting", 1, 0), ("Consolidation From Re 1 To Rs 10 Per Share", 0.1, 0)])
def test_corporate_action_wording(text, k, d):
    assert fresh.share_change(text) == pytest.approx(k) and fresh.dividend(text) == d


def extended(monkeypatch, closes, previous, change=None, held=None):
    p = panel(4, pd.bdate_range("2026-11-02", periods=30))
    day = p.dates[-1] + pd.offsets.BDay(1)
    base = p.close.iloc[-1] if held is None else held
    cash = pd.DataFrame({"OpnPric": closes, "HghPric": closes, "LwPric": closes, "ClsPric": closes, "PrvsClsgPric": previous, "TtlTradgVol": 1, "TtlTrfVal": 1}, p.symbols, dtype=float)
    ix = pd.DataFrame({"Closing Index Value": [1.0]}, ["Nifty 50"])
    monkeypatch.setattr(fresh, "session_file", lambda f, d: (cash, ix) if d == day else None)
    monkeypatch.setattr(fresh, "actions", lambda f, a, b: {(day, "S0"): change} if change else {})
    return p, *fresh.extend(p, None, base, day.to_pydatetime())


def test_new_session_is_added(monkeypatch):
    last = panel(4, pd.bdate_range("2026-11-02", periods=30)).close.iloc[-1]
    p, q, notes = extended(monkeypatch, (last * 1.01).to_numpy(), last.to_numpy())
    assert len(q.dates) == len(p.dates) + 1 and not notes
    assert np.allclose(q.close.iloc[-1] / q.close.iloc[-2], 1.01)


def test_splits_are_recognised_and_a_false_crash_is_refused(monkeypatch):
    last = panel(4, pd.bdate_range("2026-11-02", periods=30)).close.iloc[-1]
    before = last.to_numpy().copy()
    before[0] *= 20                                  # NSE's previous close is still on the old share count
    _, q, notes = extended(monkeypatch, last.to_numpy() * 1.02, before, (20.0, 0.0))
    assert not notes and q.close["S0"].iloc[-1] / q.close["S0"].iloc[-2] == pytest.approx(1.02)
    crash = last.to_numpy() * 1.0
    crash[0] /= 20                                   # stored price not adjusted for the split
    for change in (None, (20.0, 0.0)):
        _, q, notes = extended(monkeypatch, crash, last.to_numpy(), change)
        assert "S0" in notes[0] and np.isnan(q.close["S0"].iloc[-1]) and np.isfinite(q.close["S1"].iloc[-1])


def test_dividend_is_part_of_the_return(monkeypatch):
    last = panel(4, pd.bdate_range("2026-11-02", periods=30)).close.iloc[-1]
    _, q, _ = extended(monkeypatch, last.to_numpy() * 0.98, last.to_numpy(), (1.0, float(last["S0"]) * 0.02))
    r = q.close.iloc[-1] / q.close.iloc[-2] - 1
    assert r["S0"] == pytest.approx(0, abs=0.001) and r["S1"] == pytest.approx(-0.02)


def test_repeated_index_closes_are_corrected_and_listed(monkeypatch):
    p = panel(4, pd.bdate_range("2026-11-02", periods=30))
    truth = p.index.copy()
    p.index.iloc[10, 0], p.index.iloc[12, 0] = p.index.iloc[9, 0], p.index.iloc[11, 0]
    file = lambda f, d: None if d == p.dates[12] else pd.DataFrame({"Closing Index Value": [truth.at[d, s] for s in truth]}, [fresh.INDEX_NAMES[s].lower() for s in truth])
    monkeypatch.setattr(fresh, "official_index", file)
    before = p.index.copy()
    q, fixed = fresh.repair_index(p, None)
    assert q.index.iloc[10, 0] == truth.iloc[10, 0] and [x["official"] is None for x in fixed] == [False, True]
    pd.testing.assert_frame_equal(p.index, before)          # the stored panel is untouched


def test_bar_faults_are_counted():
    s = pd.bdate_range("2026-01-01", periods=60)
    b = pd.DataFrame({"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": 1000.0}, s)
    b.loc[s[30], "high"] = 90
    b.loc[s[40], "close"] = 150
    b.loc[s[50], "volume"] = 1e6
    b = pd.concat([b.drop(s[10]), b.loc[[s[20]]]])
    x = fresh.bar_problems(b, s)
    assert (x["missing"], x["duplicates"], x["out_of_order"], x["volume_spikes"], x["large_moves"]) == (1, 1, 1, 1, 2) and x["impossible"] == 2


def test_next_session_skips_holidays_and_weekends():
    assert fresh.next_session(pd.Timestamp("2026-12-24"), {pd.Timestamp("2026-12-25")}) == pd.Timestamp("2026-12-28")


# --- options

LEG = lambda q, k, s, p: {"qty": q, "kind": k, "strike": float(s), "price": float(p)}
FREE = options_lab.OptionCosts(*[0.0] * 9)


def test_option_outcomes_and_limits():
    spread = [LEG(1, "CE", 100, 5), LEG(-1, "CE", 110, 2)]
    assert options_lab.outcome(spread, 120, 1, FREE) == (7, 7) and options_lab.outcome(spread, 90, 1, FREE) == (-3, -3)
    x = options_lab.profile(spread, 1, FREE)
    assert (x["max_profit"], x["max_loss"], x["breakeven"]) == (7, -3, [103])
    assert options_lab.profile([LEG(-1, "CE", 100, 5)], 1, FREE)["max_loss"] is None
    put = options_lab.profile([LEG(-1, "PE", 100, 5)], 1, FREE)
    assert (put["max_loss"], put["max_profit"]) == (-95, 5)
    condor = options_lab.profile([LEG(-1, "CE", 110, 3), LEG(1, "CE", 120, 1), LEG(-1, "PE", 90, 3), LEG(1, "PE", 80, 1)], 1, FREE)
    assert (condor["max_profit"], condor["max_loss"], condor["breakeven"]) == (4, -6, [86, 114])


def test_option_costs_always_reduce_profit():
    c = options_lab.COSTS
    assert c.entry(200, -1, 65) == pytest.approx((200 * (0.0003553 + 1e-6) + 20 / 65) * 1.18 + 200 * 0.0015 + 2.05)
    for legs in ([LEG(1, "CE", 100, 5)], [LEG(-1, "PE", 100, 5)]):
        g, n = options_lab.outcome(legs, 130, 65)
        assert n < g
    assert c.exercise(30, 1) == pytest.approx(0.045) and c.exercise(30, -1) == 0


def chain_file(day, end, new, spot=20000):
    ks = np.arange(18000, 22001, 50)
    rows = [("NIFTY", end, k, t, max(spot - k if t == "CE" else k - spot, 0) + 300 * np.exp(-((k - spot) / 900) ** 2), 100, 1000) for k in ks for t in ("CE", "PE")]
    d = pd.DataFrame(rows, columns=["s", "e", "k", "t", "c", "v", "o"])
    if new:
        d = d.assign(e=d["e"].dt.strftime("%Y-%m-%d")).set_axis(["TckrSymb", "XpryDt", "StrkPric", "OptnTp", "ClsPric", "TtlTradgVol", "OpnIntrst"], axis=1)
    else:
        d = d.assign(e=d["e"].dt.strftime("%d-%b-%Y")).set_axis(["SYMBOL", "EXPIRY_DT", "STRIKE_PR", "OPTION_TYP", "CLOSE", "CONTRACTS", "OPEN_INT"], axis=1)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("x.csv", d.to_csv(index=False))
    return b.getvalue()


def test_both_file_formats_read_the_same():
    end = pd.Timestamp("2024-08-06")
    a, b = (options_lab.trim(chain_file(None, end, new)) for new in (True, False))
    pd.testing.assert_frame_equal(a, b, check_dtype=False)
    assert (a["expiry"] == end).all()
    x = options_lab.build(a, 20000.0)
    assert set(x["legs"]) == set(options_lab.STRUCTURES) and x["atm"] == 20000
    assert options_lab.build(a.assign(volume=0), 20000.0) is None


def test_option_trades_never_overlap_and_use_only_entry_prices(monkeypatch):
    days = pd.bdate_range("2017-01-02", periods=400)
    ix = pd.DataFrame({"^NSEI": 20000.0, "^NSEBANK": 20000.0}, days)
    ends = [days[i] for i in range(24, 400, 21)]
    snaps = lambda f, day: pd.concat([options_lab.trim(chain_file(day, e, False)) for e in ends if 0 < (e - day).days < 70] or [pd.DataFrame(columns=options_lab.COLUMNS).astype({"expiry": "datetime64[ns]"})])
    monkeypatch.setattr(options_lab, "snapshot", snaps)
    h = options_lab.history(None, ix)
    t = h[h["structure"] == "BUY CALL"]
    assert len(t) > 10 and (t["entry"].iloc[1:].to_numpy() > t["expiry"].iloc[:-1].to_numpy()).all()
    assert (t["gross"] < 0).all() and (h.loc[h["structure"] == "SELL CALL", "gross"] > 0).all()      # index never moves


def test_unlimited_loss_is_never_recommended(monkeypatch):
    end, day = pd.Timestamp("2024-08-06"), pd.Timestamp("2024-07-05")
    days = pd.bdate_range(end=day, periods=300)
    ix = pd.DataFrame({"^NSEI": 20000 + np.arange(300) % 2, "^NSEBANK": 1.0}, days, dtype=float)
    ix.iloc[-1] = 20000.0
    d = options_lab.trim(chain_file(day, end, False))
    results = [{"symbol": "NIFTY", "structure": s, "when": "Every month", "trades": 100, "net": 0.01, "score": 9.0, "passes": True, "why": ""} for s in options_lab.STRUCTURES]
    rows, verdicts = options_lab.current(d, day, ix, results, stamp("nse_fo", datetime.now(IST)))
    ok = {r["structure"]: r["passes"] for r in rows}
    assert not ok["SELL CALL"] and ok["BUY CALL"] and verdicts[0].action in OPTION_ACTIONS


def test_stale_data_cancels_an_option_action():
    old = stamp("nse_fo", datetime.now(timezone.utc) - timedelta(days=30))
    assert Assessment("x", "x", "x", "IRON CONDOR", "x", stamps=[old]).action == "NO-TRADE"


# --- filings

def test_reaction_session_follows_publication_time():
    d = pd.DatetimeIndex(["2026-12-22", "2026-12-23", "2026-12-24"])
    at = lambda s: events.reaction_row(d, pd.Timestamp(s))
    assert at("2026-12-23 09:00") == 1 and at("2026-12-23 15:29") == 1 and at("2026-12-23 15:30") == 2 and at("2026-12-20 12:00") == 0 and at("2026-12-24 18:00") == 3


@pytest.mark.parametrize("desc,text,want", [("Financial Result Updates", "", "Results"), ("Outcome of Board Meeting", "to consider financial results", "Results"), ("Bagging/Receiving of orders/contracts", "", "Order win"),
                                            ("Credit Rating", "", "Credit rating"), ("Change in Auditors", "appointment of statutory auditor", None), ("Trading Window", "closure", None), ("Bonus", "", "Bonus or split")])
def test_filing_kinds(desc, text, want):
    assert events.kind(desc, text) == want


def filed(p, rows, kind="Results", hour=10):
    return pd.DataFrame([{"symbol": s, "time": p.dates[i] + pd.Timedelta(hours=hour), "desc": "", "text": "t", "link": "", "kind": kind} for i, s in rows])


def test_event_returns_start_after_the_reaction():
    p = panel(10, DAYS[:400])
    e, _ = events.study(filed(p, [(200, "S3")]), p)
    close, open_ = p.close, p.open
    r = close.iloc[220] / open_.iloc[201] - 1
    assert e.iloc[0]["after20"] == pytest.approx(r["S3"] - r.mean()) and e.iloc[0]["reaction"] == pytest.approx((p.returns.iloc[200] - p.returns.iloc[200].mean())["S3"])
    late, _ = events.study(filed(p, [(200, "S3")], hour=16), p)
    assert late.iloc[0]["row"] == 201


def test_only_members_count_and_repeats_are_dropped():
    p = panel(10, DAYS[:400])
    p.member.loc[:, "S1"] = False
    e, _ = events.study(filed(p, [(200, "S1"), (200, "S2"), (202, "S2"), (210, "S2")]), p)
    assert e[["symbol", "row"]].values.tolist() == [["S2", 200], ["S2", 210]]


def test_noise_events_pass_nothing():
    p = panel(30, DAYS[:1400], seed=5)
    g = np.random.default_rng(1)
    _, r = events.study(filed(p, [(int(i), f"S{g.integers(30)}") for i in np.sort(g.integers(70, 1370, 800))]), p)
    assert not any(x["passes"] or x["lags"] for x in r)


# --- price sources

NOW = datetime.now(timezone.utc)


def test_broker_adapters_can_only_read_prices():
    bad = ("order", "gtt", "margin", "funds", "position", "holding", "edis", "login")
    paths = [u.split("/v1/")[-1].lower() + u.split("angelbroking/")[-1].lower() for u in providers.READ_ONLY]
    assert not [p for p in paths if any(b in p for b in bad)]
    sent = []
    b = providers.Breeze("a", "b", "c", f=object(), transport=httpx.MockTransport(lambda q: sent.append(q) or httpx.Response(200, json={})))
    for method, url in (("POST", providers.BREEZE + "order"), ("GET", providers.BREEZE + "funds"), ("GET", "https://evil.test/quotes")):
        with pytest.raises(providers.NotAllowed):
            b._call(method, url)
    assert not sent and not [n for c in (providers.Breeze, providers.Angel, providers.Free) for n in dir(c) if "order" in n.lower()]


class Codes:
    def get(self, source, url, **_):
        if url == providers.BREEZE_CODES:
            b = io.BytesIO()
            with zipfile.ZipFile(b, "w") as z:
                z.writestr("NSEScripMaster.txt", '"Token", "ShortName", "Series", "ExchangeCode"\n"2885","RELIND","EQ","RELIANCE"\n')
            return Download(source, b.getvalue(), NOW)
        return Download(source, json.dumps([{"exch_seg": "NSE", "symbol": "RELIANCE-EQ", "token": "2885"}]).encode(), NOW)


def test_breeze_quote_is_signed_and_parsed():
    import hashlib
    traded = (NOW - timedelta(seconds=20)).astimezone(IST).strftime("%d-%b-%Y %H:%M:%S")

    def reply(q):
        if q.url.path.endswith("customerdetails"):
            return httpx.Response(200, json={"Success": {"session_token": "tok"}})
        want = hashlib.sha256((q.headers["X-Timestamp"] + q.content.decode() + "sec").encode()).hexdigest()
        assert q.headers["X-Checksum"] == "token " + want and q.headers["X-SessionToken"] == "tok" and json.loads(q.content)["stock_code"] == "RELIND"
        return httpx.Response(200, json={"Success": [{"exchange_code": "NSE", "ltp": 1235.0, "ltt": traded, "best_bid_price": 1234.9, "best_offer_price": 1235.1, "previous_close": 1230.0, "total_quantity_traded": "10"}], "Error": None})
    q = providers.Breeze("app", "sec", "ses", f=Codes(), transport=httpx.MockTransport(reply)).quotes(["RELIANCE"])[0]
    assert (q.last, q.bid, q.ask, q.volume, q.status) == (1235.0, 1234.9, 1235.1, 10, "under a minute old")


def test_angel_quote_is_parsed_and_sends_no_computer_details():
    traded = (NOW - timedelta(minutes=5)).astimezone(IST).strftime("%d-%b-%Y %H:%M:%S")

    def reply(q):
        assert q.headers["X-ClientPublicIP"] == "127.0.0.1" and q.headers["X-MACAddress"] == "00:00:00:00:00:00"
        return httpx.Response(200, json={"status": True, "data": {"fetched": [{"symbolToken": "2885", "ltp": 1235, "close": 1230, "exchTradeTime": traded, "tradeVolume": 5, "depth": {"buy": [{"price": 1234}], "sell": [{"price": 1236}]}}]}})
    q = providers.Angel("k", "t", f=Codes(), transport=httpx.MockTransport(reply)).quotes(["RELIANCE"])[0]
    assert (q.bid, q.ask, q.status) == (1234, 1236, "5 minutes old")


def test_an_expired_session_is_explained():
    b = providers.Angel("k", "t", f=Codes(), transport=httpx.MockTransport(lambda q: httpx.Response(403, text="no")))
    with pytest.raises(RuntimeError, match="sign in again"):
        b.quotes(["RELIANCE"])


def test_configuration(tmp_path):
    p = tmp_path / "provider.json"
    assert isinstance(providers.connect(p, f=object()), providers.Free)
    p.write_text('{"provider": "breeze", "app_key": "x"}')
    with pytest.raises(ValueError, match="secret_key, session"):
        providers.connect(p, f=object())
    p.write_text('{"provider": "angel", "api_key": "x", "auth_token": "y"}')
    assert isinstance(providers.connect(p, f=object()), providers.Angel)


def test_wrong_quotes_are_flagged():
    q = [providers.Quote(s, v, None, None, None, None, "t", "p", "last close") for s, v in (("A", 101.0), ("B", 5.0), ("C", 1.0))]
    r = providers.compare(q, pd.Series({"A": 100.0, "B": 100.0}))
    assert [x["suspect"] for x in r] == [False, True, True]

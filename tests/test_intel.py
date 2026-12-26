"""Asset research. Synthetic data only: no test touches the network."""
import io
import json
import re
import zipfile
from datetime import datetime, timedelta, timezone

import httpx
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from quantx import api, market
from quantx.intel import bonds, derivs, equity, funds, intraday, ipo, portfolio, report, world
from quantx.intel.assess import Assessment, ruling
from quantx.intel.sources import IST, SOURCES, Download, Fetcher, freshness, latest_session_file, stamp
from quantx.options import black_scholes
from quantx.scanner import MIN_T

NOW = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
dl = lambda x, source="quotes": Download(source, x if isinstance(x, bytes) else json.dumps(x).encode(), NOW)


# --- provenance and verdicts

def test_nothing_is_ever_called_live():
    ages = [timedelta(0), timedelta(minutes=30), timedelta(hours=5), timedelta(days=30), timedelta(days=900)]
    assert not {freshness(s, NOW - a, NOW) for s in SOURCES for a in ages} & {"live", "real-time"}
    assert freshness("quotes", NOW - timedelta(minutes=30), NOW) == "delayed"
    assert freshness("quotes", NOW - timedelta(hours=5), NOW) == "last close"
    assert freshness("quotes", NOW - timedelta(days=30), NOW) == "stale"


def test_a_failed_source_serves_the_old_copy_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr("quantx.intel.sources.time.sleep", lambda _: None)
    replies = [httpx.Response(200, content=b"first"), *[httpx.Response(503)] * 3]
    f = Fetcher(tmp_path, httpx.MockTransport(lambda _: replies.pop(0)))
    assert f.get("news", "https://x.test/a").error is None
    old = f.get("news", "https://x.test/a", hours=0)
    assert old.content == b"first" and "503" in old.error
    with pytest.raises(RuntimeError, match="404"):
        Fetcher(tmp_path, httpx.MockTransport(lambda _: httpx.Response(404))).get("news", "https://x.test/b")


def test_latest_file_looks_back_over_a_weekend(tmp_path):
    f = Fetcher(tmp_path, httpx.MockTransport(lambda q: httpx.Response(200, content=b"x") if "20261218" in str(q.url) else httpx.Response(404)))
    day, _ = latest_session_file(f, "nse_cash", "{day:%Y%m%d}.zip", datetime(2026, 12, 21, 9, tzinfo=IST))
    assert day.date().isoformat() == "2026-12-18"


@pytest.mark.parametrize("edge,score,blocks,action", [(0.01, MIN_T + 0.1, 50, "BUY"), (0.01, MIN_T - 0.1, 50, "NO-TRADE"), (-0.01, 9, 50, "NO-TRADE"),
                                                       (0.01, 9, 5, "NO-TRADE"), (0.01, float("nan"), 50, "NO-TRADE"), (None, None, 0, "NO-TRADE")])
def test_only_strong_long_tested_evidence_earns_a_buy(edge, score, blocks, action):
    assert ruling(edge, score, blocks)[0] == action


def test_stale_data_cancels_a_buy():
    old = stamp("quotes", datetime.now(timezone.utc) - timedelta(days=30))
    a = Assessment("x", "x", "x", "BUY", "x", stamps=[old])
    assert a.action == "NO-TRADE" and "stale" in a.against[0]


# --- quotes and news

def test_day_change_survives_blank_vendor_bars():
    days = pd.date_range(end="2026-12-23", periods=300, tz="UTC")
    close = list(np.linspace(80, 100, 300))
    close[-1] = close[-2] = None
    meta = {"regularMarketPrice": 101.0, "regularMarketTime": int(days[-1].timestamp()), "regularMarketChangePercent": 0.5, "symbol": "^X"}
    q = world.quote_row("X", dl({"chart": {"result": [{"meta": meta, "timestamp": [int(d.timestamp()) for d in days], "indicators": {"quote": [{"close": close}]}}]}}))
    assert q["day"] == pytest.approx(0.005)
    assert q["month"] == pytest.approx(101 / close[-31] - 1)
    assert q["year"] is None     # only 300 days are held, and that is not a year


def test_every_page_measures_a_year_from_the_same_close():
    """The dashboard counted 358 days and Market overview 252 sessions, so one index showed two yearly changes."""
    days = pd.bdate_range(end="2026-12-24", periods=520, name="date")
    close = pd.Series(np.linspace(80, 120, 520), days)
    want = close.iloc[-1] / close.loc["2025-12-24"] - 1
    assert market._index_row("X", close, 519)["year"] == pytest.approx(want)
    meta = {"regularMarketPrice": 120.0, "regularMarketTime": int((days[-1] + pd.Timedelta(hours=10)).timestamp()), "regularMarketChangePercent": 0.5, "symbol": "^X"}
    bars = {"meta": meta, "timestamp": [int((d + pd.Timedelta(hours=3, minutes=45)).timestamp()) for d in days], "indicators": {"quote": [{"close": list(close)}]}}
    assert world.quote_row("X", dl({"chart": {"result": [bars]}}))["year"] == pytest.approx(want)
    # A holiday on that date uses the close before it; a longer gap or a short history gives no figure.
    assert market.year_before(close.drop(pd.Timestamp("2025-12-24")), days[-1]) == close.loc["2025-12-23"]
    assert np.isnan(market.year_before(close.drop(close.loc["2025-12-10":"2025-12-24"].index), days[-1])) and np.isnan(market.year_before(close.iloc[-200:], days[-1]))


def test_headlines_are_plain_text_with_safe_links():
    x = """\n<rss><channel><item><title><![CDATA[<b>Rates</b> &amp; more]]></title><link>javascript:alert(1)</link><pubDate>23-Dec-2026 06:12:20</pubDate></item>
    <item><title>B</title><link>https://a.test/1</link><pubDate>Wed, 23 Dec 2026 15:40:00</pubDate></item><item><title>No date</title></item></channel></rss>"""
    a, b = world.parse_feed("RBI", "news", dl(x.encode(), "news"))
    assert a["title"] == "Rates & more" and a["link"] is None and b["link"] == "https://a.test/1"
    assert b["stamp"]["as_of"] == "2026-12-23T15:40+05:30"


# --- bonds

def test_bond_maths():
    dirty, accrued = bonds.price(0.07, 0.07, 10)
    assert dirty == pytest.approx(100) and accrued == pytest.approx(0)
    for years, dirty_quote in ((7.3, True), (7.3, False), (0.4, True)):
        full, acc = bonds.price(0.065, 0.08, years)
        assert bonds.ytm(full if dirty_quote else full - acc, 0.08, years, dirty_quote) == pytest.approx(0.065, abs=1e-9)
    up = bonds.price(0.0701, 0.07, 10)[0] / 100 - 1
    assert up * 1e4 == pytest.approx(-bonds.duration(0.07, 0.07, 10), rel=1e-3)


def test_bond_table_gives_ranges_and_ignores_tiny_trades():
    d = pd.DataFrame([("GS", "GOI LOAN   7.00% 2046", 100.0, 5e7), ("GS", "GOI LOAN 7.00% 2028", 100.0, 5e7), ("TB", "GOI TBILL 91D-24/03/27", 98.5, 5e7),
                      ("TB", "GOI TBILL 91D-25/03/27", 97.0, 2e5), ("EQ", "SHARE 7% 2030", 10.0, 1e9)], columns=["SctySrs", "FinInstrmNm", "ClsPric", "TtlTrfVal"])
    t = {r["name"]: r for r in bonds.table(d, datetime(2026, 12, 23, tzinfo=IST))}
    assert len(t) == 4
    long, short, bill, tiny = t["GOI LOAN 7.00% 2046"], t["GOI LOAN 7.00% 2028"], t["GOI TBILL 91D-24/03/27"], t["GOI TBILL 91D-25/03/27"]
    assert long["low"] <= 0.07 <= long["high"] and long["reliable"]
    assert short["high"] - short["low"] > bonds.MAX_WIDTH and not short["reliable"]     # the unknown month matters too much
    assert bill["low"] == bill["high"] == pytest.approx((100 / 98.5 - 1) * 365 / 90)
    assert not tiny["reliable"]
    names = {a.instrument for a in bonds.assess(list(t.values()), NOW, dl(b""), 0.06)}
    assert names == {long["name"], bill["name"]}


# --- options

def test_chain_recovers_the_volatility_that_made_the_prices():
    day, S, r, q, vol, T = datetime(2026, 12, 23, 15, 30, tzinfo=IST), 25_000.0, 0.06, 0.013, 0.15, 27 / 365
    rows = [("NIFTY", kind, "2027-01-19", float(k), float(black_scholes(S, k, T, r, vol, q, kind == "CE")), S, 100 + (k == 26000) * 900, 10)
            for k in range(22_000, 28_100, 100) for kind in ("CE", "PE")]
    fo = pd.DataFrame(rows, columns=["TckrSymb", "OptnTp", "XpryDt", "StrkPric", "ClsPric", "UndrlygPric", "OpnIntrst", "TtlTradgVol"])
    c = derivs.chain(fo, "NIFTY", day, r)
    assert c["atm_iv"] == pytest.approx(vol, abs=1e-4) and c["forward"] == pytest.approx(S * np.exp((r - q) * T), rel=1e-6)
    assert c["days"] == 27 and c["weekdays"] == 19 and c["most_calls"] == 26_000 and abs(c["skew"]) < 1e-3
    assert derivs.assess(c, 0.12, day, dl(b"", "nse_fo")).action == "NO-TRADE"
    assert derivs.chain(fo, "ABSENT", day, r) is None and derivs.chain(fo.assign(TtlTradgVol=0), "NIFTY", day, r) is None


# --- IPOs

def ipo_market():
    s = pd.bdate_range("2020-01-01", periods=600)
    bars, issues = [], []

    def add(sym, isin, start, px, offer, rename=None):
        issues.append((sym, sym, s[start], offer))
        for i, p in enumerate(px):
            bars.append((rename if rename and i > 100 else sym, isin, s[start + i], p, p))
    add("GOOD", "I1", 0, 110 * 1.001 ** np.arange(400), 100.0)
    add("SPLIT", "I2", 5, np.r_[np.full(50, 200.0), np.full(350, 20.0)], 100.0)       # ten-for-one, value unchanged
    add("GONE", "I3", 10, np.linspace(90, 10, 60), 100.0)                              # stops trading at 10
    add("NEWNAME", "I4", 15, np.full(400, 100.0), 100.0, rename="OTHER")
    add("RECENT", "I5", 500, np.full(50, 130.0), 100.0)
    b = pd.DataFrame(bars, columns=["symbol", "isin", "date", "open", "close"])
    return pd.DataFrame(issues, columns=["symbol", "company", "listed", "offer"]), b, s


def test_ipo_outcomes_handle_splits_failures_renames_and_young_issues():
    i, b, s = ipo_market()
    r = ipo.follow(i, b, s, pd.Series(100.0, s)).set_index("symbol")
    assert r.at["GOOD", "open_gain"] == pytest.approx(0.10) and r.at["GOOD", "year"] == pytest.approx(1.001 ** ipo.YEAR - 1)
    assert r.at["SPLIT", "year"] == pytest.approx(0)
    assert r.at["GONE", "stopped"] and r.at["GONE", "year"] == pytest.approx(10 / 90 - 1)
    assert not r.at["NEWNAME", "stopped"] and r.at["NEWNAME", "year"] == pytest.approx(0)
    assert r.at["RECENT", "year"] is None or np.isnan(r.at["RECENT", "year"])
    x = ipo.summary(r.reset_index())
    assert x["issues"] == 5 and x["year"]["n"] == 4 and x["stopped"] == 1


def test_ipo_verdicts():
    i, b, s = ipo_market()
    st = ipo.summary(ipo.follow(i, b, s, pd.Series(100.0, s)))
    issue = {"company": "A", "board": "Mainboard", "times": 3.0, "price": "Rs.1", "closes": "x", "stamp": stamp("nse_ipo", datetime.now(timezone.utc))}
    st["recent_close"]["median"], st["year_excess"]["median"] = 0.1, -0.05
    assert [a.action for a in ipo.assess(issue, st)] == ["WATCH", "NO-TRADE"]
    assert ipo.assess(issue | {"times": 0.4}, st)[0].action == "NO-TRADE"
    assert [a.action for a in ipo.assess(issue | {"board": "SME"}, st)] == ["NO-TRADE"]
    assert ipo.number("Rs.404 to RS. 1,425") == 1425 and ipo.number("-") is None


# --- intraday

def day_cube(days=300, stocks=6, seed=0, drift=0.0, vol=0.004):
    g = np.random.default_rng(seed)
    step = g.normal(drift, vol, (days, stocks, 7))
    c = 100 * np.exp(np.cumsum(step, axis=2))
    o = np.concatenate([np.full((days, stocks, 1), 100.0), c[:, :, :-1]], axis=2) * np.exp(g.normal(0, 0.0005, c.shape))
    return {"open": o, "high": np.maximum(o, c) * (1 + abs(g.normal(0, 0.001, c.shape))), "low": np.minimum(o, c) * (1 - abs(g.normal(0, 0.001, c.shape))), "close": c}


def slow(c, rule, d, j):
    """The same rules written as a plain loop over one stock-day."""
    O, H, L, C = (c[k][d, j] for k in ("open", "high", "low", "close"))
    long = rule.endswith("long")
    for k in range(1, 5):
        avg = np.mean([(H[i] + L[i] + C[i]) / 3 for i in range(k + 1)])
        if rule.startswith("Opening"):
            fire, stop, target = (C[k] > H[0], L[0], np.inf) if long else (C[k] < L[0], H[0], -np.inf)
        else:
            fire, stop, target = (C[k] / avg - 1 <= -0.015, C[k] * 0.985, avg) if long else (C[k] / avg - 1 >= 0.015, C[k] * 1.015, avg)
        buy = O[k + 1]
        if not fire or not (stop < buy < target if long else target < buy < stop):
            continue
        out = O[6]
        for m in range(k + 1, 6):
            if L[m] <= stop if long else H[m] >= stop:
                out = min(O[m], stop) if long else max(O[m], stop)
                break
            if H[m] >= target if long else L[m] <= target:
                out = target
                break
        return (out / buy - 1) * (1 if long else -1)
    return np.nan


@pytest.mark.parametrize("rule", intraday.RULES)
def test_intraday_rules_match_a_plain_loop(rule):
    c = day_cube(vol=0.008)
    fast = intraday.trades(c, rule)
    np.testing.assert_allclose(fast, [[slow(c, rule, d, j) for j in range(6)] for d in range(300)], rtol=1e-12)
    assert 20 < np.isfinite(fast).sum() < fast.size


@pytest.mark.parametrize("rule", intraday.RULES)
def test_intraday_decisions_ignore_the_future(rule):
    """The last decision is at the close of the fifth bar and fills at the sixth bar's open. Nothing after that
    may change which trades happen, though it must change what they earn."""
    c = day_cube(seed=1, vol=0.008)
    late = {k: v.copy() for k, v in c.items()}
    for k in ("high", "low", "close"):
        late[k][:, :, 5] *= 1.03
    for v in late.values():
        v[:, :, 6] *= 0.95
    a, b = intraday.trades(c, rule), intraday.trades(late, rule)
    np.testing.assert_array_equal(np.isfinite(a), np.isfinite(b))
    assert np.nanmax(np.abs(a - b)) > 0.005


def hourly(c, days):
    stampd = [d + pd.Timedelta(hours=9 + h, minutes=15) for d in days for h in range(7)]
    return {f"S{j}": pd.DataFrame({k: v[:, j].ravel() for k, v in c.items()}, pd.DatetimeIndex(stampd).tz_localize("Asia/Kolkata")) for j in range(c["open"].shape[1])}


def test_intraday_study_finds_a_planted_edge_and_rejects_noise():
    days = pd.bdate_range("2024-01-01", periods=300)
    frame = lambda x: pd.DataFrame(x, days, [f"S{j}" for j in range(6)])
    run = lambda drift: {r["name"]: r for r in intraday.study(hourly(day_cube(drift=drift), days), frame(True), frame(5e9), frame(0.015))["rules"]}
    noise, trend = run(0.0), run(0.003)
    assert {r["action"] for r in noise.values()} == {"NO-TRADE"}
    r = trend["Opening-range breakout, long"]
    assert r["action"] == "BUY" and r["net"] == pytest.approx(r["gross"] - r["cost"]) and 0.0005 < r["cost"] < 0.003
    out = frame(True)
    out.iloc[:, 0] = False
    assert intraday.study(hourly(day_cube(), days), out, frame(5e9), frame(0.015))["stocks"] == 5     # not in the index, not traded


# --- funds

def nav(rate=0.10, start="2012-01-02", seed=0, vol=0.005):
    d = pd.bdate_range(start, "2026-12-22")
    return pd.Series(100 * np.exp(np.cumsum(np.log(1 + rate) / 261 + np.random.default_rng(seed).normal(0, vol, len(d)))), d)


def test_fund_returns():
    s = nav(0.12, vol=0)
    m = funds.metrics(s, nav(0.08, vol=0))
    assert m["y5"] == pytest.approx(0.12, abs=0.002) and m["sip5"] == pytest.approx(0.12, abs=0.003) and m["beat_index"] == 1 and m["worst_fall"] == 0
    young = nav(start="2025-06-02")
    m = funds.metrics(young, nav())
    assert np.isnan(m["y3"]) and m["sip5"] is None and m["beat_index"] is None


def test_fund_list_reads_both_spellings_and_skips_noise():
    t = """Scheme Code;a;b;Scheme Name;Plan;Option;Net Asset Value;Date

Open Ended Schemes(Equity Scheme - Large Cap Fund)

Axis Mutual Fund

1;I;-;Axis Large;Direct Plan;Growth Option;31.6106;23-Dec-2026
Open Ended Schemes(Equity Schemes - Large Cap Fund)
2;I;-;New Large;Regular Plan;Growth Option;N.A.;23-Dec-2026"""
    x = funds.parse(t)
    assert list(x["category"]) == ["Large Cap Fund"] * 2 and x["nav"].tolist()[0] == 31.6106 and np.isnan(x["nav"].iloc[1])


def test_one_wrong_nav_is_dropped_but_a_lasting_jump_is_refused():
    make = lambda v: dl({"data": [{"date": d.strftime("%d-%m-%Y"), "nav": str(x)} for d, x in zip(pd.bdate_range("2024-01-01", periods=len(v)), v)][::-1]})
    assert funds.history(make([10, 10.1, 14.5, 10.2, 10.3])).tolist() == [10, 10.1, 10.2, 10.3]
    with pytest.raises(ValueError):
        funds.history(make([10, 10.1, 100, 101, 102]))


def test_persistence_sees_skill_and_not_luck():
    skilled = {k: nav(0.04 + 0.01 * k, seed=k, vol=0.001) for k in range(12)}
    lucky = {k: nav(0.10, seed=100 + k, vol=0.001) for k in range(12)}
    assert funds.persistence(skilled)["t"] > 3 and abs(funds.persistence(lucky)["t"]) < 3


# --- companies and holdings

def accounts(**change):
    a = pd.DataFrame({"OperatingRevenue": [100, 110, 121.0], "NetIncome": [10, 11, 12.1], "StockholdersEquity": [50, 60, 70.0], "TotalDebt": [20, 20, 35.0],
                      "FreeCashFlow": [9, 9, 9.0], "EBIT": [15, 16, 18.0], "InterestExpense": [2, 2, 3.0], "ShareIssued": [10, 10, 10.0]}, pd.to_datetime(["2024-03-31", "2025-03-31", "2026-03-31"]))
    for k, v in change.items():
        a[k] = v
    return a


def test_company_ratios_and_red_flags():
    r = equity.ratios(accounts(), 12.1, 1.0, "Power")
    assert r["pe"] == pytest.approx(10) and r["profit_growth"] == pytest.approx(0.10, abs=1e-3) and r["debt_equity"] == 0.5 and not equity.flags(r)
    assert equity.ratios(accounts(), 6.05, 2.0, "Power")["pe"] == pytest.approx(10)      # a one-for-one bonus since the accounts
    odd = equity.ratios(accounts(NetIncome=[10, 11, 90.0]), 12.1, 1.0, "Power")
    assert odd["pe"] is None and any("may not repeat" in f for f in equity.flags(odd))
    bad = equity.ratios(accounts(NetIncome=[-5, -4, -3.0], FreeCashFlow=[-9, -9, -9.0]), 12.1, 1.0, "Power")
    assert bad["pe"] is None and equity.severe(bad)
    assert equity.ratios(accounts(), 12.1, 1.0, equity.FINANCIAL)["debt_equity"] is None
    with pytest.raises(ValueError):
        equity.ratios(accounts().iloc[1:], 1, 1, "Power")


def test_foreign_currency_accounts_are_refused():
    x = {"timeseries": {"result": [{"meta": {"type": ["annualNetIncome"]}, "annualNetIncome": [{"asOfDate": "2026-03-31", "periodType": "12M", "currencyCode": "USD", "reportedValue": {"raw": 1}}]}]}}
    with pytest.raises(ValueError, match="USD"):
        equity.parse(dl(x))


def test_holdings_review(panel, tmp_path):
    f = tmp_path / "h.csv"
    assert portfolio.load(f) is None
    f.write_text("Symbol, Quantity, Average_Cost\ns00,90,100\nS01,10,100\nZZZ,5,10\n")
    r = portfolio.review(portfolio.load(f), panel, pd.Series({"S00": 110.0, "S01": 90.0}))
    assert r["unpriced"] == ["ZZZ"] and r["value"] == 10_800 and r["cost"] == 10_000
    assert r["assessments"][0].action == "WATCH" and r["risk"]["var95"] > 0
    for bad in ("symbol,quantity\nA,1\n", "symbol,quantity,average_cost\nA,-1,5\n", "symbol,quantity,average_cost\nA,1,5\nA,1,5\n", "symbol,quantity,average_cost\nA,x,5\n"):
        f.write_text(bad)
        with pytest.raises(ValueError):
            portfolio.load(f)


# --- the report

@pytest.fixture
def built(panel, tmp_path, monkeypatch):
    """Every outside source is down."""
    (tmp_path / "rates.csv").write_text("month,rate\n2026-11,5.9\n")
    monkeypatch.setattr(report, "DATA", tmp_path)
    monkeypatch.setattr(report, "DIR", tmp_path / "reports")
    monkeypatch.setattr(portfolio, "FILE", tmp_path / "none.csv")
    monkeypatch.setattr(portfolio.load, "__defaults__", (tmp_path / "none.csv",))
    monkeypatch.setattr(ipo.nse_archive, "DIR", tmp_path / "empty")
    monkeypatch.setattr(report.data, "load", lambda slug: panel)
    monkeypatch.setattr("quantx.intel.sources.time.sleep", lambda _: None)
    return report.build(Fetcher(tmp_path / "intel", httpx.MockTransport(lambda _: httpx.Response(503))), say=lambda _: None)


def test_report_survives_every_source_failing(built):
    assert {"intraday", "companies", "ipo", "options", "funds", "bonds"} <= set(built["errors"])
    assert len(built["sections"]["swing"]["assessments"]) == 4 and any("could not be updated" in a for a in built["alerts"])
    text = report.markdown(built)
    assert "Real orders: none" in text and not re.search(r"guarantee|sure profit", text, re.I)
    assert {c["live_orders"] for c in built["coverage"]} == {"No"}
    report.save(built)
    assert report.latest() == json.loads(json.dumps(built))


def test_report_endpoints(built, monkeypatch):
    client = TestClient(api.app, base_url="http://localhost", client=("127.0.0.1", 5000))
    assert client.get("/api/report").status_code == 503
    assert client.post("/api/report", json={}).status_code == 403
    monkeypatch.setattr(api.daily, "build", lambda say: built)
    assert client.post("/api/report", json={}, headers={"X-QuantX": "1"}).status_code == 200
    assert client.get("/api/report").json()["mode"].startswith("Research only")
    with api._building:
        assert client.post("/api/report", json={}, headers={"X-QuantX": "1"}).status_code == 409


def test_research_cannot_reach_the_order_path():
    from pathlib import Path
    code = "\n".join(p.read_text(encoding="utf-8") for p in Path(report.__file__).parent.glob("*.py"))
    assert not re.search(r"broker import|import broker|place_order|PaperDesk|\.kill\(|\.step\(", code)


def test_zip_reader():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("a.csv", "x,y\n1,2\n")
    assert bonds.read_zip(b.getvalue()).to_dict("records") == [{"x": 1, "y": 2}]

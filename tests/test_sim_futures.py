"""Real futures contracts: reading NSE's files, proving lots and adjustments, rolling and expiry. Every number is worked by hand."""
import io
import json
import zipfile

import httpx
import numpy as np
import pandas as pd
import pytest

from quantx import nse_futures
from quantx.costs import DELIVERY, FUTURES
from quantx.data import Panel
from quantx.sim import futures as F
from quantx.sim.account import FUTURE, Account, Margin
from quantx.sim.engine import Config, Instrument, Modelled, simulate
from quantx.sim.orders import Target
from tests.test_sim_engine import Script, paisa, tiny

FREE = dict(share_costs=DELIVERY.scaled(0), future_costs=FUTURES.scaled(0))
OLD = """INSTRUMENT,SYMBOL,EXPIRY_DT,STRIKE_PR,OPTION_TYP,OPEN,HIGH,LOW,CLOSE,SETTLE_PR,CONTRACTS,VAL_INLAKH,OPEN_INT,CHG_IN_OI,TIMESTAMP,
FUTSTK,ACC,26-Jul-2024,0,XX,2600,2650,2590,2640,2641.5,10,79.2,3000,300,04-JUL-2024,
FUTIVX,INDIAVIX,26-Jul-2024,0,XX,12,13,11,12,12,1,1.2,100,0,04-JUL-2024,
OPTSTK,ACC,26-Jul-2024,2600,CE,20,25,15,22,22,5,1,300,0,04-JUL-2024,
"""
NEW = """TradDt,FinInstrmTp,TckrSymb,XpryDt,FininstrmActlXpryDt,OpnPric,HghPric,LwPric,ClsPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,NewBrdLotQty
2024-07-04,STF,ACC,2024-07-26,2024-07-26,2600,2650,2590,2640,2635,2641.5,3000,300,10,7920000,300
2024-07-04,STO,ACC,2024-07-26,2024-07-26,20,25,15,22,2635,22,300,0,5,100000,300
"""
DAY = pd.Timestamp("2024-07-04")


def test_both_published_formats_mean_the_same():
    (a,), n = nse_futures.parse(OLD, DAY)
    (b,), m = nse_futures.parse(NEW, DAY)
    assert (n, m) == (3, 2)                    # options and volatility futures are counted and dropped
    for k in ("open", "high", "low", "close", "settle", "contracts", "value", "oi", "oi_change"):
        assert float(a[k]) == float(b[k]), k
    assert a["expiry"] == b["expiry"] == "2024-07-26" and a["kind"] == b["kind"] == "stock"
    assert "lot" not in a and b["lot"] == "300"            # not published before, so not claimed


def test_a_file_for_another_day_is_refused():
    with pytest.raises(ValueError, match="dated 2024-07-04"):
        nse_futures.parse(NEW, pd.Timestamp("2024-07-05"))
    with pytest.raises(ValueError, match="no futures"):
        nse_futures.parse("\n".join(x for x in OLD.splitlines() if "FUT" not in x), DAY)


def test_download_resumes_and_records_what_it_got(tmp_path, monkeypatch):
    monkeypatch.setattr(nse_futures, "DIR", tmp_path)
    monkeypatch.setattr(nse_futures.time, "sleep", lambda s: None)
    calls, broken = [], [True]

    def answer(request):
        calls.append(str(request.url))
        if "04JUL2024" in calls[-1]:
            if broken[0]:
                return httpx.Response(503)
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("a.csv", OLD)
            return httpx.Response(200, content=buf.getvalue())
        return httpx.Response(404)
    real = httpx.Client
    monkeypatch.setattr(nse_futures.httpx, "Client", lambda **k: real(transport=httpx.MockTransport(answer)))
    days = pd.DatetimeIndex([DAY, "2024-07-09"])
    got = nse_futures.fetch(days)
    assert "503" in got["2024-07-04"]["error"] and got["2024-07-09"]["error"] == "not published"
    assert not list((tmp_path / "daily").iterdir())        # a gap stays a gap
    broken[0] = False
    got = nse_futures.fetch(days)
    assert got["2024-07-04"]["futures"] == 1 and got["2024-07-04"]["rows"] == 3
    before = len(calls)
    nse_futures.fetch(pd.DatetimeIndex([DAY]))
    assert len(calls) == before
    assert set(json.loads((tmp_path / "manifest.json").read_text())) == {"2024-07-04", "2024-07-09"}


# --- what the files prove

def rows(symbol, expiry, days, settle, lot, lots_open, change=None, quoted=True, contracts=20):
    """One contract's rows. `lot` and `lots_open` per day; prices range 1% around the settlement price."""
    n = len(days)
    lot, held = np.broadcast_to(lot, n), np.broadcast_to(lots_open, n) * np.broadcast_to(lot, n)
    s = np.array(settle, float)
    q = np.broadcast_to(quoted, n)
    return pd.DataFrame({"kind": "stock", "symbol": symbol, "expiry": expiry, "open": s * q, "high": s * 1.005 * q, "low": s * 0.995 * q, "close": s, "settle": s,
                         "contracts": contracts, "value": np.round(s * lot * contracts, -3), "oi": held,
                         "oi_change": np.diff(held, prepend=held[0]) if change is None else change, "date": days})


D = [str(d.date()) for d in pd.bdate_range("2020-01-01", periods=8)]


def test_lot_size_is_proven_or_left_unknown():
    b = F.build(rows("AAA", "2020-01-30", D, [100] * 8, 700, [3, 5, 4, 7, 8, 9, 11, 13]))
    assert (b["proven"] == 700).all() and (b["factor"] == 1).all()
    # Open interest that is always an even number of lots of 700 fits 700 and, at another price range, nothing else.
    unknown = F.build(rows("AAA", "2020-01-30", D, [100] * 8, 700, [3, 5, 4, 7, 8, 9, 11, 13], quoted=False))
    assert unknown["proven"].isna().all()
    # Lots of 1000 with 10% daily ranges and open interest in thousands: 1000 fits, and so would no other multiple.
    wide = rows("AAA", "2020-01-30", D, [100] * 8, 100, [6, 6, 6, 6, 6, 6, 6, 6]).assign(high=110.0, low=90.0)
    assert wide.pipe(F.build)["proven"].eq(100).all()
    twice = rows("AAA", "2020-01-30", D, [100] * 8, 100, [990] * 8).assign(high=110.0, low=90.0)      # 99,000 divides by 99, 100 and 110 alike
    assert twice.pipe(F.build)["proven"].isna().all()


def test_two_thirds_of_a_fit_is_no_fit():
    x = rows("AAA", "2020-01-30", D, [100] * 8, 700, [3, 5, 4, 7, 8, 9, 11, 13])
    x.loc[[1, 4], "value"] *= 1.02           # two of eight days say something else
    assert F.build(x)["proven"].isna().all()


@pytest.mark.parametrize("restated", [True, False])
def test_a_split_is_found_whichever_way_nse_writes_the_change(restated):
    price, lot = [1000, 1010, 990, 1000, 500, 505, 495, 500], np.array([300] * 4 + [600] * 4)
    parts = []
    for e, held in (("2020-01-30", [3, 5, 4, 7, 8, 9, 11, 13]), ("2020-02-27", [1, 1, 2, 3, 3, 5, 4, 5])):
        oi = np.array(held) * lot
        ch = np.diff(oi, prepend=oi[0])
        if restated:
            ch[4] = oi[4] - oi[3] * 2
        parts.append(rows("AAA", e, D, price, lot, held, change=ch))
    b = F.build(pd.concat(parts))
    for _, x in b.groupby("id"):
        assert x["factor"].tolist() == [1, 1, 1, 1, 2, 1, 1, 1]
        assert x["proven"].tolist() == [300] * 4 + [600] * 4


def test_a_smaller_lot_without_a_price_move_multiplies_nothing():
    b = F.build(rows("AAA", "2020-01-30", D, [1000] * 8, [600] * 4 + [300] * 4, [3, 5, 4, 7, 14, 15, 17, 19]))
    assert (b["factor"] == 1).all() and b["proven"].tolist() == [600] * 4 + [300] * 4


def test_a_crash_is_not_a_split():
    b = F.build(rows("AAA", "2020-01-30", D, [1000] * 4 + [500] * 4, 600, [3, 5, 4, 7, 14, 15, 17, 19]))
    assert (b["factor"] == 1).all() and (b["proven"] == 600).all()
    # A new lot twice the size on a day the price fell by 30%: the two do not belong together.
    b = F.build(rows("AAA", "2020-01-30", D, [1000] * 4 + [700] * 4, [300] * 4 + [600] * 4, [6, 10, 8, 14, 7, 9, 11, 13]))
    assert (b["factor"] == 1).all() and b["proven"].tolist() == [300] * 4 + [600] * 4


def test_open_interest_off_across_the_market_is_not_an_adjustment():
    parts = []
    for s in "ABCDEF":
        for e in ("2020-01-30", "2020-02-27"):
            x = rows(s, e, D, [100, 100, 100, 100, 95, 95, 95, 95], 700, [20] * 8)
            x.loc[4, "oi_change"] = 14000 - 14700          # as if positions had been multiplied by 1.05
            parts.append(x)
    b = F.build(pd.concat(parts))
    assert (b["factor"] == 1).all() and not F.changes(b)["event"].any()


def test_an_adjustment_of_unknown_size_rules_the_contract_out():
    x = rows("AAA", "2020-01-30", D, [1000] * 4 + [500] * 4, [300] * 4 + [600] * 4, [3, 5, 4, 7, 8, 9, 11, 13])
    x.loc[2, "oi"] = 901                      # the first lot cannot be proven any more
    b = F.build(x)
    assert b["factor"].isna().sum() == 1 and b["proven"].isna().all()


def test_a_moved_expiry_is_one_contract_only_if_positions_carry_over():
    old = rows("AAA", "2020-01-30", D[:4], [100] * 4, 700, [3, 5, 4, 7])
    new = rows("AAA", "2020-01-28", D[4:], [100] * 4, 700, [8, 9, 11, 13], change=[700, 700, 1400, 1400])
    b = F.build(pd.concat([old, new]))
    assert b["id"].unique().tolist() == ["AAA 2020-01-28"] and b["expiry"].tolist() == ["2020-01-30"] * 4 + ["2020-01-28"] * 4
    new["oi_change"] = [0, 700, 1400, 1400]
    assert F.build(pd.concat([old, new]))["id"].nunique() == 2


def test_a_contract_goes_on_through_a_change_of_ticker():
    a = rows("MOTHERSUMI", "2020-01-30", D[:4], [100] * 4, 700, [3, 5, 4, 7])
    b = rows("MOTHERSON", "2020-01-30", D[4:], [100] * 4, 700, [8, 9, 11, 13])
    t = F.build(pd.concat([a, b]))
    assert t["id"].unique().tolist() == ["MOTHERSON 2020-01-30"] and t["listed"].nunique() == 2 and (t["proven"] == 700).all()


# --- margin, worked by hand

def test_margin_rate():
    d = pd.bdate_range("2020-01-01", periods=200)
    calm = pd.Series(100 * np.exp(0.001 * (np.arange(200) % 2)), d)
    wild = pd.Series(100 * np.exp(0.03 * (np.arange(200) % 2)), d)
    m = F.margin_rates(pd.DataFrame({"calm": calm, "wild": wild}))
    assert m["calm"].iloc[-1] == pytest.approx(0.142 + 0.035)                                     # the floor
    assert m["wild"].iloc[-1] == pytest.approx((np.exp(6 * 0.03) - 1) * np.sqrt(2) + 0.035)       # 31.4%
    assert m["calm"].iloc[:50].isna().all()
    later = F.margin_rates(pd.DataFrame({"wild": wild.iloc[:150]}))
    assert later["wild"].iloc[-1] == m["wild"].iloc[149]          # nothing from after the day


def test_margin_differs_by_contract():
    a = Account(1_000_000, Margin())
    a.trade("t", "A", FUTURE, 1000, 100.0, 0.0)
    a.trade("t", "B", FUTURE, -1000, 200.0, 0.0)
    a.rates = {"A": 0.2, "B": 0.5}
    assert a.collateral == paisa(20_000 + 100_000) and a.available == paisa(880_000)
    assert a.earn("t", 0.01) == paisa(10_000)
    assert a.earn("t", 0.01, on_margin=False) == paisa((1_010_000 - 120_000) * 0.01)


def test_adjusted_payout_costs_a_futures_holder_nothing():
    a = Account(1_000_000, Margin(future=0.2))
    a.trade("t", "A", FUTURE, 1000, 100.0, 0.0)
    a.payout("t", "A", 10.0)
    a.mark({"A": 90.0})
    a.settle("t")
    assert a.equity == paisa(1_000_000) and a.realised == paisa(0)
    a.check()


def test_only_large_payouts_the_market_expected_to_be_adjusted_count():
    d = pd.DatetimeIndex(D[:4])
    from quantx.sim.traded import Traded
    close = pd.DataFrame({"BIG": [100, 100, 90, 90], "PLAIN": [100, 100, 90, 90], "SMALL": [100, 100, 99, 99]}, d, dtype=float)
    pay = pd.DataFrame({"BIG": [0, 0, 10, 0], "PLAIN": [0, 0, 10, 0], "SMALL": [0, 0, 1, 0]}, d, dtype=float)
    fut = {"BIG": [100.4, 100.3, 90.2, 90], "PLAIN": [90.5, 90.3, 90.2, 90], "SMALL": [100.4, 100.3, 99, 99]}
    t = F.build(pd.concat([rows(s, "2020-01-30", D[:4], x, 700, [3, 5, 4, 7]) for s, x in fut.items()]))
    got = F.adjusted_payouts(t, Traded(close, close, close, close, close, close * 0 + 1, pay))
    t.loc[(t["share"] == "BIG") & (t["date"] == D[2]), "factor"] = 1.1          # a rights issue: positions were multiplied
    assert not F.adjusted_payouts(t, Traded(close, close, close, close, close, close * 0 + 1, pay)).to_numpy().any()
    assert got["BIG"].tolist() == [0, 0, 10, 0] and not got[["PLAIN", "SMALL"]].to_numpy().any()


# --- the loop

def test_expiry_closes_at_settlement_and_charges_delivery():
    p = tiny({"F": [100, 100, 104, 90]}, {"F": [100, 102, 105, 90]})
    f = {"F": Instrument(FUTURE, 50, "2025-01-08")}
    r = simulate(p, Script({0: [("F", 100)], 1: [("F", 50)], 2: [("F", 50)]}), Config(capital=100_000, share_costs=DELIVERY, future_costs=FUTURES.scaled(0), margin=Margin(future=0.2)), instruments=f)
    # Buy 100 at 100 and 50 at 104; settled for good at 105 on the 8th: 500 + 50 = 550, less delivery charges on a sale of 15,750.
    fee = float(DELIVERY.fees(150 * 105.0, False))
    assert fee > 30 and r.account.equity == paisa(100_000 + 550 - fee)
    assert not r.account.positions and [e.data["price"] for e in r.log.of("EXPIRED")] == [105.0]
    assert "the contract has expired" in [e.data["reason"] for e in r.log.of("ORDER_REJECTED")]      # the order of the 8th
    r.account.check()


def test_a_waiting_order_dies_with_its_contract():
    p = tiny({"F": [100, np.nan, 100]}, {"F": [100, 102, 105]})
    r = simulate(p, Script({0: [("F", 50)]}), Config(capital=100_000, keep=5, margin=Margin(future=0.2), **FREE), instruments={"F": Instrument(FUTURE, 50, "2025-01-07")})
    assert not r.fills and [e.data["reason"] for e in r.log.of("ORDER_CANCELLED")] == ["the contract has expired"]


def test_lots_and_margin_rates_change_by_the_day():
    p = tiny({"F": [100] * 5}, {"F": [100] * 5})
    lots = pd.DataFrame({"F": [50, 50, 25, 25, 25]}, p.dates)
    rates = pd.DataFrame({"F": [0.2, 0.2, 0.9, 0.9, 0.9]}, p.dates)
    r = simulate(p, Script({0: [("F", 25)], 1: [("F", 100)], 2: [("F", 25)], 3: [("F", 25)]}), Config(capital=12_000, **FREE), instruments={"F": Instrument(FUTURE, 50)}, lots=lots, margins=rates)
    assert [(f.time[8:10], f.qty) for f in r.fills] == [("08", 100), ("09", 25)]            # 25 is no lot on day 0
    # On the 8th margin becomes 90%: 100 units need 9,000 of 12,000 and one more lot of 25 fits, a second does not.
    assert r.account.collateral == paisa(125 * 100 * 0.9)


def test_part_fills_are_whole_lots():
    p = tiny({"F": [100] * 8}, {"F": [100] * 8})
    lots = pd.DataFrame({"F": [300] * 8}, p.dates)
    r = simulate(p, Script({5: [("F", 60_000)]}), Config(capital=1e8, keep=3, margin=Margin(future=0.2), **FREE), instruments={"F": Instrument(FUTURE, 300)},
                 lots=lots, fills=Modelled(p, FUTURES.scaled(0), participation=0.05, lots=lots))
    assert r.fills[0].qty == 49_800                      # 5% of a million is 50,000, or 166 lots


def test_repeated_prices_of_an_untraded_contract_are_not_offered():
    t = rows("AAA", "2025-02-25", [str(d.date()) for d in pd.bdate_range("2025-01-06", periods=9)], [100] * 9, 100, [3, 5, 4, 7, 8, 9, 11, 13, 14])
    t.loc[4, ["contracts", "value"]] = 0           # the old open, high and low are still printed
    d = pd.DatetimeIndex(pd.to_datetime(t["date"]))
    px = pd.DataFrame({"AAA": 100.0}, d)
    p = Panel(px, px, px, px, px, px, px.notna(), pd.Series({"AAA": "s"}), pd.DataFrame({"^NSEI": 100.0}, d), cash=pd.Series(0.0, d))
    c = F.Contracts(F.build(t), p, ["AAA"])
    assert [c.pick("AAA", x) is None for x in t["date"]] == [False] * 4 + [True] + [False] * 4
    m = c.market(["AAA 2025-02-25"])["traded"]
    assert m.open.isna().sum().item() == 1 and np.isnan(m.high.iloc[4, 0]) and np.isnan(m.low.iloc[4, 0]) and m.close.iloc[4, 0] == 100


# --- rolling

def market(near, far, quoted_far=True, roll=2):
    """One share with two contracts over nine sessions; the first expires on the seventh."""
    d = pd.bdate_range("2025-01-06", periods=9, name="date")
    days = [str(x.date()) for x in d]
    held = [3, 5, 4, 7, 8, 9, 11, 13, 14]
    t = F.build(pd.concat([rows("AAA", days[6], days[:7], near[:7], 100, held[:7], contracts=2000),
                           rows("AAA", "2025-02-25", days, far, 100, held, quoted=quoted_far, contracts=2000)]))
    px = pd.DataFrame({"AAA": np.array(near, float)}, d)
    p = Panel(px, px, px, px, px * 0 + 1e6, px * 1e6, px.notna(), pd.Series({"AAA": "s"}), pd.DataFrame({"^NSEI": 100.0}, d), cash=pd.Series(0.0, d))
    return p, F.Contracts(t, p, ["AAA"], roll=roll), days


def go(p, c, weight, capital=100_000):
    w = pd.DataFrame(np.nan, p.dates, ["AAA"])
    w.iloc[0] = weight
    m = c.market(sorted(c.share))
    book = F.Book(w, c)
    r = simulate(m["panel"], book, Config(capital=capital, margin=Margin(future=0.2), **FREE), instruments=m["instruments"], traded=m["traded"], lots=m["lots"])
    return r, book


def test_a_roll_is_a_sale_and_a_purchase_at_two_real_prices():
    near, far = [100, 101, 102, 103, 104, 105, 106, 0, 0], [110, 111, 112, 113, 114, 115, 116, 117, 118]
    p, c, days = market(near, far)
    r, book = go(p, c, 0.5)
    old, new = f"AAA {days[6]}", "AAA 2025-02-25"
    # Day 4 is a Friday with two weekdays to the 14th: that evening the roll is decided, and done on Monday the 13th.
    assert [(f.time[:10], f.symbol, f.qty, f.price) for f in r.fills] == [
        (days[1], old, 500, 101.0), (days[5], old, -500, 105.0), (days[5], new, 500, 115.0)]
    assert r.account.equity == paisa(100_000 + 500 * (105 - 101) + 500 * (118 - 115))         # the gap of 10 is nobody's gain
    assert book.rolled == {old}
    can = F.usable(c, p)["AAA"]
    assert can.tolist() == [True] * 9


def test_no_roll_into_a_contract_nobody_quoted():
    p, c, days = market([100] * 9, [110] * 9, quoted_far=False)
    assert c.pick("AAA", days[0]) == (f"AAA {days[6]}", 100) and c.pick("AAA", days[4]) is None and c.pick("AAA", "2025-03-03") is None
    r, book = go(p, c, -0.5)
    assert {f.symbol for f in r.fills} == {f"AAA {days[6]}"} and r.log.of("EXPIRED")
    assert not r.account.positions and book.missed and "no next contract" in book.missed[0][2]


def test_a_position_smaller_than_half_a_lot_is_not_taken():
    p, c, _ = market([100] * 9, [110] * 9)
    r, book = go(p, c, 0.04)
    assert not r.fills and "one lot" in book.missed[0][2]


def test_the_book_knows_only_the_label_of_the_day():
    """An expiry that is later brought forward is seen as first labelled until NSE relabels it."""
    d = pd.bdate_range("2025-01-06", periods=8, name="date")
    days = [str(x.date()) for x in d]
    old = rows("AAA", "2025-01-23", days[:4], [100] * 4, 100, [3, 5, 4, 7])
    new = rows("AAA", "2025-01-21", days[4:], [100] * 4, 100, [8, 9, 11, 13], change=[100, 100, 200, 200])
    px = pd.DataFrame({"AAA": 100.0}, d)
    p = Panel(px, px, px, px, px, px, px.notna(), pd.Series({"AAA": "s"}), pd.DataFrame({"^NSEI": 100.0}, d), cash=pd.Series(0.0, d))
    c = F.Contracts(F.build(pd.concat([old, new])), p, ["AAA"])
    cid = "AAA 2025-01-21"
    assert c.ends(cid, days[3]) == F.sessions_left(days[3], "2025-01-23") and c.ends(cid, days[4]) == F.sessions_left(days[4], "2025-01-21")


def test_a_split_carries_a_held_future_and_its_lot():
    d = pd.bdate_range("2025-01-06", periods=8, name="date")
    days = [str(x.date()) for x in d]
    price, lot = [1000, 1000, 1000, 1000, 500, 500, 500, 510], np.array([100] * 4 + [200] * 4)
    t = F.build(pd.concat([rows("AAA", e, days, price, lot, [3, 5, 4, 7, 8, 9, 11, 13], contracts=2000) for e in ("2025-02-25", "2025-03-25")]))
    px = pd.DataFrame({"AAA": np.array(price, float)}, d)
    p = Panel(px, px, px, px, px * 0 + 1e6, px * 1e6, px.notna(), pd.Series({"AAA": "s"}), pd.DataFrame({"^NSEI": 100.0}, d), cash=pd.Series(0.0, d))
    r, _ = go(p, F.Contracts(t, p, ["AAA"]), 0.5, capital=1_000_000)
    assert r.account.positions["AAA 2025-02-25"].qty == 1000 and r.account.equity == paisa(1_010_000)

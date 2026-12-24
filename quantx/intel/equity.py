"""Long-term company screen from the last four annual accounts.

It cannot be backtested: the source gives today's version of past accounts, not what was known then. So no result
here goes above WATCH, whatever the numbers look like.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.parse import quote

import numpy as np
import pandas as pd

from .. import DATA, nse_archive
from ..data import ADJUSTMENTS
from .assess import Assessment
from .sources import YAHOO, Fetcher, stamp

FIELDS = ["OperatingRevenue", "NetIncome", "StockholdersEquity", "TotalDebt", "FreeCashFlow", "EBIT", "InterestExpense", "ShareIssued"]
MIN_PEERS = 5      # a rank among fewer companies says nothing
FINANCIAL = "Financial Services"     # debt and cash flow mean something else for lenders


def parse(d) -> pd.DataFrame:
    """Year-end x field. Amounts in any currency other than rupees are refused rather than mixed with rupee prices."""
    out = {}
    for r in d.json()["timeseries"]["result"]:
        kind = r["meta"]["type"][0]
        for x in r.get(kind) or []:
            if x and x["periodType"] == "12M":
                if x.get("currencyCode") not in (None, "INR") and not kind.endswith("ShareIssued"):
                    raise ValueError(f"accounts are in {x['currencyCode']}, not rupees")
                out.setdefault(pd.Timestamp(x["asOfDate"]), {})[kind.removeprefix("annual")] = float(x["reportedValue"]["raw"])
    return pd.DataFrame(out).T.reindex(columns=FIELDS).sort_index()


def share_change(symbol: str, year_end: pd.Timestamp) -> float:
    """Splits and bonuses since the accounts: today's vendor prices are adjusted for them, NSE's old files are not."""
    v = pd.read_csv(DATA / f"{symbol}.csv", index_col=0, parse_dates=True)["close"].loc[:year_end]
    if v.empty:
        return 1.0
    p = nse_archive.DIR / f"{v.index[-1]:%Y-%m-%d}.csv.gz"
    if not p.exists():
        return 1.0
    o = nse_archive._read(p)
    o = o.loc[(o["symbol"] == symbol) & (o["series"] == "EQ"), "close"]
    k = float(o.iloc[0]) / float(v.iloc[-1]) if len(o) else 1.0
    return k if abs(k - 1) > 0.1 else 1.0


def ratios(a: pd.DataFrame, price: float, split: float, sector: str) -> dict:
    a = a.dropna(subset=["NetIncome", "StockholdersEquity"])
    if len(a) < 3:
        raise ValueError("fewer than three years of accounts")
    x, first, n = a.iloc[-1], a.iloc[0], (a.index[-1] - a.index[0]).days / 365.25
    cagr = lambda c: (x[c] / first[c]) ** (1 / n) - 1 if first[c] > 0 and x[c] > 0 else None
    cap = x["ShareIssued"] * split * price
    lender = sector == FINANCIAL
    ok = lambda v: float(v) if v is not None and np.isfinite(v) else None
    one_off = not lender and x["NetIncome"] > max(x["EBIT"], 0)
    return {"year_end": str(a.index[-1].date()), "years": len(a), "revenue_growth": ok(cagr("OperatingRevenue")), "profit_growth": ok(cagr("NetIncome")),
            "roe": ok(x["NetIncome"] / x["StockholdersEquity"]) if x["StockholdersEquity"] > 0 else None,
            "margin": ok(x["NetIncome"] / x["OperatingRevenue"]) if x["OperatingRevenue"] > 0 else None,
            "debt_equity": None if lender or x["StockholdersEquity"] <= 0 else ok(x["TotalDebt"] / x["StockholdersEquity"]),
            "cash_conversion": None if lender or a["NetIncome"].sum() <= 0 else ok(a["FreeCashFlow"].sum() / a["NetIncome"].sum()),
            "interest_cover": None if lender or not x["InterestExpense"] > 0 else ok(x["EBIT"] / x["InterestExpense"]),
            "pe": ok(cap / x["NetIncome"]) if x["NetIncome"] > 0 and not one_off else None, "pb": ok(cap / x["StockholdersEquity"]) if x["StockholdersEquity"] > 0 else None,
            "loss_years": int((a["NetIncome"] <= 0).sum()), "one_off": bool(one_off)}


def flags(r: dict) -> list[str]:
    out = []
    if r["loss_years"]:
        out.append(f"Lost money in {r['loss_years']} of the last {r['years']} years.")
    if (r["debt_equity"] or 0) > 2:
        out.append(f"Debt is {r['debt_equity']:.1f} times shareholders' funds, which may include a lending arm.")
    if r["interest_cover"] is not None and r["interest_cover"] < 2:
        out.append(f"Operating profit covers interest only {r['interest_cover']:.1f} times.")
    if r["cash_conversion"] is not None and r["cash_conversion"] < 0.25:
        out.append("Spent more cash than it earned over these years." if r["cash_conversion"] < 0 else f"Only {r['cash_conversion']:.0%} of profit over these years became free cash.")
    if r["one_off"]:
        out.append("Latest profit is larger than operating profit, so it includes gains that may not repeat. No earnings multiple is shown.")
    if r["profit_growth"] is not None and r["profit_growth"] < 0:
        out.append(f"Profit shrank {-r['profit_growth']:.0%} a year.")
    return out


def severe(r: dict) -> bool:
    """Trouble plain enough for AVOID; every other flag is a question to look into."""
    return r["loss_years"] >= 2 or (r["interest_cover"] is not None and r["interest_cover"] < 1.5)


def run(f: Fetcher, panel) -> dict:
    names = [s for s in panel.symbols if panel.member[s].iloc[-1]]
    params = {"type": ",".join("annual" + x for x in FIELDS), "period1": 1400000000, "period2": 1900000000}
    skipped = []

    def one(s):
        try:
            d = f.get("fundamentals", f"{YAHOO}ws/fundamentals-timeseries/v1/finance/timeseries/{quote(s)}.NS", hours=24 * 7, symbol=s + ".NS", **params)
            a = parse(d)
            if any(gap is None and pd.Timestamp(day) > a.index[-1] for day, gap in ADJUSTMENTS.get(s, [])):
                raise ValueError("a business was demerged after these accounts")
            px = pd.read_csv(DATA / f"{s}.csv", index_col=0, parse_dates=True)["close"].dropna()
            r = ratios(a, float(px.iloc[-1]), share_change(s, a.index[-1]), panel.sector[s])
            return {"symbol": s, "sector": panel.sector[s], "price": float(px.iloc[-1]), **r, "flags": flags(r), "fetched": d}
        except (RuntimeError, ValueError, KeyError, IndexError) as e:
            skipped.append({"symbol": s, "why": str(e)})
    with ThreadPoolExecutor(4) as pool:
        rows = [r for r in pool.map(one, names) if r]
    if not rows:
        raise RuntimeError("no company accounts could be read")
    # Rank against the same sector, because a normal margin or price multiple differs between industries.
    t = pd.DataFrame(rows)
    rank = lambda c, up=True: t[c].astype(float).groupby(t["sector"]).rank(pct=True, ascending=up)
    t["quality"] = pd.concat([rank("roe"), rank("profit_growth"), rank("cash_conversion"), rank("debt_equity", False)], axis=1).mean(axis=1)
    t["value"] = pd.concat([rank("pe", False), rank("pb", False)], axis=1).mean(axis=1)
    few = t.groupby("sector")["symbol"].transform("size") < MIN_PEERS
    t.loc[few, ["quality", "value"]] = np.nan
    t["rank"] = (t["quality"] + t["value"]) / 2
    for r, q, v, k in zip(rows, t["quality"], t["value"], t["rank"]):
        r |= {"quality": q, "value": v, "rank": k, "peers": int((t["sector"] == r["sector"]).sum())}
    rows.sort(key=lambda r: (bool(r["flags"]), -(r["rank"] if np.isfinite(r["rank"]) else 0)))
    return {"companies": rows, "skipped": skipped}


def assess(r: dict, one_year: float | None) -> Assessment:
    st = stamp("fundamentals", datetime.fromisoformat(r["year_end"]), r["fetched"])
    pc = lambda v: "not available" if v is None else f"{v:.0%}"
    return Assessment(
        "Long-term shares", r["symbol"], "Several years", "AVOID" if severe(r) else "WATCH",
        f"{r['sector']}. Return on equity {pc(r['roe'])}, profit growth a year {pc(r['profit_growth'])}, " + (f"price {r['pe']:.0f} times earnings." if r["pe"] else "no earnings multiple."),
        support=[f"Ranks above {r['quality']:.0%} of its {r['peers']} sector peers here on quality and {r['value']:.0%} on price."] if np.isfinite(r["rank"]) else [],
        against=r["flags"] + ["Management, governance, competition and industry outlook have not been assessed."],
        scenarios={} if one_year is None else {"Past year, price": one_year},
        uncertainty="A screen, not a valuation. It has not been shown to predict returns.", costs="Delivery costs about 0.25% for a round trip.",
        entry_exit="None proposed.", invalid_if="New accounts change the figures.", stamps=[st])

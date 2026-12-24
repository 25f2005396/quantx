"""IPO record and current issues.

The record covers every mainboard issue on NSE's own list with a listing day in the stored price files, including
companies that later collapsed or stopped trading. Returns to the offer price assume shares were allotted. In
popular issues most applicants get none, so the average applicant did worse than the average issue.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import numpy as np
import pandas as pd

from .. import nse_archive
from .assess import Assessment
from .sources import DIR, IST, Fetcher, stamp

API = "https://www.nseindia.com/api/"
YEAR = 247      # sessions


def number(text) -> float | None:
    """Last number in a price such as 'Rs.404 to Rs.425' or 'Rs. 1,265'."""
    got = re.findall(r"\d[\d,]*\.?\d*", str(text or ""))
    return float(got[-1].replace(",", "")) if got else None


def past(raw: list[dict]) -> pd.DataFrame:
    d = pd.DataFrame(raw)
    d = d[d["securityType"] == "Equity"].copy()
    d["listed"] = pd.to_datetime(d["listingDate"], format="%d-%b-%Y", errors="coerce")
    d["offer"] = d["issuePrice"].map(number)
    d["symbol"] = d["symbol"].str.strip()
    return d.dropna(subset=["listed", "offer"])[["symbol", "company", "listed", "offer"]].drop_duplicates(["symbol", "listed"]).reset_index(drop=True)


def follow(issues: pd.DataFrame, bars: pd.DataFrame, sessions: pd.DatetimeIndex, index: pd.Series) -> pd.DataFrame:
    """Outcome of each issue. bars: symbol, isin, date, open, close (unadjusted), for these companies.

    A company is followed by ticker and by the ISIN it listed with, so a later rename is not mistaken for a failure.
    NSE's prices are unadjusted, so an overnight jump beyond what the exchange's price bands allow is treated as a
    split or bonus and removed. One that stops trading within the year is valued at its last price."""
    out = []
    by_symbol, by_isin = dict(tuple(bars.groupby("symbol"))), dict(tuple(bars.groupby("isin")))
    index = index.reindex(sessions).ffill()
    for r in issues.itertuples():
        first = by_symbol.get(r.symbol)
        if first is None or not (first["date"] == r.listed).any():
            continue
        isin = first.loc[first["date"] == r.listed, "isin"].iloc[0]
        x = pd.concat([first, by_isin[isin]]).drop_duplicates("date").set_index("date").sort_index().loc[r.listed:]
        at = sessions.get_loc(r.listed)
        row = {"symbol": r.symbol, "company": r.company, "listed": r.listed, "offer": r.offer,
               "open_gain": x["open"].iloc[0] / r.offer - 1, "close_gain": x["close"].iloc[0] / r.offer - 1, "year": None, "year_excess": None, "stopped": False}
        if at + YEAR < len(sessions):
            end = sessions[at + YEAR]
            w = x.loc[:end]
            gap = (w["open"] / w["close"].shift()).fillna(1.0)
            split = gap.where((gap < 0.72) | (gap > 1.4), 1.0).prod()
            row["year"] = w["close"].iloc[-1] / split / w["close"].iloc[0] - 1
            row["year_excess"] = row["year"] - (index[end] / index[r.listed] - 1)
            row["stopped"] = bool((sessions[at:at + YEAR + 1] > w.index[-1]).sum() > 20)
        out.append(row)
    return pd.DataFrame(out)


def load_bars(issues: pd.DataFrame) -> tuple[pd.DataFrame, pd.DatetimeIndex]:
    """One pass over the stored daily files, keeping only these companies."""
    files = sorted(nse_archive.DIR.glob("*.csv.gz"))
    want = set(issues["symbol"])
    days = set(issues["listed"].dt.strftime("%Y-%m-%d"))
    isins: set[str] = set()
    for p in files:
        if p.name[:10] in days:
            d = nse_archive._read(p)
            isins |= set(d.loc[d["symbol"].isin(want), "isin"].dropna())

    def one(p):
        d = nse_archive._read(p)
        return (p.name[:10], d.loc[d["symbol"].isin(want) | d["isin"].isin(isins), ["symbol", "isin", "date", "open", "close"]]) if len(d) else None
    with ThreadPoolExecutor(4) as pool:
        got = [x for x in pool.map(one, files) if x]
    return pd.concat([x[1] for x in got], ignore_index=True), pd.DatetimeIndex([x[0] for x in got])


def summary(r: pd.DataFrame) -> dict:
    def stats(x):
        x = x.dropna().astype(float)
        return {"n": len(x), "mean": x.mean(), "median": x.median(), "positive": (x > 0).mean(), "worst_tenth": x.quantile(0.1), "best_tenth": x.quantile(0.9)} if len(x) else {"n": 0}
    recent = r[r["listed"] > r["listed"].max() - pd.Timedelta(days=365)]
    return {"issues": len(r), "first": str(r["listed"].min().date()), "last": str(r["listed"].max().date()),
            "listing_open": stats(r["open_gain"]), "listing_close": stats(r["close_gain"]), "recent_close": stats(recent["close_gain"]),
            "year": stats(r["year"]), "year_excess": stats(r["year_excess"]), "stopped": int(r["stopped"].sum()),
            "by_year": [{"year": int(y), "issues": len(g), "median_listing": g["close_gain"].median(), "positive": (g["close_gain"] > 0).mean(),
                         "median_year_excess": g["year_excess"].dropna().astype(float).median() if g["year_excess"].notna().any() else None}
                        for y, g in r.groupby(r["listed"].dt.year)]}


def study(f: Fetcher, index: pd.Series) -> dict:
    d = f.get("nse_ipo", API + "public-past-issues", hours=20)
    files = sorted(nse_archive.DIR.glob("*.csv.gz"))
    if not files:
        raise RuntimeError("No stored NSE price files. Run: python -m quantx fetch")
    issues = past(d.json())
    first, last = pd.Timestamp(files[0].name[:10]), pd.Timestamp(files[-1].name[:10])
    issues = issues[issues["listed"].between(first, last)]
    cache = DIR / "ipo_study.json"
    key = f"v1 {last.date()} {len(issues)}"
    if cache.exists() and (old := json.loads(cache.read_text()))["key"] == key:
        return old["study"]
    r = follow(issues, *load_bars(issues), index)
    s = summary(r) | {"on_list": len(issues)}
    s = json.loads(json.dumps(s, default=float).replace("NaN", "null"))
    cache.write_text(json.dumps({"key": key, "study": s}))
    return s


def current(f: Fetcher) -> list[dict]:
    """Open and announced issues. `times` is the total bid as a multiple of shares offered, across exchanges."""
    out = []
    for path, state in (("ipo-current-issue", "Open"), ("all-upcoming-issues?category=ipo", "Upcoming")):
        d = f.get("nse_ipo", API + path, hours=1)
        for i in d.json():
            sme = i.get("series") in ("SME", "SM", "ST") or i.get("segment") == "SME"
            times = i.get("noOfTotalMeantcons") or i.get("noOfTime")
            out.append({"company": i["companyName"], "symbol": i["symbol"], "state": state, "board": "SME" if sme else "Mainboard",
                        "price": i["issuePrice"], "opens": i["issueStartDate"], "closes": i["issueEndDate"], "type": i.get("issueType"),
                        "times": float(times) if times and state == "Open" else None, "stamp": stamp("nse_ipo", d.fetched_at, d)})
    return out


def assess(i: dict, s: dict) -> list[Assessment]:
    """Separate verdicts for listing gains and for holding on. Past issues set the odds; nothing here has read the prospectus."""
    unread = "The prospectus, accounts, promoters and valuation have not been assessed. Read the RHP before applying."
    if i["board"] == "SME":
        return [Assessment("IPO", i["company"], "Listing and beyond", "NO-TRADE", "SME issue: this study has no outcome record for SME listings.",
                           against=[unread, "SME shares trade in large lots with few buyers."], uncertainty="Unmeasured.", stamps=[i["stamp"]])]
    c, y = s["recent_close"], s["year_excess"]
    demand = [] if i["times"] is None else [f"Bids so far: {i['times']:.2f} times the shares offered."]
    weak = i["times"] is not None and i["times"] < 1
    listing = Assessment(
        "IPO", i["company"], "Listing day", "WATCH" if c["median"] > 0 and not weak else "NO-TRADE",
        f"Over the past year {c['positive']:.0%} of {c['n']} mainboard issues closed their first day above the offer price; the median gain was {c['median']:+.1%}.",
        support=demand if not weak else [], against=(["Not fully subscribed yet."] + demand if weak else []) + ["Popular issues allot shares to few applicants; weak ones allot to everyone.", unread],
        scenarios={"Worst tenth": c["worst_tenth"], "Median": c["median"], "Best tenth": c["best_tenth"]},
        uncertainty="These are results for all recent issues, not a forecast for this one.", costs="Selling costs about 0.1% plus Rs 15; short-term gains tax is extra.",
        entry_exit=f"Offer {i['price']}, closes {i['closes']}.", invalid_if="Bids stay below the shares offered, or the market falls sharply before listing.", stamps=[i["stamp"]])
    hold = Assessment(
        "IPO", i["company"], "One year from listing", "NO-TRADE" if y["median"] <= 0 else "WATCH",
        f"Bought at the first day's close, the median issue returned {y['median']:+.1%} against the NIFTY 50 over the next year; {y['positive']:.0%} beat it.",
        against=[unread], scenarios={"Worst tenth, against NIFTY": y["worst_tenth"], "Median, against NIFTY": y["median"], "Best tenth, against NIFTY": y["best_tenth"]},
        uncertainty=f"From {y['n']} issues. A few large winners pull the average to {y['mean']:+.1%}.", entry_exit="Applies to buying after listing, not to allotted shares.",
        invalid_if="Company research, which has not been done, shows this issue differs from the typical one.", stamps=[i["stamp"]])
    return [listing, hold]

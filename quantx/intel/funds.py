"""Mutual funds: direct growth plans compared inside their own category.

AMFI's list holds only funds that still exist. Weak funds are often merged away, so category averages look better
than what investors received, and the persistence test below is flattered in the same direction.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import numpy as np
import pandas as pd
from scipy.optimize import brentq

from .assess import Assessment
from .sources import Fetcher, stamp

NAVALL = "https://portal.amfiindia.com/spages/NAVAll.txt"
HISTORY = "https://api.mfapi.in/mf/"
CATEGORIES = ["Large Cap Fund", "Flexi Cap Fund", "Mid Cap Fund", "Small Cap Fund"]
INDEX_FUND = 120716    # UTI Nifty 50 Index Fund, direct growth: what an investor could have bought instead


def parse(text: str) -> pd.DataFrame:
    """AMFI's list, one row per plan. Category headings come in an old and a new spelling; both are read."""
    out, category = [], ""
    for line in text.splitlines():
        if m := re.match(r"^\w[\w ]*Schemes\((.*)\)\s*$", line):
            category = m[1].split(" - ", 1)[-1].strip()
        elif line.count(";") == 7 and line[0].isdigit():
            code, _, _, name, plan, option, nav, day = (x.strip() for x in line.split(";"))
            out.append((int(code), name, plan, option, category, pd.to_numeric(nav, errors="coerce"), pd.to_datetime(day, format="%d-%b-%Y", errors="coerce")))
    return pd.DataFrame(out, columns=["code", "name", "plan", "option", "category", "nav", "date"])


def history(d) -> pd.Series:
    x = d.json()["data"]
    s = pd.Series([float(i["nav"]) for i in x], pd.to_datetime([i["date"] for i in x], format="%d-%m-%Y")).sort_index()
    s = s[(s > 0) & ~s.index.duplicated()]
    up, back = s / s.shift(), s / s.shift(-1)
    s = s[~(((up > 1.25) & (back > 1.25)) | ((up < 0.8) & (back < 0.8)))]     # one wrong day that reverses at once
    if (s.pct_change().abs() > 0.25).any():
        raise ValueError("a one-day jump over 25%, so the history is not comparable")
    return s


def at(s: pd.Series, day: pd.Timestamp) -> float:
    """NAV on a day, or the last one in the ten days before it."""
    x = s.loc[day - pd.Timedelta(days=10):day]
    return float(x.iloc[-1]) if len(x) else float("nan")


def growth(s: pd.Series, end: pd.Timestamp, years: int) -> float:
    return (at(s, end) / at(s, end - pd.DateOffset(years=years))) ** (1 / years) - 1


def sip(s: pd.Series, years: int = 5) -> float | None:
    """Annual return on equal monthly payments: the rate at which they grow to the final value."""
    end = s.index[-1]
    days = [end - pd.DateOffset(months=m) for m in range(12 * years, 0, -1)]
    nav = np.array([at(s, d) for d in days])
    if not np.isfinite(nav).all():
        return None
    value, t = (1 / nav).sum() * s.iloc[-1], np.array([(end - d).days / 365.25 for d in days])
    return float(brentq(lambda r: ((1 + r) ** t).sum() - value, -0.9, 5))


def metrics(s: pd.Series, bench: pd.Series) -> dict:
    end = s.index[-1]
    months = pd.date_range(s.index[0] + pd.DateOffset(years=3), end, freq="ME")
    roll = pd.Series({m: growth(s, m, 3) - growth(bench, m, 3) for m in months}).dropna()
    w = s.loc[end - pd.DateOffset(years=5):]
    return {"y1": growth(s, end, 1), "y3": growth(s, end, 3), "y5": growth(s, end, 5), "sip5": sip(s),
            "worst_fall": float((w / w.cummax() - 1).min()), "beat_index": float((roll > 0).mean()) if len(roll) >= 60 else None, "windows": len(roll)}


def persistence(navs: dict[int, pd.Series]) -> dict:
    """Did funds in the top quarter over three years beat the category's middle fund in the next year?
    One comparison per calendar year, so the years do not overlap."""
    end = max(s.index[-1] for s in navs.values())
    rows = []
    for back in range(1, 11):
        day = end - pd.DateOffset(years=back)
        past = pd.Series({k: growth(s, day, 3) for k, s in navs.items()}).dropna()
        nxt = pd.Series({k: growth(s, day + pd.DateOffset(years=1), 1) for k, s in navs.items()}).reindex(past.index).dropna()
        past = past[nxt.index]
        if len(past) >= 8:
            top = past.nlargest(max(2, len(past) // 4)).index
            rows.append({"year": int(day.year + 1), "funds": len(past), "gain": float(nxt[top].mean() - nxt.median())})
    g = np.array([r["gain"] for r in rows])
    return {"years": rows, "mean": float(g.mean()) if len(g) else None, "won": int((g > 0).sum()),
            "t": float(g.mean() / g.std(ddof=1) * np.sqrt(len(g))) if len(g) > 2 and g.std() > 0 else None}


def run(f: Fetcher, categories=CATEGORIES) -> dict:
    d = f.get("amfi", NAVALL, hours=12)
    allf = parse(d.text)
    live = allf[allf["date"] > allf["date"].max() - pd.Timedelta(days=10)]
    pick = live[live["category"].isin(categories) & live["plan"].str.contains("Direct", case=False) & live["option"].str.contains("Growth", case=False)]
    pick = pick.drop_duplicates(["name"])
    bench = history(f.get("nav_history", f"{HISTORY}{INDEX_FUND}", hours=20))
    skipped = []

    def one(code):
        try:
            return code, history(f.get("nav_history", f"{HISTORY}{code}", hours=20))
        except (RuntimeError, ValueError, KeyError) as e:
            skipped.append({"code": int(code), "why": str(e)})
            return code, None
    with ThreadPoolExecutor(4) as pool:
        navs = {k: s for k, s in pool.map(one, pick["code"]) if s is not None and len(s) > 250}
    out = {"stamp": stamp("amfi", allf["date"].max().to_pydatetime(), d), "schemes": len(allf), "skipped": skipped, "categories": []}
    for c in categories:
        mine = pick[pick["category"] == c].set_index("code")
        group = {k: navs[k] for k in mine.index if k in navs}
        rows = [{"code": int(k), "name": mine.at[k, "name"], "since": str(s.index[0].date()), **metrics(s, bench)} for k, s in group.items()]
        rows.sort(key=lambda r: -(r["beat_index"] if r["beat_index"] is not None else -1))
        out["categories"].append({"name": c, "funds": rows, "persistence": persistence(group)})
    out["index_fund"] = {"name": "UTI Nifty 50 Index Fund, direct growth", **metrics(bench, bench)}
    return out


def assess(r: dict) -> list[Assessment]:
    out = []
    for c in r["categories"]:
        old = [x for x in c["funds"] if x["beat_index"] is not None]
        p = c["persistence"]
        if not old or p["mean"] is None:
            continue
        share = float(np.mean([x["beat_index"] for x in old]))
        lasting = p["mean"] > 0 and (p["t"] or 0) >= 3      # four categories are tested, on at most ten years each
        y5 = [x["y5"] for x in old if np.isfinite(x["y5"])]
        out.append(Assessment(
            "Mutual funds", c["name"], "Five years or more", "WATCH",
            f"The average fund beat the Nifty 50 index fund in {share:.0%} of three-year periods, before allowing for funds that closed.",
            support=[f"{len(old)} funds with enough history."] + (["Past leaders have tended to stay ahead."] if lasting else []),
            against=([] if lasting else [f"Picking last period's leaders has not reliably worked: they led the middle fund by {p['mean'] * 100:+.1f} points the next year, ahead in {p['won']} of {len(p['years'])} years. That is too few years to prove or rule out skill."])
            + ([] if c["name"].startswith("Large") else ["This category holds riskier shares than the Nifty 50, so beating it is partly payment for risk."]),
            scenarios={"Weakest fund, 5 years a year": min(y5), "Middle fund, 5 years a year": float(np.median(y5)), "Best fund, 5 years a year": max(y5)} if y5 else {},
            uncertainty="Closed and merged funds are missing from the source, which flatters every figure here.",
            costs="NAVs are after the fund's expenses. Exit load and tax are extra; expense ratios and holdings are not in the source.",
            entry_exit="No fund is singled out.", invalid_if="The money is needed within five years.", stamps=[r["stamp"]]))
    return out

"""Brings the stored panel up to the latest session in memory, using NSE's official files, and checks prices across
sources. The stored research data is never changed, so past results stay reproducible."""
from __future__ import annotations

import io
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime

import numpy as np
import pandas as pd

from .. import DATA
from ..data import Panel
from ..nse_archive import INDEX_NAMES
from .bonds import read_zip
from .sources import IST, NSE, Fetcher

CASH_FILE = "cm/BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
INDEX_FILE = "indices/ind_close_all_{day:%d%m%Y}.csv"
BSE = "https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{day:%Y%m%d}_F_0000.CSV"
MOST_DAYS = 10


def session_file(f: Fetcher, day: pd.Timestamp) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    """Official share and index closes for one day, or None if the exchange published nothing."""
    try:
        cash = read_zip(f.get("nse_cash", NSE + CASH_FILE.format(day=day), hours=24 * 365).content)
        ix = pd.read_csv(io.BytesIO(f.get("nse_cash", NSE + INDEX_FILE.format(day=day), hours=24 * 365).content))
    except RuntimeError:
        return None
    cash = cash[cash["SctySrs"].isin(["EQ", "BE", "BZ"])].drop_duplicates("TckrSymb").set_index("TckrSymb")
    return cash, ix.set_index(ix["Index Name"].str.strip())


def official_index(f: Fetcher, day: pd.Timestamp) -> pd.DataFrame | None:
    try:
        ix = pd.read_csv(io.BytesIO(f.get("nse_cash", NSE + INDEX_FILE.format(day=day), hours=24 * 365).content))
    except RuntimeError:
        return None
    return ix.set_index(ix["Index Name"].str.strip().str.lower())


def repair_index(p: Panel, f: Fetcher) -> tuple[Panel, list[dict]]:
    """A second check on `fetch`, which corrects stored index closes. Every value equal to the day before, and the
    last five sessions, are checked against NSE's index file and corrected in memory. A repeat that cannot be checked
    is listed, not hidden."""
    index, fixed = p.index.copy(), []
    same = index.pct_change().eq(0)
    days = sorted(set(index.index[same.any(axis=1)]) | set(index.index[-5:]))
    with ThreadPoolExecutor(4) as pool:
        files = dict(zip(days, pool.map(lambda d: official_index(f, d), days)))
    for day, ix in files.items():
        for s in index:
            true = None if ix is None or INDEX_NAMES[s].lower() not in ix.index else float(ix.at[INDEX_NAMES[s].lower(), "Closing Index Value"])
            old = float(index.at[day, s])
            if true is None and same.at[day, s] or true is not None and abs(true / old - 1) > 1e-4:
                fixed.append({"date": str(day.date()), "index": INDEX_NAMES[s], "stored": old, "official": true})
                if true is not None:
                    index.at[day, s] = true
    return replace(p, index=index), fixed


def share_change(subject: str) -> float:
    """How many shares one becomes, from NSE's wording of a split, consolidation or bonus; 1 for anything else."""
    k = 1.0
    if m := re.search(r"bonus\D*(\d+)\s*:\s*(\d+)", subject, re.I):
        k *= 1 + int(m[1]) / int(m[2])
    if m := re.search(r"(?:split|sub-?division|consolidation).*?from\s*r[se]\.?\s*([\d.]+).*?to\s*r[se]\.?\s*([\d.]+)", subject, re.I):
        k *= float(m[1]) / float(m[2])
    return k


def dividend(subject: str) -> float:
    return sum(float(x) for x in re.findall(r"dividend\D*?r[se]\.?\s*(\d+(?:\.\d+)?)", subject, re.I))


def actions(f: Fetcher, first: pd.Timestamp, last: pd.Timestamp) -> dict[tuple, tuple[float, float]]:
    """Official (share change, dividend) by ex-date and symbol."""
    rows = f.get("nse_filings", "https://www.nseindia.com/api/corporates-corporateActions", hours=6, index="equities", from_date=f"{first:%d-%m-%Y}", to_date=f"{last:%d-%m-%Y}").json()
    out = {}
    for x in {(r["exDate"], r["symbol"], r["subject"]) for r in rows if r["series"] == "EQ"}:     # NSE repeats some rows
        key = (pd.Timestamp(datetime.strptime(x[0], "%d-%b-%Y")), x[1])
        k, d = out.get(key, (1.0, 0.0))
        out[key] = (k * share_change(x[2]), d + dividend(x[2]))
    return out


def extend(p: Panel, f: Fetcher, raw_close: pd.Series, today: datetime | None = None) -> tuple[Panel, list[str]]:
    """Add sessions after the stored data. raw_close: last stored unadjusted closes. A share whose official previous
    close cannot be reconciled with what is held, using NSE's own list of splits and bonuses, gets no new bar rather
    than a wrong one. NSE does not adjust its previous close on the ex-date, so matching that alone is not enough."""
    today = today or datetime.now(IST)
    notes, last = [], p.dates[-1]
    days = [d for d in pd.bdate_range(last + pd.Timedelta(days=1), pd.Timestamp(today.date()))]
    if len(days) > MOST_DAYS:
        return p, [f"Stored prices are {len(days)} sessions old. Run: python -m quantx fetch"]
    held, scale = raw_close.astype(float).copy(), (p.close.ffill().iloc[-1] / raw_close).reindex(p.symbols)
    if not days:
        return p, notes
    known = actions(f, days[0], days[-1])      # without this list no bar can be trusted, so a failure stops here
    for day in days:
        got = session_file(f, day)
        if got is None:
            continue
        cash, ix = got
        c = cash.reindex(p.symbols)
        change = pd.Series([known.get((day, s), (1.0, 0.0))[0] for s in p.symbols], p.symbols)
        paid = pd.Series([known.get((day, s), (1.0, 0.0))[1] for s in p.symbols], p.symbols)
        # Stored prices must already be on today's share count, and an unexplained jump is refused.
        same = ((c["PrvsClsgPric"].astype(float) / change / held.reindex(p.symbols) - 1).abs() < 0.005) & ((c["ClsPric"].astype(float) / held.reindex(p.symbols) - 1).abs() < 0.25)
        scale = scale * (1 + (paid / held.reindex(p.symbols)).fillna(0))       # stored prices include dividends
        odd = [s for s in p.symbols if p.member[s].iloc[-1] and np.isfinite(c.at[s, "ClsPric"]) and not same[s]]
        if odd:
            notes.append(f"{day.date()}: no bar added for {', '.join(odd)}, because the price cannot be reconciled with the last stored one.")
        k = scale.where(same)
        row = lambda col, by: (c[col].astype(float) * by).to_frame(day).T
        add = {"open": row("OpnPric", k), "high": row("HghPric", k), "low": row("LwPric", k), "close": row("ClsPric", k),
               "volume": row("TtlTradgVol", same.where(same)), "turnover": row("TtlTrfVal", same.where(same))}
        level = pd.DataFrame({s: [float(ix.at[n, "Closing Index Value"]) if n in ix.index else p.index[s].iloc[-1]] for s, n in INDEX_NAMES.items() if s in p.index}, [day])
        gap = (day - p.dates[-1]).days
        rate = p.cash.iloc[-1] / max((p.dates[-1] - p.dates[-2]).days, 1)
        p = replace(p, **{n: pd.concat([getattr(p, n), v.astype(float)]) for n, v in add.items()},
                    member=pd.concat([p.member, p.member.iloc[[-1]].set_axis([day])]), index=pd.concat([p.index, level]),
                    cash=pd.concat([p.cash, pd.Series([rate * gap], [day])]))
        held.update(c["ClsPric"].astype(float).where(same).dropna())
    return p, notes


def stored_closes(symbols: list[str]) -> pd.Series:
    out = {}
    for s in symbols:
        f = DATA / f"{s}.csv"
        if f.exists():
            out[s] = float(pd.read_csv(f, index_col=0)["close"].dropna().iloc[-1])
    return pd.Series(out)


def holidays(f: Fetcher) -> set[pd.Timestamp]:
    d = f.get("nse_filings", "https://www.nseindia.com/api/holiday-master", hours=24 * 7, type="trading").json()
    return {pd.Timestamp(datetime.strptime(x["tradingDate"], "%d-%b-%Y")) for x in d["CM"]}


def next_session(day: pd.Timestamp, shut: set[pd.Timestamp]) -> pd.Timestamp:
    day += pd.Timedelta(days=1)
    while day.weekday() > 4 or day in shut:
        day += pd.Timedelta(days=1)
    return day


def bar_problems(b: pd.DataFrame, sessions: pd.DatetimeIndex) -> dict:
    """Faults in one instrument's daily bars (date index; open, high, low, close, volume). `sessions` is when the
    exchange was open while the instrument was listed."""
    x = b[~b.index.duplicated()]
    c = x["close"]
    jump = (c / c.shift() - 1).abs()
    v = x["volume"]
    return {"duplicates": int(b.index.duplicated().sum()), "out_of_order": int(not b.index.is_monotonic_increasing),
            "missing": int(len(sessions.difference(x.index[c.notna()]))), "not_a_session": int(len(x.index.difference(sessions))),
            "impossible": int(((x["high"] < x[["open", "close", "low"]].max(axis=1) * (1 - 1e-6)) | (x["low"] > x[["open", "close"]].min(axis=1) * (1 + 1e-6)) | (c <= 0)).sum()),
            "large_moves": int((jump > 0.2).sum()), "volume_spikes": int((v > 20 * v.rolling(60, min_periods=20).median().shift()).sum()), "no_volume": int((v == 0).sum())}


def verify(p: Panel, f: Fetcher, extended_from: pd.Timestamp) -> dict:
    """Compare the latest closes with BSE, which is a separate exchange and file, and check the last year of bars."""
    day = p.dates[-1]
    live = [s for s in p.symbols if p.member[s].iloc[-1]]
    cash = session_file(f, day)
    if cash is None:
        raise RuntimeError(f"no official file for {day.date()}")
    nse = cash[0].reindex(live)
    bse = pd.read_csv(io.BytesIO(f.get("nse_cash", BSE.format(day=day), hours=24 * 365).content)).drop_duplicates("ISIN").set_index("ISIN")
    other = nse["ISIN"].map(bse["ClsPric"].astype(float))
    gap = nse["ClsPric"].astype(float) / other - 1
    rows = [{"symbol": s, "nse": float(nse.at[s, "ClsPric"]), "bse": float(other[s]), "gap": float(gap[s])} for s in gap.index[gap.abs() > 0.01]]
    year = p.dates[-ANNUAL:]
    faults = {}
    for s in live:
        b = pd.DataFrame({n: getattr(p, n)[s] for n in ("open", "high", "low", "close", "volume")}).loc[year].dropna(subset=["close"])
        if len(b):
            bad = {k: v for k, v in bar_problems(b, year[year >= b.index[0]]).items() if v}
            if bad:
                faults[s] = bad
    return {"date": str(day.date()), "compared": int(gap.notna().sum()), "median_gap": float(gap.abs().median()), "disagree": rows, "no_second_source": [s for s in live if not np.isfinite(gap[s])],
            "faults": [{"symbol": s, **v} for s, v in faults.items()], "checked": len(live), "added_sessions": int((p.dates > extended_from).sum())}


ANNUAL = 247

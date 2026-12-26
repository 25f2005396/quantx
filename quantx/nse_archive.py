"""Official end-of-day prices from NSE's bhavcopy files, one per session covering the whole market.

Used for two things: prices of stocks the main vendor has dropped, and an independent check on the
vendor's prices for everything else. A trimmed copy of each session is kept, so an interrupted
download resumes and a newly needed symbol costs no new requests. Prices here are unadjusted.
"""
from __future__ import annotations

import csv
import gzip
import io
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import httpx
import pandas as pd

from . import DATA
from .universe import RENAMED

DIR = DATA / "bhavcopy"
BASE = "https://nsearchives.nseindia.com/content/"
NEW_FORMAT = pd.Timestamp("2024-07-08")
COLUMNS = ["symbol", "series", "isin", "open", "high", "low", "close", "prev_close", "volume"]
OLD = ["SYMBOL", "SERIES", "ISIN", "OPEN", "HIGH", "LOW", "CLOSE", "PREVCLOSE", "TOTTRDQTY"]
NEW = ["TckrSymb", "SctySrs", "ISIN", "OpnPric", "HghPric", "LwPric", "ClsPric", "PrvsClsgPric", "TtlTradgVol"]
SERIES = {"EQ", "BE", "BZ"}   # normal, trade-to-trade, and trade-to-trade for non-compliant companies


def _url(day: pd.Timestamp) -> str:
    if day >= NEW_FORMAT:
        return f"{BASE}cm/BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
    m = day.strftime("%b").upper()
    return f"{BASE}historical/EQUITIES/{day.year}/{m}/cm{day:%d}{m}{day.year}bhav.csv.zip"


def _download(http: httpx.Client, day: pd.Timestamp) -> bool:
    fields = NEW if day >= NEW_FORMAT else OLD
    for attempt in range(4):
        try:
            r = http.get(_url(day))
            rows = []
            if r.status_code == 200:
                with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                    text = z.read(z.namelist()[0]).decode()
                rows = [[x[f].strip() for f in fields] for x in csv.DictReader(io.StringIO(text)) if x[fields[1]].strip() in SERIES]
            settled = pd.Timestamp.now() - day > pd.Timedelta(days=7)   # a recent file may just be late
            if rows or (r.status_code == 404 and settled):   # recorded as a day the exchange was shut
                tmp = DIR / f"{day:%Y-%m-%d}.tmp"
                with gzip.open(tmp, "wt", newline="") as f:
                    csv.writer(f).writerows([COLUMNS] + rows)
                tmp.replace(DIR / f"{day:%Y-%m-%d}.csv.gz")
                return True
        except (httpx.TransportError, zipfile.BadZipFile):
            pass
        time.sleep(2 ** attempt)
    return False


def fetch(sessions: pd.DatetimeIndex, workers: int = 4) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    have = {f.name[:10] for f in DIR.glob("*.csv.gz")}
    todo = [d for d in sessions if str(d.date()) not in have]
    failed = 0
    with httpx.Client(headers={"User-Agent": "Mozilla/5.0"}, timeout=30) as http, ThreadPoolExecutor(workers) as pool:
        for n, ok in enumerate(pool.map(lambda d: _download(http, d), todo), 1):
            failed += not ok
            if n % 200 == 0:
                print(f"  NSE archive: {n}/{len(todo)} sessions", flush=True)
    if failed:
        raise RuntimeError(f"{failed} NSE sessions could not be downloaded; run fetch again to resume")


INDEX_FILE = DATA / "nse_index_closes.csv"
INDEX_NAMES = {"^NSEI": "Nifty 50", "^CNX200": "Nifty 200", "^NSEBANK": "Nifty Bank", "^CNXIT": "Nifty IT", "^INDIAVIX": "India VIX"}


def index_day(text: str) -> dict:
    """Official closes of our indices from one day's file: vendor symbol -> close."""
    rows = {x["Index Name"].strip().lower(): x["Closing Index Value"] for x in csv.DictReader(io.StringIO(text))}
    return {k: float(rows[n.lower()]) for k, n in INDEX_NAMES.items() if rows.get(n.lower(), "-").strip() not in ("", "-")}


def index_closes(sessions: pd.DatetimeIndex, workers: int = 4) -> pd.DataFrame:
    """Date x index official closes. Downloaded once per session and kept; an interrupted run resumes."""
    have = pd.read_csv(INDEX_FILE, index_col=0, parse_dates=True) if INDEX_FILE.exists() else pd.DataFrame(columns=list(INDEX_NAMES), dtype=float)
    todo = [d for d in sessions if d not in have.index]
    with httpx.Client(headers={"User-Agent": "Mozilla/5.0"}, timeout=30) as http, ThreadPoolExecutor(workers) as pool:
        def one(day):
            for attempt in range(4):
                try:
                    r = http.get(f"{BASE}indices/ind_close_all_{day:%d%m%Y}.csv")
                    if r.status_code == 200:
                        return index_day(r.content.decode("utf-8-sig", "replace"))
                    if r.status_code == 404:
                        return {}
                except httpx.TransportError:
                    pass
                time.sleep(2 ** attempt)
            return None
        for i in range(0, len(todo), 200):
            batch = todo[i:i + 200]
            got = {d: x for d, x in zip(batch, pool.map(one, batch)) if x}      # a missing file is asked for again next time
            if got:
                have = pd.concat([have, pd.DataFrame.from_dict(got, orient="index").reindex(columns=list(INDEX_NAMES))]).sort_index()
                tmp = INDEX_FILE.with_suffix(".tmp")
                have.rename_axis("date").to_csv(tmp)
                tmp.replace(INDEX_FILE)
            print(f"  NSE index files: {min(i + 200, len(todo))}/{len(todo)} sessions", flush=True)
    return have.reindex(sessions)


def reconcile_index(bars: pd.DataFrame, official: pd.Series) -> tuple[pd.DataFrame, list[dict]]:
    """Fill index closes the vendor left out and correct those that differ from NSE's by more than rounding.
    A filled day has a close only, so its open, high and low are left blank rather than invented."""
    official = official.dropna()
    old = bars["close"].reindex(official.index)
    gap = (old - official).abs()
    wrong = official.index[old.isna() | ((gap > 0.011) & (gap / official > 1e-4))]
    out = bars.reindex(bars.index.union(wrong).rename("date"))
    out.loc[wrong, "close"] = official[wrong]
    out.loc[wrong, "adj"] = official[wrong]
    return out, [{"date": str(d.date()), "fix": "index close missing" if pd.isna(old[d]) else "index close wrong", "vendor": None if pd.isna(old[d]) else float(old[d]), "official": float(official[d])} for d in wrong]


def _read(path) -> pd.DataFrame:
    return pd.read_csv(path, keep_default_na=False, na_values=[""]).assign(date=pd.Timestamp(path.name[:10]))


def rows(tickers: set[str]) -> pd.DataFrame:
    """Every stored row for these tickers, one per date and ticker (normal series preferred)."""
    with ThreadPoolExecutor(4) as pool:
        parts = pool.map(lambda f: (lambda d: d[d["symbol"].isin(tickers)])(_read(f)), sorted(DIR.glob("*.csv.gz")))
        df = pd.concat(parts, ignore_index=True)
    df["order"] = df["series"].map({"EQ": 0, "BE": 1, "BZ": 2})
    return df.sort_values(["date", "symbol", "order"]).drop_duplicates(["date", "symbol"]).drop(columns="order")


def closed() -> pd.DatetimeIndex:
    """Days the vendor lists as sessions but for which NSE published nothing."""
    return pd.DatetimeIndex([f.name[:10] for f in sorted(DIR.glob("*.csv.gz")) if f.stat().st_size < 400 and _read(f).empty])


def series(symbols: list[str]) -> dict[str, pd.DataFrame]:
    """Bars per symbol in the vendor's layout, following each company through its old tickers."""
    old = {s: [k for k, v in RENAMED.items() if v == s] for s in symbols}
    df = rows(set(symbols).union(*old.values()))
    out = {}
    for s in symbols:
        x = df[df["symbol"].isin([s, *old[s]])].drop_duplicates("date").set_index("date").sort_index()
        out[s] = x[["open", "high", "low", "close", "volume"]].astype(float).assign(adj=x["close"].astype(float))
    return out


MAX_OPEN_GAP = 0.05     # a 1:10 bonus, the smallest usual one, moves the open by 9%


def reconcile(vendor: pd.DataFrame, official: pd.DataFrame, tol: float = 0.01) -> tuple[pd.DataFrame, list[dict]]:
    """Correct a vendor's split-adjusted bars against NSE's unadjusted ones; returns bars and a log.

    The ratio vendor close / official close should be constant except where the vendor adjusts for a
    corporate action. A bar where it jumps and comes straight back is a bad vendor bar, and is replaced.
    A lasting drop in price that NSE does not show is an adjustment the vendor applied to only part of
    the history, and is extended to the rest. Lasting shifts the other way are ordinary adjustments.
    Sessions the vendor is missing are filled in, up to NSE's latest. After the vendor's last bar there is nothing to
    show whether a jump is a split, so a share that opens more than MAX_OPEN_GAP away is left without a price.
    """
    out, log, w = vendor.copy(), [], 7
    o = official.reindex(out.index)
    k = out["close"] / o["close"]
    r = pd.DataFrame({"v": out["close"] / out["close"].shift(), "o": o["close"] / o["close"].shift()}).dropna()
    for day in r.index[(r["v"] < 0.85) & (r["o"] > r["v"] + 0.1)]:
        i = out.index.get_loc(day)
        f = float(k.iloc[i:i + w].median() / k.iloc[max(0, i - w):i].median())
        if f < 0.9:
            out.loc[out.index < day, ["open", "high", "low", "close", "adj"]] *= f
            out.loc[out.index < day, "volume"] /= f
            log.append({"date": str(day.date()), "fix": "adjustment extended backwards", "factor": f})
    have = (out["close"] / o["close"]).dropna()
    before = have.rolling(w, min_periods=1).median().shift()
    after = have[::-1].rolling(w, min_periods=1).median()[::-1].shift(-1)
    steady = (before / after - 1).abs() < tol / 2
    for day in have.index[steady & ((have / before - 1).abs() > tol)]:
        f, div = before[day], out.at[day, "adj"] / out.at[day, "close"]
        log.append({"date": str(day.date()), "fix": "bar replaced", "vendor": float(out.at[day, "close"]), "official": float(o.at[day, "close"] * f)})
        out.loc[day, ["open", "high", "low", "close"]] = (o.loc[day, ["open", "high", "low", "close"]] * f).to_numpy()
        out.loc[day, "volume"] = o.at[day, "volume"] / f
        out.loc[day, "adj"] = out.at[day, "close"] * div
    # Sessions NSE has and the vendor lost. One hole would blank a stock's rolling statistics for months.
    gaps = official.index[official.index > out.index[0]].difference(out.index)
    end = out.index[-1]
    for day in gaps:
        i = out.index.searchsorted(day) - 1
        prev = out.index[i]
        if prev not in official.index:
            continue
        f, div = out.at[prev, "close"] / official.at[prev, "close"], out.at[prev, "adj"] / out.at[prev, "close"]
        x = official.loc[day]
        if day > end and not abs(x["open"] / official.at[prev, "close"] - 1) <= MAX_OPEN_GAP:
            log.append({"date": str(day.date()), "fix": "latest bar left blank: possible split or bonus", "official": float(x["close"])})
            break
        out.loc[day, ["open", "high", "low", "close"]] = (x[["open", "high", "low", "close"]] * f).to_numpy(float)
        out.loc[day, ["volume", "adj"]] = [x["volume"] / f, x["close"] * f * div]
        out = out.sort_index()
        log.append({"date": str(day.date()), "fix": "bar added", "official": float(x["close"] * f)})
    return out, log

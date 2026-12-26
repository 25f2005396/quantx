"""NSE's daily futures files: every stock and index futures contract, one file per session since December 2016.

They live in data/futures/, apart from the share prices, and nothing here writes anywhere else. Each published file also
holds some 40,000 option rows, which are dropped. What is kept is kept as published: nothing is filled in, corrected or
joined into a continuous series. manifest.json records the source, size and hash of every original file.

    python -m quantx.nse_futures        downloads what is missing; can be interrupted and run again
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import httpx
import pandas as pd

from . import DATA

DIR = DATA / "futures"
BASE = "https://nsearchives.nseindia.com/content/"
NEW_FORMAT = pd.Timestamp("2024-07-08")       # the first session without a file in the old one
KINDS = {"FUTSTK": "stock", "FUTIDX": "index", "STF": "stock", "IDF": "index"}      # volatility-index futures are left out
# Prices in rupees; contracts traded that day; value traded in rupees; open interest in shares, as published.
COLUMNS = ["kind", "symbol", "expiry", "open", "high", "low", "close", "settle", "contracts", "value", "oi", "oi_change", "lot", "underlying", "actual_expiry"]
OLD = {"symbol": "SYMBOL", "open": "OPEN", "high": "HIGH", "low": "LOW", "close": "CLOSE", "settle": "SETTLE_PR", "contracts": "CONTRACTS", "oi": "OPEN_INT", "oi_change": "CHG_IN_OI"}
NEW = {"symbol": "TckrSymb", "expiry": "XpryDt", "open": "OpnPric", "high": "HghPric", "low": "LwPric", "close": "ClsPric", "settle": "SttlmPric", "contracts": "TtlTradgVol",
       "value": "TtlTrfVal", "oi": "OpnIntrst", "oi_change": "ChngInOpnIntrst", "lot": "NewBrdLotQty", "underlying": "UndrlygPric", "actual_expiry": "FininstrmActlXpryDt"}


def url(day: pd.Timestamp, new: bool) -> str:
    if new:
        return f"{BASE}fo/BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
    m = day.strftime("%b").upper()
    return f"{BASE}historical/DERIVATIVES/{day.year}/{m}/fo{day:%d}{m}{day.year}bhav.csv.zip"


def parse(text: str, day: pd.Timestamp) -> tuple[list[dict], int]:
    """Futures rows of one published file, and how many rows it had in all. A file for another day is refused."""
    out, n, last = [], 0, None
    for x in csv.DictReader(io.StringIO(text)):
        n += 1
        new = "TradDt" in x
        if (dated := x["TradDt" if new else "TIMESTAMP"].strip()) != last:
            if (said := pd.Timestamp(dated) if new else pd.to_datetime(dated, format="%d-%b-%Y")) != day:
                raise ValueError(f"the file for {day.date()} has rows dated {said.date()}")
            last = dated
        kind = KINDS.get(x["FinInstrmTp" if new else "INSTRUMENT"].strip())
        if not kind:
            continue
        row = {"kind": kind} | {k: x[f].strip() for k, f in (NEW if new else OLD).items()}
        if not new:
            row["expiry"] = str(pd.to_datetime(x["EXPIRY_DT"].strip(), format="%d-%b-%Y").date())
            row["value"] = repr(round(float(x["VAL_INLAKH"]) * 1e5, 2))
        out.append(row)
    if not out:
        raise ValueError(f"the file for {day.date()} has no futures")
    return out, n


def _path(day: pd.Timestamp):
    return DIR / "daily" / f"{day:%Y-%m-%d}.csv.gz"


def _get(http: httpx.Client, day: pd.Timestamp, new: bool) -> dict:
    why = ""
    for attempt in range(4):
        try:
            r = http.get(url(day, new))
            if r.status_code == 404:
                return {"error": "not published"}
            r.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:       # reading checks the file's own checksum
                rows, n = parse(z.read(z.namelist()[0]).decode(), day)
            tmp = _path(day).with_suffix(".tmp")
            with gzip.open(tmp, "wt", newline="") as f:
                w = csv.DictWriter(f, COLUMNS)
                w.writeheader()
                w.writerows(rows)
            tmp.replace(_path(day))
            return {"url": url(day, new), "bytes": len(r.content), "sha256": hashlib.sha256(r.content).hexdigest(), "rows": n, "futures": len(rows),
                    "kept_sha256": hashlib.sha256(_path(day).read_bytes()).hexdigest()}
        except (httpx.HTTPError, zipfile.BadZipFile, UnicodeDecodeError) as e:
            why = f"{type(e).__name__}: {e}"
        except ValueError as e:
            return {"error": str(e)}
        time.sleep(2 ** attempt)
    return {"error": why}


def fetch(sessions: pd.DatetimeIndex, workers: int = 4) -> dict:
    (DIR / "daily").mkdir(parents=True, exist_ok=True)
    book = DIR / "manifest.json"
    have = json.loads(book.read_text()) if book.exists() else {}
    todo = [d for d in sessions if "sha256" not in have.get(str(d.date()), {}) or not _path(d).exists()]
    lock = threading.Lock()

    def save():
        tmp = book.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(sorted(have.items())), indent=0))
        tmp.replace(book)

    with httpx.Client(headers={"User-Agent": "Mozilla/5.0"}, timeout=40) as http, ThreadPoolExecutor(workers) as pool:
        def one(day):
            got = _get(http, day, day >= NEW_FORMAT)
            with lock:
                have[str(day.date())] = got
        for i in range(0, len(todo), 100):
            list(pool.map(one, todo[i:i + 100]))
            save()
            print(f"  NSE futures: {min(i + 100, len(todo))}/{len(todo)} sessions", flush=True)
    return have


if __name__ == "__main__":
    from .data import load
    got = fetch(load("nifty200").dates)
    bad = {d: x["error"] for d, x in got.items() if "error" in x}
    print(f"{len(got) - len(bad)} sessions, {sum(x.get('bytes', 0) for x in got.values()) / 1e9:.2f} GB downloaded, {sum(x.get('futures', 0) for x in got.values()):,} futures rows kept")
    for d, why in bad.items():
        print("  missing", d, why)
    sys.exit(bool(bad))

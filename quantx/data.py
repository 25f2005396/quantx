"""Daily market data: download, provenance, corporate-action repair and the aligned Panel.

Sources: NSE archives for index membership, Yahoo Finance's public chart endpoint for bars.
Yahoo is an unofficial, delayed source suited to research, not to order placement. Every file's
hash and fetch time goes in manifest.json so a result can be tied to the data behind it.
"""
from __future__ import annotations

import hashlib
import io
import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, fields
from datetime import datetime, timezone
from urllib.parse import quote

import httpx
import numpy as np
import pandas as pd

from . import DATA, nse_archive, universe
from .risk import CASH

INDICES = {"^NSEI": "NIFTY 50", "^CNX200": "NIFTY 200", "^NSEBANK": "BANK NIFTY", "^CNXIT": "NIFTY IT", "^INDIAVIX": "INDIA VIX"}
CHART = "https://query1.finance.yahoo.com/v8/finance/chart/"
HEADERS = {"User-Agent": "Mozilla/5.0"}
# India's 3-month rate, monthly averages in percent a year. It tracks RBI's 91-day Treasury-bill auctions.
RATES = "https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_FINMARK,4.0/IND.M.IR3TIB.PA.....?startPeriod=2016-01&format=csvfile"

# Corporate actions no source adjusts correctly, checked by hand. Earlier prices are multiplied by the
# factor; None means "the ex-date opening gap", for demergers where the gap is value distributed, not
# lost. Each is applied only while the discontinuity is still in the data.
ADJUSTMENTS = {
    "TMPV": [("2025-10-14", None)],        # commercial vehicles demerged; vendor leaves a -40% gap
    "VEDL": [("2026-04-30", None)],        # four businesses demerged
    "ABFRL": [("2025-05-22", None)],       # Madura fashion business demerged
    "MOTHERSON": [("2022-01-14", None)],   # wiring business demerged; vendor over-adjusts by a third
    "PEL": [("2022-08-30", None)],         # pharma business demerged (archive prices are unadjusted)
    "RELCAPITAL": [("2017-09-05", None)],  # home finance business demerged (archive)
    "GRUH": [("2018-06-06", 0.5)],         # 1:1 bonus (archive)
}


def _bars(payload: dict) -> pd.DataFrame:
    res = payload["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    df = pd.DataFrame({k: q[k] for k in ("open", "high", "low", "close", "volume")}, dtype=float)
    df["adj"] = np.array(res["indicators"]["adjclose"][0]["adjclose"], dtype=float)
    ts = pd.to_datetime(res["timestamp"], unit="s", utc=True).tz_convert("Asia/Kolkata")
    df.index = pd.DatetimeIndex(ts.tz_localize(None).normalize(), name="date")
    df = df.dropna(subset=["open", "high", "low", "close", "adj"])
    df = df[~df.index.duplicated(keep="last")]
    # Before the close, the latest row is a live partial bar. Never store it as a daily bar.
    now = pd.Timestamp.now(tz="Asia/Kolkata").tz_localize(None)
    if len(df) and df.index[-1] == now.normalize() and now.hour < 16:
        df = df.iloc[:-1]
    return df


def _entry(path, df: pd.DataFrame) -> dict:
    return {"file": path.name, "rows": len(df), "first": str(df.index[0].date()), "last": str(df.index[-1].date()),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def save_rates(content: bytes) -> dict:
    """Store the monthly 3-month rate and return its manifest entry."""
    raw = pd.read_csv(io.BytesIO(content))
    s = raw.set_index("TIME_PERIOD")["OBS_VALUE"].astype(float).sort_index().rename_axis("month").rename("rate")
    months = pd.period_range(s.index[0], s.index[-1], freq="M").astype(str)
    if list(s.index) != list(months) or not s.between(0, 20).all():
        raise RuntimeError("the 3-month rate series has gaps or implausible values")
    path = DATA / "rates.csv"
    s.to_csv(path)
    return {"file": path.name, "rows": len(s), "first": s.index[0], "last": s.index[-1], "source": "OECD, India 3-month rate",
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def cash_returns(dates: pd.DatetimeIndex) -> pd.Series:
    """What cash earned overnight into each session: the previous month's average rate, which was known by
    then, for every calendar day since the last session. The latest month carries forward."""
    rate = pd.read_csv(DATA / "rates.csv", index_col="month")["rate"] / 100
    rate.index = pd.PeriodIndex(rate.index, freq="M")
    known = rate.reindex(dates.to_period("M") - 1, method="ffill").to_numpy()
    days = np.diff(dates.to_numpy(), prepend=dates.to_numpy()[:1]).astype("timedelta64[D]").astype(int)
    if not np.isfinite(known).all():
        raise RuntimeError("no 3-month rate for the start of the data")
    return pd.Series(known * days / 365, dates)


def correct_indices(files: dict, sessions: pd.DatetimeIndex) -> dict:
    """Bring each index's closes into line with NSE's daily index files; returns the log and updates `files`."""
    official, log = nse_archive.index_closes(sessions.difference(nse_archive.closed())), {}
    for symbol in INDICES:
        if "error" in files.get(symbol, {"error": 1}):
            continue
        path = DATA / f"{symbol.strip('^')}.csv"
        df, fixed = nse_archive.reconcile_index(pd.read_csv(path, index_col=0, parse_dates=True), official[symbol])
        # load() carries the last close over a session nobody has a value for; that is recorded, not silent.
        lost = sessions.difference(df.index)
        lost = lost[lost > df.index[0]].difference(nse_archive.closed())
        fixed += [{"date": str(d.date()), "fix": "index close unavailable, previous one carried forward"} for d in lost]
        if fixed:
            log[symbol] = fixed
            df.to_csv(path)
            files[symbol] = _entry(path, df)
    return log


def fetch(years: int = 10, workers: int = 4) -> dict:
    DATA.mkdir(exist_ok=True)
    everyone = sorted(set().union(*(u.everyone() for u in universe.UNIVERSES.values())))
    with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as http:
        def get(url, **params):
            for attempt in range(4):
                try:
                    r = http.get(url, params=params or None)
                    if r.status_code not in (429, 500, 502, 503):
                        r.raise_for_status()
                        return r
                except httpx.TransportError:
                    pass
                time.sleep(2 ** attempt)
            raise RuntimeError(f"gave up on {url}")

        for u in universe.UNIVERSES.values():
            members = pd.read_csv(io.BytesIO(get(u.url).content))
            members.columns = [c.strip() for c in members.columns]
            u.check_current(set(members["Symbol"]))
            members.to_csv(DATA / f"{u.slug}.csv", index=False)

        rates = save_rates(get(RATES).content)

        def one(symbol):
            ticker = symbol if symbol.startswith("^") else symbol + ".NS"
            try:
                df = _bars(get(CHART + quote(ticker), range=f"{years}y", interval="1d").json())
                path = DATA / f"{symbol.strip('^')}.csv"
                df.to_csv(path)
                return symbol, _entry(path, df)
            except Exception as e:  # one bad symbol must not lose the rest; it is reported
                return symbol, {"error": f"{type(e).__name__}: {e}"}

        with ThreadPoolExecutor(workers) as pool:
            files = dict(pool.map(one, list(INDICES) + [s for s in everyone if s not in universe.ARCHIVE_ONLY]))
        files["RATES"] = rates
    sessions = pd.read_csv(DATA / "RELIANCE.csv", index_col=0, parse_dates=True).index
    nse_archive.fetch(sessions[sessions >= universe.START])
    fixes, shut = {}, nse_archive.closed()
    for symbol, official in nse_archive.series(everyone).items():
        path = DATA / f"{symbol}.csv"
        if symbol in universe.ARCHIVE_ONLY:
            official.to_csv(path)
            files[symbol] = _entry(path, official) | {"source": "NSE bhavcopy archive"}
        elif "error" not in files[symbol]:
            df = pd.read_csv(path, index_col=0, parse_dates=True)
            phantom = df.index.intersection(shut)
            df, log = nse_archive.reconcile(df.drop(phantom), official)
            log += [{"date": str(d.date()), "fix": "phantom session removed"} for d in phantom]
            if log:
                fixes[symbol] = log
                df.to_csv(path)
                files[symbol] = _entry(path, df)
    fixes |= correct_indices(files, sessions[sessions >= universe.START])
    (DATA / "corrections.json").write_text(json.dumps(fixes, indent=1))
    manifest = {"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "source": "Yahoo Finance chart API (unofficial, delayed), corrected against NSE bhavcopy and index files; NSE for membership and delisted stocks; OECD for the 3-month rate",
                "corrections": sum(map(len, fixes.values())), "files": files}
    (DATA / "manifest.json").write_text(json.dumps(manifest, indent=1))
    return manifest


@dataclass
class Panel:
    """Date x symbol frames. Prices are adjusted for splits, dividends and listed demergers."""
    open: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    close: pd.DataFrame
    volume: pd.DataFrame
    turnover: pd.DataFrame     # traded value in rupees
    member: pd.DataFrame       # in the index that session; only members may be ranked or bought
    sector: pd.Series
    index: pd.DataFrame        # index closes, one column per INDICES key
    slug: str = "test"
    breadth: int = 1           # see Universe.breadth
    cash: pd.Series | None = None   # what idle cash earned in each session

    def __post_init__(self):
        if self.cash is None:
            self.cash = pd.Series(CASH / 365 * self.close.index.to_series().diff().dt.days.fillna(0), self.close.index)

    @property
    def dates(self) -> pd.DatetimeIndex:
        return self.close.index

    @property
    def symbols(self) -> list[str]:
        return list(self.close.columns)

    @property
    def returns(self) -> pd.DataFrame:
        return self.close.pct_change(fill_method=None)

    def until(self, n: int) -> "Panel":
        """The first n rows: exactly what was knowable at that close."""
        cut = {f.name: getattr(self, f.name) for f in fields(self)}
        return Panel(**{k: v if k in ("sector", "slug", "breadth") else v.iloc[:n] for k, v in cut.items()})


def _repair(symbol: str, df: pd.DataFrame) -> pd.DataFrame:
    for day, factor in ADJUSTMENTS.get(symbol, []):
        i = int(df.index.searchsorted(pd.Timestamp(day)))
        if i == 0 or i == len(df) or df.index[i] != pd.Timestamp(day):
            continue
        gap = df["open"].iloc[i] / df["close"].iloc[i - 1]
        if abs(gap - 1) > 0.1:
            df = df.copy()
            before = df.index < day
            df.loc[before, ["open", "high", "low", "close", "adj"]] *= factor or gap
            df.loc[before, "volume"] /= factor or gap
    return df


def load(slug: str = universe.DEFAULT) -> Panel:
    u = universe.get(slug)
    if not (DATA / "manifest.json").exists():
        raise FileNotFoundError("No market data yet. Run: python -m quantx fetch")
    uni = pd.read_csv(DATA / f"{u.slug}.csv").set_index("Symbol")
    frames = {}
    for s in u.everyone():
        p = DATA / f"{s}.csv"
        if p.exists():
            frames[s] = _repair(s, pd.read_csv(p, index_col=0, parse_dates=True))
    # The calendar comes from the stocks: the vendor sometimes omits a session for an index.
    count = pd.concat([pd.Series(1, f.index) for f in frames.values()]).groupby(level=0).sum()
    dates = count.index[count >= len(frames) / 2]
    raw = {c: pd.DataFrame({s: f[c] for s, f in frames.items()}).reindex(dates)
           for c in ("open", "high", "low", "close", "adj", "volume")}
    adj = raw["adj"] / raw["close"]
    index = pd.DataFrame({k: pd.read_csv(DATA / f"{k.strip('^')}.csv", index_col=0, parse_dates=True)["close"]
                          for k in INDICES if (DATA / f"{k.strip('^')}.csv").exists()}).reindex(dates).ffill()
    sector = pd.Series(u.past_sectors | uni["Industry"].to_dict()).reindex(list(frames))
    return Panel(slug=u.slug, breadth=u.breadth, cash=cash_returns(dates), member=u.membership(dates, list(frames)),
                 open=raw["open"] * adj, high=raw["high"] * adj, low=raw["low"] * adj, close=raw["adj"],
                 volume=raw["volume"], turnover=raw["close"] * raw["volume"],
                 sector=sector, index=index)


def manifest() -> dict:
    return json.loads((DATA / "manifest.json").read_text())


def fingerprint() -> str:
    m = manifest()["files"]
    return hashlib.sha256("".join(f"{k}{v.get('sha256')}" for k, v in sorted(m.items())).encode()).hexdigest()[:16]


def quality(p: Panel) -> list[dict]:
    """Data problems a researcher should see before trusting a result."""
    out = []
    r = p.returns
    for s in p.symbols:
        c = p.close[s].dropna()
        inside = p.close[s].loc[c.index[0]:c.index[-1]]
        gaps = int(inside.isna().sum())
        if gaps > 3:
            out.append({"symbol": s, "issue": "missing bars", "detail": f"{gaps} sessions after first bar"})
        for d, x in r[s][(r[s].abs() > 0.20) & p.member[s]].items():
            out.append({"symbol": s, "issue": "large move", "detail": f"{d.date()}: {x:+.1%}"})
        eps = 1e-6 * p.close[s]
        bad = int(((p.high[s] + eps < p.close[s]) | (p.low[s] - eps > p.close[s])).sum())
        if bad:
            out.append({"symbol": s, "issue": "close outside high-low", "detail": f"{bad} bars"})
        if c.index[0] > p.dates[5]:
            out.append({"symbol": s, "issue": "short history", "detail": f"from {c.index[0].date()}"})
        if c.index[-1] < p.dates[-5]:
            out.append({"symbol": s, "issue": "delisted", "detail": f"last traded {c.index[-1].date()}"})
        unpriced = int((p.member[s] & p.close[s].isna()).sum())
        if unpriced:
            out.append({"symbol": s, "issue": "member without a price", "detail": f"{unpriced} sessions"})
    return out

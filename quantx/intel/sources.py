"""Every outside source, what it can be trusted for, and how old each download is.

None of these sources is a licensed real-time feed, so nothing here is ever labelled live. A download keeps
the time it was fetched and the time the data describes; if a source fails, the last copy is used and says so.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx

from .. import DATA

DIR = DATA / "intel"
IST = timezone(timedelta(hours=5, minutes=30))
HEADERS = {"User-Agent": "Mozilla/5.0"}
NSE = "https://nsearchives.nseindia.com/content/"
YAHOO = "https://query1.finance.yahoo.com/"

# name: (what it is, how late it is, days before the data itself counts as stale)
SOURCES = {
    "quotes": ("Yahoo Finance quotes (unofficial)", "delayed, by an amount the vendor does not state", 5),
    "bars": ("Yahoo Finance intraday bars (unofficial)", "delayed; hourly bars reach back two years", 5),
    "fundamentals": ("Yahoo Finance statements (unofficial)", "as last reported; not point-in-time", 550),
    "nse_cash": ("NSE end-of-day file, cash market", "end of day", 5),
    "nse_fo": ("NSE end-of-day file, futures and options", "end of day", 5),
    "nse_ipo": ("NSE public issues", "bids as last published by NSE", 2),
    "nse_filings": ("NSE filings and corporate actions", "as published", 5),
    "amfi": ("AMFI net asset values", "end of day", 5),
    "nav_history": ("mfapi.in, a copy of AMFI history", "end of day", 5),
    "news": ("RBI, SEBI, Federal Reserve and news-site headlines", "as published", 5),
    "broker": ("Broker instrument list", "published daily", 5),
    "policy": ("Federal Reserve and RBI decision dates", "as published", 400),
}

# asset class: (prices, history, research done here, paper trading)
COVERAGE = [
    ("Indian shares, swing", "End of day", "10 years, NIFTY 200", "Backtested setups; ranking model; reactions to filings", "Yes"),
    ("Indian shares, intraday", "Delayed", "2 years hourly, NIFTY 50", "Four rules tested after costs", "No"),
    ("Indian shares, long term", "End of day", "4 years of accounts", "Screen only; cannot be backtested honestly", "No"),
    ("IPOs", "NSE issue pages", "Mainboard since late 2016", "Listing-day and one-year record", "No"),
    ("Futures and options", "End of day", "Monthly index options since 2017", "Eight structures tested after costs; open interest, volatility, Greeks", "No"),
    ("Mutual funds and ETFs", "End of day", "Full NAV history", "Rolling returns, falls, does past rank persist", "No"),
    ("Government bonds, SDLs, T-bills", "End of day", "Latest session only", "Yield range and rate sensitivity", "No"),
    ("Corporate bonds", "None used", "None", "None: no free source of terms and ratings", "No"),
    ("Gold, silver, commodities", "Delayed", "1 year", "Context only; MCX prices need a paid feed", "No"),
    ("Currencies", "Delayed", "1 year", "Context only", "No"),
    ("Global markets", "Delayed", "1 year", "Context only", "No"),
    ("Order book, bid and ask", "None", "None", "Best bid and ask come with a free broker API account", "No"),
]


@dataclass(frozen=True)
class Download:
    source: str
    content: bytes
    fetched_at: datetime
    error: str | None = None      # set when this is an old copy because the source failed

    def json(self):
        return json.loads(self.content)

    @property
    def text(self) -> str:
        return self.content.decode("utf-8-sig", "replace")


def freshness(source: str, as_of: datetime, now: datetime | None = None) -> str:
    """'delayed' only for a quote under an hour old; otherwise the last close, or stale."""
    now = now or datetime.now(timezone.utc)
    age = now - as_of
    if age > timedelta(days=SOURCES[source][2]):
        return "stale"
    if source in ("quotes", "bars"):
        return "delayed" if age < timedelta(hours=1) else "last close"
    return "current"


def stamp(source: str, as_of: datetime, d: Download | None = None) -> dict:
    """Provenance to put beside every number shown."""
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=IST)
    return {"source": SOURCES[source][0], "delay": SOURCES[source][1], "as_of": as_of.astimezone(IST).isoformat(timespec="minutes"),
            "fetched_at": d.fetched_at.astimezone(IST).isoformat(timespec="minutes") if d else None,
            "status": freshness(source, as_of), "error": d.error if d else None}


class Fetcher:
    """Polite cached downloads. `hours` is how old a copy may be before asking the source again."""

    def __init__(self, directory=DIR, transport=None):
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)
        self.http = httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True, transport=transport)

    def get(self, source: str, url: str, hours: float = 12, **params) -> Download:
        full = str(httpx.URL(url, params=params)) if params else url
        name = re.sub(r"[^A-Za-z0-9]+", "_", url.split("/")[-1])[:40]
        path = self.dir / f"{source}_{name}_{hashlib.sha256(full.encode()).hexdigest()[:10]}"
        old = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc) if path.exists() else None
        if old and datetime.now(timezone.utc) - old < timedelta(hours=hours):
            return Download(source, path.read_bytes(), old)
        why = ""
        for attempt in range(3):
            try:
                r = self.http.get(full)
                if r.status_code == 200 and r.content:
                    tmp = path.with_suffix(".tmp")
                    tmp.write_bytes(r.content)
                    tmp.replace(path)
                    return Download(source, r.content, datetime.now(timezone.utc))
                why = f"HTTP {r.status_code}"
                if r.status_code not in (429, 500, 502, 503):
                    break
            except httpx.TransportError as e:
                why = type(e).__name__
            time.sleep(2 ** attempt / 2)
        if old:
            return Download(source, path.read_bytes(), old, f"{why}; showing the copy from {old.astimezone(IST):%d %b %H:%M}")
        raise RuntimeError(f"{SOURCES[source][0]}: {why}")

    def close(self):
        self.http.close()


def latest_session_file(f: Fetcher, source: str, pattern: str, today: datetime | None = None) -> tuple[datetime, Download]:
    """The most recent daily NSE file, looking back over weekends and holidays."""
    day = (today or datetime.now(IST)).replace(hour=15, minute=30, second=0, microsecond=0)
    for _ in range(8):
        if day.weekday() < 5:
            try:
                return day, f.get(source, NSE + pattern.format(day=day), hours=24 * 365)
            except RuntimeError:
                pass
        day -= timedelta(days=1)
    raise RuntimeError(f"{SOURCES[source][0]}: no file in the last 8 days")

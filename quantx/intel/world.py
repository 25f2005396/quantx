"""Context: global indices, commodities, currencies and yields, and official headlines. Never a trade signal."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import quote

import numpy as np
import pandas as pd

from ..market import year_before
from .sources import IST, NSE, YAHOO, Fetcher, stamp

QUOTES = {
    "Indian market": {"^NSEI": "NIFTY 50", "^NSEBANK": "Bank Nifty", "^INDIAVIX": "India VIX"},
    "Global markets": {"^GSPC": "S&P 500", "^IXIC": "Nasdaq", "^FTSE": "FTSE 100", "^N225": "Nikkei 225", "^HSI": "Hang Seng", "^VIX": "US VIX"},
    "Commodities": {"GC=F": "Gold, USD/oz", "SI=F": "Silver, USD/oz", "BZ=F": "Brent crude, USD", "NG=F": "Natural gas, USD", "HG=F": "Copper, USD/lb",
                    "GOLDBEES.NS": "Gold ETF, INR", "SILVERBEES.NS": "Silver ETF, INR"},
    "Currencies and rates": {"INR=X": "USD/INR", "EURINR=X": "EUR/INR", "DX-Y.NYB": "Dollar index", "^TNX": "US 10-year yield, %"},
}
FEEDS = {"NSE announcement": ("nse_filings", NSE + "RSS/Online_announcements.xml"), "Corporate action": ("nse_filings", NSE + "RSS/Corporate_action.xml"),
         "RBI": ("news", "https://www.rbi.org.in/pressreleases_rss.xml"), "SEBI": ("news", "https://www.sebi.gov.in/sebirss.xml"),
         "Economic Times, markets": ("news", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"),
         "Economic Times, policy": ("news", "https://economictimes.indiatimes.com/news/economy/policy/rssfeeds/1106944246.cms"),
         "Federal Reserve": ("news", "https://www.federalreserve.gov/feeds/press_monetary.xml"), "BBC Business": ("news", "https://feeds.bbci.co.uk/news/business/rss.xml")}
# Words that connect a headline to an NSE sector. A match says what it is about, not whether it is good or bad.
SECTORS = {
    "Financial Services": r"\bbanks?\b|\bNBFC|repo rate|interest rate|\bloans?\b|insur|monetary policy", "Information Technology": r"\bIT (?:stocks|services|firms)|software|H-?1B|outsourc",
    "Oil Gas & Consumable Fuels": r"\boil\b|\bcrude\b|OPEC|\bLNG\b|natural gas|\bfuel|Hormuz", "Healthcare": r"pharma|\bdrugs?\b|USFDA|hospital", "Automobile and Auto Components": r"\bautos?\b|automobile|\bEVs?\b|electric vehicle|\bcars?\b",
    "Metals & Mining": r"\bsteel\b|alumin|\bcopper\b|\bmetals?\b|\bmining\b", "Fast Moving Consumer Goods": r"\bFMCG\b|monsoon|consumer goods|\btobacco\b", "Realty": r"real estate|\brealty\b|housing", "Power": r"\bpower (?:sector|plant|demand)|electricity|renewable|\bsolar\b",
    "Telecommunication": r"telecom|spectrum|\b5G\b", "Capital Goods": r"defen[cs]e|\bcapex\b|railway", "Construction": r"infrastructure|\bhighways?\b"}


def quote_row(name: str, d) -> dict:
    r = d.json()["chart"]["result"][0]
    m = r["meta"]
    when = datetime.fromtimestamp(m["regularMarketTime"], timezone.utc)
    c = pd.Series(r["indicators"]["quote"][0]["close"], pd.to_datetime(r["timestamp"], unit="s", utc=True), dtype=float).dropna()
    last = float(m["regularMarketPrice"])
    if len(c) < 30 or abs(c.iloc[-1] / last - 1) > 0.15:
        raise ValueError("quote and history disagree")

    def since(days):
        """Change from the last close at least this many days back, if there is one within a week of it."""
        x = c.loc[when - pd.Timedelta(days=days + 7):when - pd.Timedelta(days=days)]
        return float(last / x.iloc[-1] - 1) if len(x) else None
    # The day's change is the vendor's own: its latest daily bars are often blank, and for a future the
    # previous bar may belong to an expired contract.
    day = m.get("regularMarketChangePercent")
    return {"name": name, "last": last, "day": None if day is None else float(day) / 100, "month": since(30), "year": None if np.isnan(base := year_before(c, pd.Timestamp(when))) else float(last / base - 1),
            "rolls": bool(m["symbol"].endswith("=F")), "stamp": stamp("quotes", when, d)}


def quotes(f: Fetcher) -> dict:
    def one(x):
        group, s, name = x
        try:
            return group, quote_row(name, f.get("quotes", f"{YAHOO}v8/finance/chart/{quote(s)}", hours=0.25, range="2y", interval="1d"))
        except (RuntimeError, ValueError, KeyError, TypeError) as e:
            return group, {"name": name, "error": str(e)}
    out = {g: [] for g in QUOTES}
    with ThreadPoolExecutor(4) as pool:
        for g, row in pool.map(one, [(g, s, n) for g, d in QUOTES.items() for s, n in d.items()]):
            out[g].append(row)
    return out


def _when(text: str) -> datetime | None:
    text = " ".join((text or "").split())
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d %b, %Y %z", "%a, %d %b %Y %H:%M:%S"):   # each feed has its own style; Indian time
        try:
            t = datetime.strptime(text, fmt)
            return t if t.tzinfo else t.replace(tzinfo=IST)
        except ValueError:
            pass
    try:
        t = parsedate_to_datetime(text)
        return t if t.tzinfo else t.replace(tzinfo=IST)
    except (ValueError, TypeError):
        return None


def parse_feed(kind: str, source: str, d) -> list[dict]:
    """Headline, time and link only. The text is untrusted: it is shown, never acted on."""
    plain = lambda x: " ".join(unescape(re.sub(r"<[^>]+>", " ", x or "")).split())
    out = []
    for i in ET.fromstring(re.sub(r"^\s+", "", d.text)).iter("item"):
        title, when, link = plain(i.findtext("title")), _when(i.findtext("pubDate")), (i.findtext("link") or "").strip()
        if source == "nse_filings":
            title = f"{title}: {plain(i.findtext('description'))}"[:240]
        if title and when:
            out.append({"kind": kind, "title": title, "link": link if link.startswith("https://") else None, "stamp": stamp(source, when, d)})
    return out


def about(title: str, companies: dict[str, str], sectors: bool = True) -> dict:
    """NIFTY 200 companies named in a headline, and sectors its words point to. companies: symbol -> name.
    Filings and SEBI orders mostly concern one company, so they get no sector."""
    found = [s for s, n in companies.items() if re.search(rf"\b{re.escape(n)}\b", title, re.I)]
    return {"symbols": found[:5], "sectors": [s for s, w in SECTORS.items() if sectors and re.search(w, title, re.I)][:3]}


def headlines(f: Fetcher, per_feed: int = 8, companies: dict[str, str] | None = None) -> dict:
    items, errors = [], []
    for kind, (source, url) in FEEDS.items():
        try:
            got = [x | about(x["title"], companies or {}, source == "news" and kind != "SEBI") for x in parse_feed(kind, source, f.get(source, url, hours=0.5))]
            items += sorted(got, key=lambda x: x["stamp"]["as_of"], reverse=True)[:per_feed]
        except (RuntimeError, ET.ParseError) as e:
            errors.append(f"{kind}: {e}")
    return {"items": [x for x in sorted(items, key=lambda x: x["stamp"]["as_of"], reverse=True) if x["stamp"]["status"] != "stale"], "errors": errors}

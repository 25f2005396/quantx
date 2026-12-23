"""Point-in-time index membership for the NIFTY 50 and NIFTY 200.

Both histories are lists of dated changes, checked by tests against NSE's own constituent files as
archived on different dates since 2017. The NIFTY 50's come from Wikipedia's table, which cites NSE
press releases. The NIFTY 200's were read from the press releases themselves, including the ad hoc
changes and the inclusions NSE announced and then revoked. Symbols are today's tickers: Bharti
Infratel is INDUSTOWER, LTIMindtree is LTM.

Demerged companies NSE carries at zero price until they list are omitted. Tata Motors DVR is in the
NIFTY 200 history (its 201st security) but not the NIFTY 50's, which it left in 2017 before any
strategy had enough history to trade.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

START = "2016-12-23"
_WIDE = json.loads((Path(__file__).parent / "nifty200.json").read_text(encoding="utf-8"))
RENAMED = {old: new for old, (new, _) in _WIDE["renamed"].items()}   # old ticker -> today's
ARCHIVE_ONLY = _WIDE["archive_only"].split()   # delisted, and dropped by the main price vendor

AT_START = """
ACC ADANIPORTS AMBUJACEM ASIANPAINT AUROPHARMA AXISBANK BAJAJ-AUTO BANKBARODA BHARTIARTL BHEL BOSCHLTD BPCL CIPLA
COALINDIA DRREDDY EICHERMOT GAIL GRASIM HCLTECH HDFC HDFCBANK HEROMOTOCO HINDALCO HINDUNILVR ICICIBANK IDEA
INDUSINDBK INDUSTOWER INFY ITC KOTAKBANK LT LUPIN M&M MARUTI NTPC ONGC POWERGRID RELIANCE SBIN SUNPHARMA
TATAPOWER TATASTEEL TCS TECHM TMPV ULTRACEMCO WIPRO YESBANK ZEEL
""".split()

# (first session under the new list, removed, added)
CHANGES = [(d, out.split(), into.split()) for d, out, into in [
    ("2017-03-31", "BHEL IDEA", "SAMMAANCAP IOC"),
    ("2017-05-26", "GRASIM", "VEDL"),
    ("2017-09-29", "ACC BANKBARODA TATAPOWER", "BAJFINANCE HINDPETRO UPL"),
    ("2018-04-02", "AMBUJACEM AUROPHARMA BOSCHLTD", "BAJAJFINSV GRASIM TITAN"),
    ("2018-09-28", "LUPIN", "JSWSTEEL"),
    ("2019-03-29", "HINDPETRO", "BRITANNIA"),
    ("2019-09-27", "SAMMAANCAP", "NESTLEIND"),
    ("2020-03-19", "YESBANK", "SHREECEM"),
    ("2020-07-31", "VEDL", "HDFCLIFE"),
    ("2020-09-25", "ZEEL INDUSTOWER", "SBILIFE DIVISLAB"),
    ("2021-03-31", "GAIL", "TATACONSUM"),
    ("2022-03-31", "IOC", "APOLLOHOSP"),
    ("2022-09-30", "SHREECEM", "ADANIENT"),
    ("2023-07-13", "HDFC", "LTM"),
    ("2024-03-28", "UPL", "SHRIRAMFIN"),
    ("2024-09-30", "DIVISLAB LTM", "BEL TRENT"),
    ("2025-03-28", "BPCL BRITANNIA", "JIOFIN ETERNAL"),
    ("2025-09-30", "HEROMOTOCO INDUSINDBK", "INDIGO MAXHEALTH"),
    ("2026-09-30", "WIPRO", "BSE"),
]]

# Industries of past members, from NSE's NIFTY 500 file. Current members' come with the download.
PAST_SECTORS = {
    **dict.fromkeys(["BANKBARODA", "HDFC", "INDUSINDBK", "SAMMAANCAP", "YESBANK"], "Financial Services"),
    **dict.fromkeys(["ACC", "AMBUJACEM", "SHREECEM"], "Construction Materials"),
    **dict.fromkeys(["BPCL", "GAIL", "HINDPETRO", "IOC"], "Oil Gas & Consumable Fuels"),
    **dict.fromkeys(["AUROPHARMA", "DIVISLAB", "LUPIN"], "Healthcare"),
    **dict.fromkeys(["BOSCHLTD", "HEROMOTOCO"], "Automobile and Auto Components"),
    **dict.fromkeys(["IDEA", "INDUSTOWER"], "Telecommunication"),
    **dict.fromkeys(["LTM", "WIPRO"], "Information Technology"),
    "BHEL": "Capital Goods", "BRITANNIA": "Fast Moving Consumer Goods", "TATAPOWER": "Power", "UPL": "Chemicals",
    "VEDL": "Metals & Mining", "ZEEL": "Media Entertainment & Publication",
}


@dataclass(frozen=True)
class Universe:
    slug: str
    name: str
    index: str               # vendor's ticker for the official index
    at_start: tuple
    changes: tuple           # (first session under the new list, removed, added)
    past_sectors: dict
    breadth: int = 1         # multiplies how many names a strategy holds

    @property
    def url(self) -> str:
        return f"https://nsearchives.nseindia.com/content/indices/ind_{self.slug}list.csv"

    def members_on(self, day) -> set[str]:
        day = pd.Timestamp(day)
        if day < pd.Timestamp(START):
            raise ValueError(f"membership is recorded from {START}")
        now = set(self.at_start)
        for d, out, into in self.changes:
            if pd.Timestamp(d) > day:
                break
            if not set(out) <= now or now & set(into):
                raise ValueError(f"inconsistent {self.name} change on {d}")
            now = now - set(out) | set(into)
        return now

    def everyone(self) -> list[str]:
        return sorted(set(self.at_start).union(*(into for _, _, into in self.changes)))

    def membership(self, dates: pd.DatetimeIndex, symbols: list[str]) -> pd.DataFrame:
        """date x symbol booleans: in the index during that session."""
        out = pd.DataFrame(False, dates, symbols)
        edges = [START] + [d for d, _, _ in self.changes]
        for a, b in zip(edges, edges[1:] + [None]):
            rows = (dates >= a) & (dates < b if b else True)
            out.loc[rows, [s for s in self.members_on(a) if s in out.columns]] = True
        return out

    def check_current(self, official: set[str]) -> None:
        """Fail loudly when NSE has changed the index and the recorded changes have not caught up."""
        ours, official = self.members_on("2100-01-01"), {RENAMED.get(s, s) for s in official}
        if ours != official:
            raise RuntimeError(f"{self.name} has changed. Record the change in quantx/universe.py or nifty200.json: "
                               f"removed {sorted(ours - official)}, added {sorted(official - ours)}")


NIFTY50 = Universe("nifty50", "NIFTY 50", "^NSEI", tuple(AT_START), tuple(CHANGES), PAST_SECTORS)
NIFTY200 = Universe("nifty200", "NIFTY 200", "^CNX200", tuple(" ".join(_WIDE["at_start"]).split()),
                    tuple((d, out.split(), into.split()) for d, out, into in _WIDE["changes"]),
                    {s: k for k, v in _WIDE["past_sectors"].items() for s in v.split()}, breadth=2)
UNIVERSES = {u.slug: u for u in (NIFTY200, NIFTY50)}
DEFAULT = NIFTY200.slug


def get(slug: str) -> Universe:
    if slug not in UNIVERSES:
        raise ValueError(f"unknown universe {slug!r}; choose from {', '.join(UNIVERSES)}")
    return UNIVERSES[slug]

"""Market data behind one interface, so a source can be changed without touching the research.

    provider = connect()          # the free default, or the broker named in ~/.quantx/provider.json
    provider.quotes(["TCS"])      # list of Quote
    provider.bars("TCS", start, end, "1minute")

Broker adapters can read prices and nothing else: every request must be on READ_ONLY, which holds no order, funds or
portfolio address. The broker's key itself may allow orders, so this limit is QuantX's, not the broker's. QuantX never
asks for a password, PIN or OTP; you sign in on the broker's own page and store the token it gives you:

    {"provider": "breeze", "app_key": "...", "secret_key": "...", "session": "..."}
    {"provider": "angel", "api_key": "...", "auth_token": "..."}

The broker adapters follow the published interfaces and are tested on sample replies, not yet on a real account.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import httpx
import pandas as pd

from .sources import HEADERS, IST, YAHOO, Fetcher

CONFIG = Path.home() / ".quantx" / "provider.json"
BREEZE = "https://api.icicidirect.com/breezeapi/api/v1/"
ANGEL = "https://apiconnect.angelone.in/rest/secure/angelbroking/"
READ_ONLY = frozenset({BREEZE + "customerdetails", BREEZE + "quotes", BREEZE + "historicalcharts", ANGEL + "market/v1/quote", ANGEL + "historical/v1/getCandleData"})
BREEZE_CODES = "https://directlink.icicidirect.com/NewSecurityMaster/SecurityMaster.zip"
ANGEL_CODES = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"

# What each source offers, read on 24 December 2026.
FACTS = [
    {"name": "ICICI Direct Breeze", "cost": "Free, says ICICI", "needs": "ICICI Direct account; new session every day", "limits": "100 calls a minute, 5,000 a day",
     "history": "3 years, down to 1 second", "stream": "Yes", "covers": "NSE shares, F&O. No BSE or MCX", "checked": "ICICI's product page and API documentation", "status": "Adapter written, needs your account"},
    {"name": "Angel One SmartAPI", "cost": "Free, says Angel One in 2024", "needs": "Angel One account; daily sign-in", "limits": "Not confirmed; forum posts say 3 history calls a second",
     "history": "Depth not confirmed", "stream": "Yes", "covers": "NSE, BSE, F&O, MCX", "checked": "Official SDK and a 2024 article; its documentation site refused access", "status": "Adapter written, needs your account"},
    {"name": "Groww Trading API", "cost": "Rs 499 a month plus taxes", "needs": "Groww account and subscription", "limits": "10 calls a second, 300 a minute", "history": "Depth not confirmed", "stream": "Yes",
     "covers": "NSE, BSE, MCX", "checked": "Groww's API documentation", "status": "Not built: paid"},
    {"name": "NSE and BSE files", "cost": "Free", "needs": "Nothing", "limits": "Not stated; QuantX keeps to a few requests at a time", "history": "Daily since before 2017", "stream": "No",
     "covers": "Shares, F&O, bonds, indices, filings", "checked": "Downloaded and compared", "status": "In use"},
    {"name": "Yahoo Finance", "cost": "Free", "needs": "Nothing", "limits": "Unofficial; may change or stop", "history": "Daily 10 years, hourly 2 years", "stream": "No", "covers": "Shares, indices, commodities, currencies",
     "checked": "Downloaded and compared with NSE", "status": "In use"},
]


class NotAllowed(PermissionError):
    pass


@dataclass(frozen=True)
class Quote:
    symbol: str
    last: float
    previous_close: float | None
    bid: float | None
    ask: float | None
    volume: int | None
    traded_at: str
    provider: str
    status: str

    def dict(self):
        return asdict(self)


def age_label(traded: datetime, broker: bool, now: datetime | None = None) -> str:
    """How old the last trade is, stated rather than called live."""
    age = (now or datetime.now(timezone.utc)) - traded
    if age < timedelta(seconds=-60):
        return "time is in the future: do not use"
    if broker and age < timedelta(minutes=1):
        return "under a minute old"
    if age < timedelta(hours=1):
        return f"{max(int(age.total_seconds() // 60), 0)} minutes old" if broker else "delayed"
    return "last close" if age < timedelta(days=5) else "stale"


def _num(x) -> float | None:
    v = pd.to_numeric(x, errors="coerce")
    return float(v) if pd.notna(v) else None


class Free:
    """The default: delayed quotes and bars from Yahoo Finance. No bid or ask."""
    name, broker = "Yahoo Finance (unofficial)", False

    def __init__(self, f: Fetcher | None = None):
        self.f = f or Fetcher()

    def _chart(self, symbol: str, hours: float, **params) -> dict:
        return self.f.get("quotes", f"{YAHOO}v8/finance/chart/{quote(symbol)}.NS", hours=hours, **params).json()["chart"]["result"][0]

    def quotes(self, symbols: list[str]) -> list[Quote]:
        out = []
        for s in symbols:
            m = self._chart(s, 0.02, range="1d", interval="1d")["meta"]
            t = datetime.fromtimestamp(m["regularMarketTime"], timezone.utc)
            out.append(Quote(s, float(m["regularMarketPrice"]), _num(m.get("chartPreviousClose")), None, None, m.get("regularMarketVolume"), t.astimezone(IST).isoformat(timespec="seconds"), self.name, age_label(t, False)))
        return out

    def bars(self, symbol: str, start: datetime, end: datetime, interval: str = "1day") -> pd.DataFrame:
        step = {"1minute": "1m", "5minute": "5m", "1hour": "1h", "1day": "1d"}[interval]
        r = self._chart(symbol, 1, period1=int(start.timestamp()), period2=int(end.timestamp()), interval=step)
        q = r["indicators"]["quote"][0]
        return pd.DataFrame({k: q[k] for k in ("open", "high", "low", "close", "volume")}, pd.to_datetime(r["timestamp"], unit="s", utc=True).tz_convert(IST), dtype=float)


class _Broker:
    broker = True

    def __init__(self, f: Fetcher | None = None, transport=None):
        self.f = f or Fetcher()
        self.http = httpx.Client(headers=HEADERS, timeout=30, transport=transport)      # redirects are not followed, so a key goes only to the listed address

    def _call(self, method: str, url: str, **kw) -> dict:
        if url not in READ_ONLY:
            raise NotAllowed(f"QuantX does not call {url}")
        r = self.http.request(method, url, **kw)
        try:
            j = r.json()
        except ValueError:
            j = {}
        if r.status_code != 200:
            raise RuntimeError(f"{self.name}: HTTP {r.status_code}. The session may have expired; sign in again on the broker's site.")
        return j


class Breeze(_Broker):
    name = "ICICI Direct Breeze"

    def __init__(self, app_key: str, secret_key: str, session: str, **kw):
        super().__init__(**kw)
        self._app, self._secret, self._session, self._token, self._codes = app_key, secret_key, session, None, None

    def _get(self, path: str, body: dict) -> list[dict]:
        if self._token is None:
            j = self._call("GET", BREEZE + "customerdetails", content=json.dumps({"SessionToken": self._session, "AppKey": self._app}), headers={"Content-Type": "application/json"})
            if not j.get("Success"):
                raise RuntimeError("Breeze did not accept the session. Sign in again on ICICI's page; a session lasts one day.")
            self._token = j["Success"]["session_token"]
        text = json.dumps(body, separators=(",", ":"))
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        check = hashlib.sha256((now + text + self._secret).encode()).hexdigest()
        j = self._call("GET", BREEZE + path, content=text, headers={"Content-Type": "application/json", "X-Checksum": "token " + check, "X-Timestamp": now, "X-AppKey": self._app, "X-SessionToken": self._token})
        if j.get("Error") or not j.get("Success"):
            raise RuntimeError(f"Breeze: {str(j.get('Error') or 'empty reply')[:200]}")
        return j["Success"]

    def code(self, symbol: str) -> str:
        """ICICI uses its own short names; its published list maps them to NSE symbols."""
        if self._codes is None:
            with zipfile.ZipFile(io.BytesIO(self.f.get("broker", BREEZE_CODES, hours=24).content)) as z:
                rows = csv.reader(io.StringIO(z.read("NSEScripMaster.txt").decode("utf-8", "replace")), skipinitialspace=True)
                head = next(rows)
                a, b, series = head.index("ShortName"), head.index("ExchangeCode"), head.index("Series")
                self._codes = {r[b]: r[a] for r in rows if len(r) > b and r[series] == "EQ"}
        return self._codes[symbol]

    def quotes(self, symbols: list[str]) -> list[Quote]:
        out = []
        for s in symbols:
            rows = self._get("quotes", {"stock_code": self.code(s), "exchange_code": "NSE", "expiry_date": "", "product_type": "cash", "right": "others", "strike_price": "0"})
            x = next((r for r in rows if r.get("exchange_code") == "NSE"), None)
            if x is None or _num(x.get("ltp")) is None:
                raise RuntimeError(f"Breeze: no NSE price for {s}")
            t = pd.Timestamp(str(x["ltt"]).strip()).to_pydatetime().replace(tzinfo=IST)
            v = _num(x.get("total_quantity_traded"))
            out.append(Quote(s, _num(x["ltp"]), _num(x.get("previous_close")), _num(x.get("best_bid_price")), _num(x.get("best_offer_price")), None if v is None else int(v), t.isoformat(), self.name, age_label(t, True)))
        return out

    def bars(self, symbol: str, start: datetime, end: datetime, interval: str = "1day") -> pd.DataFrame:
        iso = lambda t: t.astimezone(IST).strftime("%Y-%m-%dT%H:%M:%S.000Z")      # the interface labels Indian time with Z
        step = {"1minute": "minute", "5minute": "5minute", "1day": "day"}[interval]
        rows = self._get("historicalcharts", {"interval": step, "from_date": iso(start), "to_date": iso(end), "stock_code": self.code(symbol), "exchange_code": "NSE", "product_type": "Cash"})
        d = pd.DataFrame(rows)
        return d[["open", "high", "low", "close", "volume"]].astype(float).set_axis(pd.to_datetime(d["datetime"]).dt.tz_localize(IST))


class Angel(_Broker):
    name = "Angel One SmartAPI"

    def __init__(self, api_key: str, auth_token: str, **kw):
        super().__init__(**kw)
        self._codes = None
        # Angel One asks for these addresses; QuantX sends placeholders rather than details of this computer.
        self._headers = {"Content-Type": "application/json", "Accept": "application/json", "Authorization": f"Bearer {auth_token}", "X-PrivateKey": api_key, "X-UserType": "USER", "X-SourceID": "WEB",
                         "X-ClientLocalIP": "127.0.0.1", "X-ClientPublicIP": "127.0.0.1", "X-MACAddress": "00:00:00:00:00:00"}

    def _post(self, path: str, body: dict):
        j = self._call("POST", ANGEL + path, json=body, headers=self._headers)
        if not j.get("status") or j.get("data") is None:
            raise RuntimeError(f"Angel One: {str(j.get('message') or 'empty reply')[:200]}")
        return j["data"]

    def code(self, symbol: str) -> str:
        if self._codes is None:
            rows = self.f.get("broker", ANGEL_CODES, hours=24).json()
            self._codes = {x["symbol"][:-3]: x["token"] for x in rows if x["exch_seg"] == "NSE" and x["symbol"].endswith("-EQ")}
        return self._codes[symbol]

    def quotes(self, symbols: list[str]) -> list[Quote]:
        want, out = {self.code(s): s for s in symbols}, []
        tokens = list(want)
        for i in range(0, len(tokens), 50):
            for x in self._post("market/v1/quote", {"mode": "FULL", "exchangeTokens": {"NSE": tokens[i:i + 50]}})["fetched"]:
                t = pd.Timestamp(x["exchTradeTime"]).to_pydatetime().replace(tzinfo=IST)
                best = lambda side: _num((x.get("depth", {}).get(side) or [{}])[0].get("price"))
                v = _num(x.get("tradeVolume"))
                out.append(Quote(want[str(x["symbolToken"])], _num(x["ltp"]), _num(x.get("close")), best("buy"), best("sell"), None if v is None else int(v), t.isoformat(), self.name, age_label(t, True)))
        return out

    def bars(self, symbol: str, start: datetime, end: datetime, interval: str = "1day") -> pd.DataFrame:
        step = {"1minute": "ONE_MINUTE", "5minute": "FIVE_MINUTE", "1hour": "ONE_HOUR", "1day": "ONE_DAY"}[interval]
        rows = self._post("historical/v1/getCandleData", {"exchange": "NSE", "symboltoken": self.code(symbol), "interval": step, "fromdate": f"{start.astimezone(IST):%Y-%m-%d %H:%M}", "todate": f"{end.astimezone(IST):%Y-%m-%d %H:%M}"})
        d = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])
        return d.drop(columns="time").astype(float).set_axis(pd.to_datetime(d["time"]))


KINDS = {"breeze": (Breeze, ("app_key", "secret_key", "session")), "angel": (Angel, ("api_key", "auth_token"))}


def connect(path: Path = CONFIG, f: Fetcher | None = None, transport=None):
    """The configured broker, or the free default when nothing is configured."""
    if not path.exists():
        return Free(f)
    c = json.loads(path.read_text(encoding="utf-8-sig"))
    if c.get("provider") not in KINDS:
        raise ValueError(f"provider must be one of {', '.join(KINDS)}")
    cls, need = KINDS[c["provider"]]
    if lacking := [k for k in need if not c.get(k)]:
        raise ValueError(f"{path.name} is missing: {', '.join(lacking)}")
    return cls(**{k: c[k] for k in need}, f=f, transport=transport)


def compare(quotes: list[Quote], closes: pd.Series) -> list[dict]:
    """Each quote beside the exchange's official close, flagged when they are too far apart to trust."""
    out = []
    for q in quotes:
        base = closes.get(q.symbol)
        gap = None if base is None or not base > 0 else q.last / base - 1
        out.append(q.dict() | {"official_close": None if base is None else float(base), "gap": gap, "suspect": gap is None or abs(gap) > 0.2})
    return out

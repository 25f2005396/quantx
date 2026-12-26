"""Futures contracts, each kept separate from its first day to its last, with only what NSE's files can prove about them.

  Prices       A contract that did not trade has no open, high or low that day; NSE repeats old numbers or zeros there. Its
               settlement price is still official, and is what gains and losses are paid on.
               Some contracts show trades but no open, high or low: agreed outside the quoted market. Nobody could have
               counted on those prices, so such a day counts as not traded.
  Lot size     Stated since July 2024. Before that it is worked out: it must divide every open interest of the contract, and
               value traded / contracts / lot must lie between the day's low and high (on 95% of days, since trades agreed
               outside the quoted market are in the value). Only one number may satisfy both. Otherwise the lot is unknown
               and the contract is not traded.
  Adjustments  A lot can change during a contract's life. If the price moved the other way by as much, a split, bonus or
               rights issue was adjusted for and positions were multiplied. If the price did not move, NSE only made
               the lot smaller and positions stayed as they were.
  Expiry       As labelled each day. NSE has moved expiry days of listed contracts; where one label disappears and another
               appears with the open interest carried over, they are one contract.

No price is filled in, and no series is joined across contracts.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from ..nse_futures import DIR
from ..universe import RENAMED

CACHE = DIR / "contracts.pkl"
VERSION = 2


def _read(path) -> pd.DataFrame:
    return pd.read_csv(path, keep_default_na=False, na_values=[""]).assign(date=path.name[:10])


def read() -> pd.DataFrame:
    """Every stored row, as published."""
    files = sorted((DIR / "daily").glob("*.csv.gz"))
    if not files:
        raise FileNotFoundError("No futures data yet. Run: python -m quantx.nse_futures")
    with ProcessPoolExecutor(4) as pool:
        d = pd.concat(pool.map(_read, files, chunksize=100), ignore_index=True)
    return d.sort_values(["symbol", "expiry", "date"], ignore_index=True)


def moved(d: pd.DataFrame) -> dict[tuple[str, str], str]:
    """(symbol, old expiry) -> new expiry, for contracts whose expiry day NSE changed. The proof is open interest: the new
    label's figure less its change on its first day equals the old label's last figure."""
    days = sorted(d["date"].unique())
    after = dict(zip(days, days[1:]))
    g = d.groupby(["symbol", "expiry"])
    first, last = d.loc[g["date"].idxmin()], d.loc[g["date"].idxmax()]
    gone = last[(last["date"] < last["expiry"]) & (last["date"] < days[-1])]
    began = {k: x for k, x in first.assign(base=first["oi"] - first["oi_change"]).groupby(["symbol", "date"])}
    out = {}
    for x in gone.itertuples():
        near = began.get((x.symbol, after[x.date]))
        if near is None:
            continue
        near = near[(pd.to_datetime(near["expiry"]) - pd.Timestamp(x.expiry)).abs() <= pd.Timedelta(days=7)]
        if len(near) == 1 and (near["base"].iloc[0] == x.oi):
            out[x.symbol, x.expiry] = near["expiry"].iloc[0]
    return out


def lot_of(oi: np.ndarray, contracts: np.ndarray, value: np.ndarray, high: np.ndarray, low: np.ndarray) -> float:
    """The one lot size that divides every open interest and fits the value traded on at least 95% of days, or NaN. Two
    sizes that fit equally well prove nothing."""
    t = (contracts > 0) & (low > 0) & (value > 0)
    if not t.any():
        return np.nan
    each, slack = value[t] / contracts[t], 1000.0 / value[t] + 1e-6       # old files round value to Rs 1,000
    lo, hi = each / high[t] * (1 - slack), each / low[t] * (1 + slack)
    g = int(np.gcd.reduce(oi.astype(np.int64)))
    near = range(max(int(np.quantile(lo, 0.02)), 1), int(np.quantile(hi, 0.98)) + 2)
    fits = sorted(((float(((lo <= n) & (n <= hi)).mean()), n) for n in near if g % n == 0), reverse=True)
    if not fits or fits[0][0] < 0.95 or len(fits) > 1 and fits[1][0] == fits[0][0]:
        return np.nan
    return float(fits[0][1])


def changes(d: pd.DataFrame) -> pd.DataFrame:
    """For each row, whether the contract's lot changed that morning (`cut`) and whether the price says positions were
    multiplied too (`event`)."""
    same = d["id"] == d["id"].shift()
    g = [d["symbol"], d["date"]]
    # 1. What a contract was worth, against its price: roughly the lot, on days it was quoted.
    q = d.loc[d["quoted"], ["id", "value", "contracts", "high", "low"]]
    size = q["value"] / q["contracts"] / ((q["high"] + q["low"]) / 2)
    by = size.groupby(q["id"])
    jump = size / by.shift(1)
    stays = (by.shift(-1) / size).fillna(1.0).sub(1).abs() < 0.04
    jump = jump.where((jump - 1).abs() > 0.04).where(stays).reindex(d.index)
    # 2. Open interest that does not carry over, in the same proportion for every contract of the share.
    base, before = (d["oi"] - d["oi_change"]).astype(float), d["oi"].shift().where(same).astype(float)
    f = (base / before).where((before > 0) & (base > 0))
    usual = ((f - 1).abs() > 1e-9).where(f.notna()).groupby(d["date"]).transform("mean") < 0.05     # on some days it is off everywhere
    even = f.groupby(g).transform("max") / f.groupby(g).transform("min") - 1 < 0.002
    f = f.groupby(g).transform("median").where(even & usual & (f.groupby(g).transform("count") >= 2))
    f = f.where((f - 1).abs() > 0.005)
    # 3. What the price did.
    fell = (d["settle"].shift().where(same) / d["settle"]).where(d["settle"] > 0).groupby(g).transform("median")
    told = jump.groupby(g).transform("median").fillna(f)
    event = ((fell / told - 1).abs() < 0.15) & ((fell - 1).abs() > (told - 1).abs() / 3) & ((told > 1) == (fell > 1)) & told.notna()
    return pd.DataFrame({"cut": same & (event | jump.notna()), "event": same & event, "stated": f})


def build(d: pd.DataFrame) -> pd.DataFrame:
    """Adds: `id`, one per contract; `quoted`, whether it could be bought; `proven`, the lot size; `factor`, what positions
    were multiplied by that morning, NaN if they were and it is not known by how much. `symbol` becomes today's ticker, so
    a contract goes on through a change of name; the one it was listed under is kept in `listed`."""
    d = d.assign(listed=d["symbol"], symbol=d["symbol"].map(lambda s: RENAMED.get(s, s)))
    d = d.sort_values(["symbol", "expiry", "date"], ignore_index=True)
    to = moved(d)
    final = d["expiry"].to_numpy(object).copy()
    for (s, e), new in to.items():
        while (s, new) in to and to[s, new] != new:
            new = to[s, new]
        final[((d["symbol"] == s) & (d["expiry"] == e)).to_numpy()] = new
    d["last_day"] = final
    d["id"] = d["symbol"] + " " + d["last_day"]
    d = d.sort_values(["id", "date"], ignore_index=True)
    d["quoted"] = (d["contracts"] > 0) & (d["low"] > 0) & (d["open"] > 0)
    c = changes(d)
    piece = c["cut"].groupby(d["id"]).cumsum()
    lots = {k: lot_of(*(x[n].to_numpy(float) for n in ("oi", "contracts", "value", "high", "low"))) for k, x in d.groupby([d["id"], piece])}
    d["proven"] = [lots[k] for k in zip(d["id"], piece)]
    grew = (d["proven"] / d["proven"].shift()).where(c["event"])
    known = grew.fillna(c["stated"].where(c["event"])).groupby([d["symbol"], d["date"]])
    agreed = known.transform("median").where(known.transform("max") / known.transform("min") - 1 < 0.01)
    d["factor"] = agreed.where(c["event"], 1.0)
    # A contract is used only if its lot is known on every day and every adjustment is known.
    d.loc[(d["factor"].isna() | d["proven"].isna()).groupby(d["id"]).transform("any"), "proven"] = np.nan
    d["share"] = d["symbol"]
    return d


def load() -> pd.DataFrame:
    """The contract table, built once and kept until a file is added or replaced."""
    files = sorted((DIR / "daily").glob("*.csv.gz"))
    key = (VERSION, len(files), sum(f.stat().st_size for f in files), files[-1].name if files else "")
    if CACHE.exists():
        have, t = pd.read_pickle(CACHE)
        if have == key:
            return t
    t = build(read())
    tmp = CACHE.with_suffix(".tmp")
    pd.to_pickle((key, t), tmp)
    tmp.replace(CACHE)
    return t


# --- trading them

MARGIN = {"sigmas": 6.0, "days": 2, "least": 0.142, "extreme": 0.035, "decay": 0.995}
ROLL = 5


def margin_rates(close: pd.DataFrame) -> pd.DataFrame:
    """Margin on a stock future as a fraction of its value, at each close: six daily standard deviations scaled to two days,
    at least 14.2%, plus 3.5%. That is SEBI's rule since 2020 (master circular of October 2023, 3.2.1 and 3.2.3). Applied to
    earlier years it is stricter than what was charged. Volatility is the exponentially weighted one SEBI names, of the
    share's adjusted closes. Not included: the extra margin in the last days before delivery, extra margin for illiquid
    shares, and what brokers add."""
    r = np.log(close.ffill()).diff()
    sigma = np.sqrt((r ** 2).ewm(alpha=1 - MARGIN["decay"], min_periods=60).mean())
    scan = (np.exp(MARGIN["sigmas"] * sigma) - 1) * np.sqrt(MARGIN["days"])
    return scan.clip(lower=MARGIN["least"]) + MARGIN["extreme"]


def sessions_left(day: str, last: str) -> int:
    """Weekdays until the last day. Holidays in between are not known to the rule, so it may roll a session early."""
    return int(np.busday_count(day, last))


def adjusted_payouts(table: pd.DataFrame, traded, least: float = 0.02) -> pd.DataFrame:
    """The payouts for which NSE lowered futures prices, so that holders lost nothing: date x share, in rupees.

    Ordinary dividends are not adjusted for, and the future trades below the share by the coming dividend. For large ones it
    does not, since the adjustment is known to come. The evening before the ex-date therefore tells which it was: a nearest
    future less than half the payout below the share means adjusted. Payouts under 2% are never adjusted (SEBI, June 2022).
    Read this way the prices show a limit of about 10% until 2018 and 5% until 2022. A rights issue is left out here where
    positions were multiplied for it, or it would count twice."""
    out = pd.DataFrame(0.0, traded.close.index, traded.close.columns)
    t = table[(table["kind"] == "stock") & table["share"].isin(out.columns)].sort_values("last_day").drop_duplicates(["share", "date"])
    near = dict(zip(zip(t["share"], t["date"]), zip(t["settle"], t["last_day"])))
    multiplied = set(zip(t.loc[t["factor"] != 1, "share"], t.loc[t["factor"] != 1, "date"]))
    big = traded.payout.where(traded.payout >= least * traded.close.shift()).stack().dropna()
    for (d, s), each in big.items():
        if (s, str(d.date())) in multiplied and traded.split.at[d, s] == 1:
            continue
        i = out.index.get_loc(d)
        got = near.get((s, str(out.index[i - 1].date())))
        if got and got[1] >= str(d.date()) and got[0] - traded.close[s].iloc[i - 1] > -each / 2:
            out.loc[d, s] = each
    return out


class Contracts:
    """The contract table in the shape the simulator trades, for the shares and days that are wanted."""

    def __init__(self, table: pd.DataFrame, panel, shares: list[str], roll: int = ROLL):
        t = table[(table["kind"] == "stock") & table["share"].isin(shares)]
        t = t[t["date"].isin({str(d.date()) for d in panel.dates})]
        self.roll, self.panel = roll, panel
        # What could be known at each close: the expiry as labelled that day, and the lot.
        self.menu: dict[tuple[str, str], list] = {}
        for x in t.sort_values("expiry")[["share", "date", "expiry", "id", "proven", "quoted"]].itertuples(index=False):
            self.menu.setdefault((x.share, x.date), []).append((x.expiry, x.id, x.proven, x.quoted))
        self.t = t
        self.share = dict(zip(t["id"], t["share"]))

    def pick(self, share: str, day: str) -> tuple[str, int] | None:
        """The nearest contract that is not about to expire, if it traded that day and its lot is known."""
        for expiry, cid, lot, traded in self.menu.get((share, day), []):
            if sessions_left(day, expiry) > self.roll:
                return (cid, int(lot)) if np.isfinite(lot) and traded else None
        return None

    def ends(self, cid: str, day: str) -> int:
        return min((sessions_left(day, e) for e, c, _, _ in self.menu.get((self.share[cid], day), []) if c == cid), default=0)

    def market(self, ids: list[str], payouts: pd.DataFrame | None = None) -> dict:
        """Panel, traded prices, lots, instruments and margin rates for these contracts."""
        from ..data import Panel
        from .account import FUTURE
        from .engine import Instrument
        from .traded import Traded
        p, t = self.panel, self.t[self.t["id"].isin(ids)]
        t = t.assign(d=pd.to_datetime(t["date"]))
        wide = lambda x: x.reindex(index=p.dates, columns=ids)
        frame = lambda c: wide(t.pivot(index="d", columns="id", values=c)).astype(float)
        did = frame("quoted") > 0
        lot, factor = frame("proven"), frame("factor").fillna(1.0)
        settle = frame("settle")
        raw = {c: frame(c).where(did) for c in ("open", "high", "low")}
        paid = pd.DataFrame(0.0, p.dates, ids)
        if payouts is not None:
            for c in ids:
                paid[c] = payouts[self.share[c]].where(settle[c].notna(), 0.0)
        # Adjusted prices are only for volatility and signals; gains are worked out on the published ones.
        back = factor.iloc[::-1].cumprod().iloc[::-1].shift(-1).fillna(1.0)
        adj = lambda x: x / back
        names = pd.Series(self.share)
        panel = Panel(adj(raw["open"]), adj(raw["high"]), adj(raw["low"]), adj(settle), frame("contracts") * lot, frame("value"), did,
                      names.reindex(ids).map(p.sector), p.index, p.slug, p.breadth, p.cash)
        first = lot.apply(lambda x: x.dropna().iloc[0] if x.notna().any() else np.nan)
        rates = margin_rates(p.close)[names.reindex(ids)].set_axis(ids, axis=1)
        last = t.groupby("id")["last_day"].first()
        end = t.groupby("id")["date"].max()          # a contract withdrawn early is settled on the day it was last listed
        done = str(p.dates[-1].date())
        return {"panel": panel, "traded": Traded(raw["open"], raw["high"], raw["low"], settle, frame("contracts") * lot, factor, paid),
                "lots": lot, "margins": rates,
                "instruments": {c: Instrument(FUTURE, int(first[c]), last[c] if end[c] >= done else min(last[c], end[c])) for c in ids if np.isfinite(first[c])}}


def usable(contracts: Contracts, panel) -> pd.DataFrame:
    """Date x share: whether the share had a contract that could be bought that day under the rules above."""
    out = pd.DataFrame(False, panel.dates, panel.symbols)
    for s, day in {(s, d) for s, d in contracts.menu if s in out.columns}:
        if contracts.pick(s, day):
            out.at[pd.Timestamp(day), s] = True
    return out


class Book:
    """Holds share weights through futures. A new weight becomes the nearest whole number of lots of the nearest contract
    not about to expire. When that contract comes close to its last day, the same number of shares is sold in it and
    bought in the next, as two orders at two prices. If the next cannot be traded, the old one is kept and tried again."""

    def __init__(self, weights: pd.DataFrame, contracts: Contracts):
        self.rows = {d: i for i, d in enumerate(weights.index)}
        self.shares, self.values, self.c = list(weights.columns), weights.to_numpy(float), contracts
        self.missed: list[tuple[str, str, str]] = []
        self.rolled: set[str] = set()

    def on_close(self, view):
        from .orders import Target
        day, i = str(view.date.date()), self.rows[view.date]
        row, book, changed = self.values[i], dict(view.held), False
        if not np.isnan(row).all():
            changed, old, book = True, book, {}
            for s, w in zip(self.shares, row):
                if not (np.isfinite(w) and w):
                    continue
                got = self.c.pick(s, day)
                if got is None or got[0] not in view.prices:
                    self.missed.append((day, s, "no contract with a known lot traded that day"))
                    # What is already held in this share is kept: there is nothing to replace it with.
                    book |= {c: q for c, q in old.items() if self.c.share[c] == s and q * w > 0}
                    continue
                cid, lot = got
                n = round(w * view.equity / view.prices[cid] / lot)
                if n:
                    book[cid] = n * lot
                else:
                    self.missed.append((day, s, "one lot is more than twice the amount wanted"))
        else:
            for c, q in view.held.items():
                if self.c.ends(c, day) > self.c.roll or view.waiting.get(c):
                    continue
                got = self.c.pick(self.c.share[c], day)
                if got is None or got[0] == c:
                    self.missed.append((day, self.c.share[c], "no next contract to roll into"))
                    continue
                cid, lot = got
                del book[c]
                if n := round(q / lot):
                    book[cid] = book.get(cid, 0) + n * lot
                self.rolled.add(c)
                changed = True
        return Target({}, "futures book", units=book) if changed else []

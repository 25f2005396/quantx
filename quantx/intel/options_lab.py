"""Index option structures tested on NSE's own closing prices, one trade per monthly expiry since 2017.

Each trade is entered at the close of the first session after an expiry, in the next monthly contract, and held to
expiry, where it settles at the index close. Trades never overlap, so each month is one independent result. Prices
are official closes, not quotes, so a half-spread is assumed. Nothing here depends on a forecast of direction.
"""
from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd

from ..risk import ANN
from ..validation import block_score
from .assess import Assessment, ruling
from .sources import DIR, NSE, Fetcher, stamp

STORE = DIR / "options"
FIRST = pd.Timestamp("2017-01-02")
NEW_FORMAT = pd.Timestamp("2024-07-08")
SYMBOLS = {"NIFTY": "^NSEI", "BANKNIFTY": "^NSEBANK"}
LOT = {"NIFTY": 65, "BANKNIFTY": 30}     # December 2026; it only sets the share of the flat Rs 20 brokerage
COLUMNS = ["symbol", "expiry", "strike", "kind", "close", "volume", "oi"]


@dataclass(frozen=True)
class OptionCosts:
    """2026 rates (zerodha.com/charges), applied to all history. half_spread is an assumption: 1% of premium plus one tick."""
    stt_sell: float = 0.0015
    stt_exercise: float = 0.0015
    exchange: float = 0.0003553
    sebi: float = 1e-6
    stamp_buy: float = 0.00003
    brokerage: float = 20.0
    gst: float = 0.18
    half_spread: float = 0.01
    tick: float = 0.05

    def entry(self, premium: float, qty: int, lot: int) -> float:
        fee = premium * (self.exchange + self.sebi) + self.brokerage / lot
        tax = premium * (self.stamp_buy if qty > 0 else self.stt_sell)
        return abs(qty) * (fee * (1 + self.gst) + tax + premium * self.half_spread + self.tick)

    def exercise(self, intrinsic: float, qty: int) -> float:
        return qty * intrinsic * self.stt_exercise if qty > 0 else 0.0


COSTS = OptionCosts()
# Legs: (quantity, call or put, strike distance from the money in units of the straddle price, which is roughly the expected move)
STRUCTURES = {
    "BUY CALL": [(1, "CE", 0)],
    "BUY PUT": [(1, "PE", 0)],
    "SELL CALL": [(-1, "CE", 0)],
    "SELL PUT": [(-1, "PE", 0)],
    "BULL CALL SPREAD": [(1, "CE", 0), (-1, "CE", 1)],
    "BEAR PUT SPREAD": [(1, "PE", 0), (-1, "PE", -1)],
    "IRON CONDOR": [(-1, "CE", 1), (1, "CE", 2), (-1, "PE", -1), (1, "PE", -2)],
    "IRON BUTTERFLY": [(-1, "CE", 0), (1, "CE", 1), (-1, "PE", 0), (1, "PE", -1)],
}
# Each structure is also tested only when a simple condition known at entry favours it.
WHEN = {"BUY CALL": "up", "SELL PUT": "up", "BULL CALL SPREAD": "up", "BUY PUT": "down", "SELL CALL": "down", "BEAR PUT SPREAD": "down",
        "IRON CONDOR": "rich", "IRON BUTTERFLY": "rich"}
WORDS = {"up": "index above its 200-day average", "down": "index below its 200-day average", "rich": "options price in more movement than the last 20 sessions showed"}


def url(day: pd.Timestamp) -> str:
    if day >= NEW_FORMAT:
        return f"{NSE}fo/BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
    m = day.strftime("%b").upper()
    return f"{NSE}historical/DERIVATIVES/{day.year}/{m}/fo{day:%d}{m}{day.year}bhav.csv.zip"


def trim(content: bytes) -> pd.DataFrame:
    """Index options only, in one layout for both of NSE's file formats."""
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        d = pd.read_csv(z.open(z.namelist()[0]), low_memory=False)
    if "TckrSymb" in d:
        d = d[["TckrSymb", "XpryDt", "StrkPric", "OptnTp", "ClsPric", "TtlTradgVol", "OpnIntrst"]]
    else:
        d = d[["SYMBOL", "EXPIRY_DT", "STRIKE_PR", "OPTION_TYP", "CLOSE", "CONTRACTS", "OPEN_INT"]]
    d = d.set_axis(COLUMNS, axis=1)
    d = d[d["symbol"].isin(SYMBOLS) & d["kind"].isin(["CE", "PE"])].copy()
    d["expiry"] = pd.to_datetime(d["expiry"], format="mixed", dayfirst=False).dt.normalize()
    return d.reset_index(drop=True)


def snapshot(f: Fetcher, day: pd.Timestamp) -> pd.DataFrame:
    """One session's index options; the trimmed copy is kept for good because closing prices do not change."""
    STORE.mkdir(parents=True, exist_ok=True)
    p = STORE / f"{day:%Y-%m-%d}.csv.gz"
    if not p.exists():
        r = f.http.get(url(day))
        if r.status_code != 200:
            raise RuntimeError(f"NSE options file for {day.date()}: HTTP {r.status_code}")
        tmp = p.with_suffix(".tmp")
        trim(r.content).to_csv(tmp, index=False, compression="gzip")
        tmp.replace(p)
    return pd.read_csv(p, parse_dates=["expiry"], compression="gzip")


def monthly(d: pd.DataFrame, day: pd.Timestamp) -> pd.Timestamp | None:
    """The monthly contract: the most widely held expiry 18 to 45 days away."""
    x = d[(d["expiry"] - day).dt.days.between(18, 45)]
    return None if x.empty else x.groupby("expiry")["oi"].sum().idxmax()


def build(d: pd.DataFrame, spot: float) -> dict | None:
    """Strikes and prices for every structure from one expiry's chain. Only options that traded are used, and a
    strike more than 0.75% of the index from its target is refused rather than substituted."""
    px = d[(d["volume"] > 0) & (d["close"] > 0)].drop_duplicates(["strike", "kind"]).pivot(index="strike", columns="kind", values="close")
    if not {"CE", "PE"} <= set(px.columns):
        return None
    both = px.dropna()
    if both.empty:
        return None
    k0 = float(both.index[np.argmin(np.abs(both.index.to_numpy() - spot))])
    move = float(both.loc[k0].sum())
    if abs(k0 / spot - 1) > 0.0075 or abs(k0 + both.at[k0, "CE"] - both.at[k0, "PE"] - spot) / spot > 0.02:
        return None      # nothing near the money, or call and put closes from different moments
    out = {"atm": k0, "move": move / spot, "legs": {}}
    for name, legs in STRUCTURES.items():
        got = []
        for q, kind, dist in legs:
            s = px[kind].dropna()
            want = k0 + dist * move
            k = float(s.index[np.argmin(np.abs(s.index.to_numpy() - want))])
            if abs(k - want) > 0.0075 * spot:
                break
            got.append({"qty": q, "kind": kind, "strike": k, "price": float(s[k])})
        else:
            if len({(g["kind"], g["strike"]) for g in got}) == len(got):
                out["legs"][name] = got
    return out


def intrinsic(leg: dict, s):
    return np.maximum(s - leg["strike"], 0) if leg["kind"] == "CE" else np.maximum(leg["strike"] - s, 0)


def outcome(legs: list[dict], final: float, lot: int, c: OptionCosts = COSTS) -> tuple[float, float]:
    """Profit in index points at expiry, before and after costs."""
    gross = sum(g["qty"] * (intrinsic(g, final) - g["price"]) for g in legs)
    cost = sum(c.entry(g["price"], g["qty"], lot) + c.exercise(float(intrinsic(g, final)), g["qty"]) for g in legs)
    return float(gross), float(gross - cost)


def profile(legs: list[dict], lot: int, c: OptionCosts = COSTS) -> dict:
    """Most it can make and lose per unit after costs, and where it breaks even. None means without limit."""
    ks = sorted({g["strike"] for g in legs})
    grid = [0.0, *ks, ks[-1] * 3]
    v = [outcome(legs, s, lot, c)[1] for s in grid]
    slope = sum(g["qty"] for g in legs if g["kind"] == "CE")
    even = [grid[i] - v[i] * (grid[i + 1] - grid[i]) / (v[i + 1] - v[i]) for i in range(len(grid) - 1) if v[i] * v[i + 1] < 0]
    return {"max_profit": None if slope > 0 else max(v[:-1]), "max_loss": None if slope < 0 else min(v[:-1]), "breakeven": even,
            "cost": sum(c.entry(g["price"], g["qty"], lot) for g in legs), "premium": -sum(g["qty"] * g["price"] for g in legs)}


def history(f: Fetcher, index: pd.DataFrame, say=lambda _: None) -> pd.DataFrame:
    """One row per index, month and structure. index: daily closes with columns named as in SYMBOLS' values."""
    days, rows = index.index, []
    trend = index / index.rolling(200).mean() - 1
    vol = index.pct_change().rolling(20).std()
    i = int(days.searchsorted(FIRST))
    while i < len(days):
        day = days[i]
        d = snapshot(f, day)
        ends = []
        for sym, col in SYMBOLS.items():
            x = d[d["symbol"] == sym]
            end = monthly(x, day)
            if end is None:
                continue
            ends.append(end)
            at = int(days.searchsorted(end, side="right")) - 1       # a holiday on the day moves expiry to the session before
            if end > days[-1]:
                continue
            spot, final = float(index[col].iloc[i]), float(index[col].iloc[at])
            b = build(x[x["expiry"] == end], spot)
            if not b:
                continue
            usual = vol[col].iloc[i] * np.sqrt(at - i) * np.sqrt(2 / np.pi)      # what a straddle would be worth at the recent pace
            up = trend[col].iloc[i]
            state = {"up": up > 0, "down": up <= 0, "rich": b["move"] > usual} if np.isfinite(up) else {}
            for name, legs in b["legs"].items():
                g, n = outcome(legs, final, LOT[sym])
                rows.append({"symbol": sym, "structure": name, "entry": day, "expiry": end, "gross": g / spot, "net": n / spot, "favoured": bool(state.get(WHEN[name], False))})
        if not ends:
            i += 1        # no monthly contract in range; try the next session
            continue
        say(f"{day.date()} to {max(ends).date()}")
        i = max(i + 1, int(days.searchsorted(max(ends), side="right")))
    return pd.DataFrame(rows)


def summarise(h: pd.DataFrame) -> list[dict]:
    out = []
    for (sym, name), g in h.groupby(["symbol", "structure"], sort=False):
        for label, x in (("Every month", g), (f"Only with {WORDS[WHEN[name]]}", g[g["favoured"]])):
            net = x["net"].to_numpy()
            score = block_score(net, 1) if len(net) else None
            action, why = ruling(float(net.mean()) if len(net) else None, score, len(net))
            out.append({"symbol": sym, "structure": name, "when": label, "trades": len(net), "gross": float(x["gross"].mean()) if len(net) else None,
                        "net": float(net.mean()) if len(net) else None, "score": score, "won": float((net > 0).mean()) if len(net) else None,
                        "worst": float(net.min()) if len(net) else None, "best": float(net.max()) if len(net) else None, "passes": action == "BUY", "why": why})
    return out


def favoured_now(name: str, state: dict) -> bool:
    return bool(state.get(WHEN[name], False))


def current(d: pd.DataFrame, day: pd.Timestamp, index: pd.DataFrame, results: list[dict], st: dict) -> tuple[list[dict], list[Assessment]]:
    """Today's contract for each structure, with its limits and what the same trade has done before."""
    rows, out = [], []
    for sym, col in SYMBOLS.items():
        x = d[d["symbol"] == sym]
        end = monthly(x, day)
        spot = float(index[col].loc[:day].iloc[-1])
        b = build(x[x["expiry"] == end], spot) if end is not None else None
        if not b:
            continue
        s = index[col].loc[:day]
        left = int(np.busday_count(day.date(), end.date()))
        usual = float(s.pct_change().tail(20).std() * np.sqrt(left) * np.sqrt(2 / np.pi))
        up = s.iloc[-1] / s.tail(200).mean() - 1
        state = {"up": up > 0, "down": up <= 0, "rich": b["move"] > usual}
        passed = []
        for name, legs in b["legs"].items():
            p = profile(legs, LOT[sym])
            past = [r for r in results if r["symbol"] == sym and r["structure"] == name]
            ok = any(r["passes"] and (r["when"] == "Every month" or favoured_now(name, state)) for r in past)
            if p["max_loss"] is None:
                ok = False      # a loss without limit is never recommended, whatever the record
            rows.append({"symbol": sym, "structure": name, "expiry": str(end.date()), "legs": legs, "spot": spot, "lot": LOT[sym], **p, "passes": ok,
                         "favoured": favoured_now(name, state), "record": past[0] if past else None})
            if ok:
                passed.append(name)
        best = max((r for r in results if r["symbol"] == sym and r["net"] is not None), key=lambda r: r["score"] if r["score"] == r["score"] else -9, default=None)
        out.append(Assessment(
            "Futures and options", f"{sym} monthly options, {end.date()}", f"{(end - day).days} days, held to expiry", passed[0] if passed else "NO-TRADE",
            f"{', '.join(passed)} passed the test." if passed else f"None of {len(STRUCTURES)} structures has a tested edge with a limited loss.",
            support=[f"The at-the-money straddle costs {b['move']:.1%} of the index; at the recent pace it would be worth about {usual:.1%}."],
            against=[] if passed or not best else [f"The strongest record, {best['structure'].lower()} ({best['when'].lower()}), averaged {best['net']:+.2%} of index value a month over {best['trades']} months. {best['why']}"],
            uncertainty="Closing prices can differ from what you could trade at. The half-spread is assumed to be 1% of premium.",
            costs="Brokerage, STT, exchange fees, GST, stamp duty and the assumed spread are included.", entry_exit="Tested as: enter at the close after an expiry, hold to the next monthly expiry.",
            invalid_if="Margin cannot be kept to expiry, or a position has to be closed early.", stamps=[st]))
    return rows, out

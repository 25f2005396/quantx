"""Index and stock options from NSE's end-of-day file: implied volatility, positioning, expected range.

The forward price comes from put-call parity at the strikes nearest the money, so no dividend or rate guess enters.
This describes what options price in. Trading structures are tested in options_lab.
"""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from ..options import greeks, implied_vol
from ..risk import ANN
from .assess import Assessment
from .sources import stamp


def chain(fo: pd.DataFrame, symbol: str, day: datetime, rate: float, expiry: int = 0) -> dict | None:
    """Summary of one underlying at its nearest expiry with at least two days left, or a later one."""
    d = fo[(fo["TckrSymb"] == symbol) & fo["OptnTp"].isin(["CE", "PE"])]
    if d.empty:
        return None
    today = pd.Timestamp(day.date())
    left = (pd.to_datetime(d["XpryDt"]) - today).dt.days
    ends = sorted(left[left >= 2].unique())
    if len(ends) <= expiry:
        return None
    days = int(ends[expiry])
    d = d[left == days]
    spot, T = float(d["UndrlygPric"].iloc[0]), days / 365
    traded = d[(d["TtlTradgVol"] > 0) & (d["ClsPric"] > 0)].pivot_table(index="StrkPric", columns="OptnTp", values="ClsPric")
    if not {"CE", "PE"} <= set(traded.columns):
        return None
    both = traded.dropna()
    near = both.iloc[np.argsort(np.abs(both.index.to_numpy() - spot))[:5]]
    if len(near) < 3:
        return None
    grow = np.exp(rate * T)
    fwd = float(np.median(near.index.to_numpy() + grow * (near["CE"] - near["PE"]).to_numpy()))
    if abs(fwd / spot - 1) > 0.05:
        return None      # closes from different times of day; not usable
    s0 = fwd / grow      # prices the forward exactly with no separate dividend
    k0 = float(both.index[np.argmin(np.abs(both.index.to_numpy() - fwd))])

    def iv(strike: float) -> float | None:
        call = strike >= fwd     # out-of-the-money side, where prices are mostly time value
        px = traded["CE" if call else "PE"].get(strike, np.nan)
        try:
            v = implied_vol(float(px), s0, float(strike), T, rate, 0.0, call) if np.isfinite(px) else np.nan
        except ValueError:
            v = np.nan
        return float(v) if np.isfinite(v) else None

    smile = [{"strike": float(k), "iv": iv(k)} for k in traded.index if 0.9 < k / fwd < 1.1]
    smile = [x for x in smile if x["iv"]]
    atm = [x["iv"] for x in sorted(smile, key=lambda x: abs(x["strike"] - fwd))[:4]]
    if len(atm) < 3:
        return None
    at = lambda m: min(smile, key=lambda x: abs(x["strike"] / fwd - m))["iv"]
    oi = d.pivot_table(index="StrkPric", columns="OptnTp", values="OpnIntrst", aggfunc="sum").fillna(0)
    straddle = float(both.loc[k0].sum()) / spot
    return {"symbol": symbol, "expiry": str((today + pd.Timedelta(days=days)).date()), "days": days, "spot": spot, "forward": fwd,
            "atm_iv": float(np.median(atm)), "skew": at(0.95) - at(1.05), "straddle": straddle,
            "put_call_oi": float(oi["PE"].sum() / oi["CE"].sum()) if oi["CE"].sum() else None,
            "weekdays": int(np.busday_count(today.date(), (today + pd.Timedelta(days=days)).date())),
            "most_calls": float(oi["CE"].idxmax()), "most_puts": float(oi["PE"].idxmax()), "smile": smile}


def position_greeks(legs: list[dict], spot: float, days: int, rate: float) -> dict | None:
    """Delta, gamma, theta (a day) and vega (a volatility point) of one unit, each leg at its own implied volatility."""
    T, out = days / 365, dict.fromkeys(("delta", "gamma", "theta", "vega"), 0.0)
    for g in legs:
        call = g["kind"] == "CE"
        try:
            v = implied_vol(g["price"], spot, g["strike"], T, rate, 0.0, call)
        except ValueError:
            return None
        if not np.isfinite(v):
            return None
        x = greeks(spot, g["strike"], T, rate, float(v), 0.0, call=call)
        for k in out:
            out[k] += g["qty"] * float(x[k])
    return out


def realised(close: pd.Series, window: int = 20) -> float:
    return float(np.log(close.dropna()).diff().tail(window).std() * np.sqrt(ANN))


def usual(c: dict, rv: float) -> float:
    """One-sigma move to expiry at the recent pace. Counted in trading days: implied volatility is quoted per calendar
    day, so near weekends and holidays the two volatilities cannot be compared directly. Holidays are not removed."""
    return rv * np.sqrt(c["weekdays"] / ANN)


def assess(c: dict, rv: float, day: datetime, d) -> Assessment:
    move = c["atm_iv"] * np.sqrt(c["days"] / 365)
    return Assessment(
        "Futures and options", f"{c['symbol']} options, {c['expiry']}", f"{c['days']} days", "NO-TRADE",
        f"Options price in a move of about {move:.1%} either way by {c['expiry']}.",
        support=[f"At the pace of the last 20 sessions, that many trading days would move it about {usual(c, rv):.1%}.",
                 f"Largest open interest: {c['most_calls']:,.0f} calls and {c['most_puts']:,.0f} puts."],
        against=["Sellers face losses far beyond the premium; buyers can lose all of it."],
        scenarios={"One-sigma fall": float(np.exp(-move) - 1), "One-sigma rise": float(np.exp(move) - 1)},
        uncertainty="The range is what the option market prices in, not a forecast. Moves outside it are normal about one time in three.",
        costs="Bid-ask spreads are not in the file, and they matter most away from the money.",
        entry_exit="None proposed.", invalid_if="A scheduled event falls before expiry.", stamps=[stamp("nse_fo", day, d)])

"""Government securities, state loans and Treasury bills from NSE's end-of-day file.

Two facts are missing from the file: the month a bond matures (names give only the year) and whether the price
includes accrued interest. Rather than guess, each yield is computed under every combination and shown as a range.
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from scipy.optimize import brentq

from .assess import Assessment
from .sources import stamp

MIN_TRADED = 1e6     # rupees; bills traded in smaller amounts have closed 3 points away from RBI's auction yield
MAX_WIDTH = 0.005    # a yield known no better than this is not worth comparing


def price(y: float, coupon: float, years: float) -> tuple[float, float]:
    """Dirty price per 100 and accrued interest, with half-yearly coupons counted back from maturity."""
    t = np.arange(years, 0, -0.5)[::-1]
    flows = np.full(len(t), coupon / 2 * 100)
    flows[-1] += 100
    return float((flows * (1 + y / 2) ** (-2 * t)).sum()), float((0.5 - t[0]) * coupon * 100)


def ytm(px: float, coupon: float, years: float, dirty: bool) -> float:
    gap = lambda y: price(y, coupon, years)[0] - (0 if dirty else price(y, coupon, years)[1]) - px
    return brentq(gap, -0.5, 1.0)


def duration(y: float, coupon: float, years: float) -> float:
    """Modified duration: percent price change per one-point change in yield."""
    h = 1e-4
    return (price(y - h, coupon, years)[0] - price(y + h, coupon, years)[0]) / (2 * h * price(y, coupon, years)[0])


def read_zip(content: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        return pd.read_csv(z.open(z.namelist()[0]), low_memory=False)


def table(cash_file: pd.DataFrame, day: datetime) -> list[dict]:
    out = []
    for r in cash_file[cash_file["SctySrs"].isin(["GS", "SG", "TB"])].itertuples():
        name, px, traded = r.FinInstrmNm.strip(), float(r.ClsPric), float(r.TtlTrfVal)
        row = {"name": " ".join(name.split()), "kind": {"GS": "Government bond", "SG": "State loan", "TB": "Treasury bill"}[r.SctySrs],
               "price": px, "traded": traded, "liquid": traded >= MIN_TRADED}
        if r.SctySrs == "TB":
            m = re.search(r"(\d\d)/(\d\d)/(\d\d)$", name)
            if not m:
                continue
            days = (datetime(2000 + int(m[3]), int(m[2]), int(m[1])) - day.replace(tzinfo=None, hour=0, minute=0)).days - 1   # settles next day
            if days < 1:
                continue
            y = (100 / px - 1) * 365 / days
            row |= {"years": days / 365, "low": y, "high": y, "duration": days / 365 / (1 + y * days / 365)}
        else:
            m = re.search(r"(\d+\.?\d*)%\s*(\d{4})$", name)
            if not m:
                continue
            coupon, year = float(m[1]) / 100, int(m[2])
            ends = [(datetime(year, mo, 15) - day.replace(tzinfo=None)).days / 365.25 for mo in range(1, 13)]
            ends = [e for e in ends if e > 0.08]
            if not ends:
                continue
            ys = [ytm(px, coupon, e, d) for e in ends for d in (True, False)]
            mid = float(np.mean(ends))
            row |= {"coupon": coupon, "years": mid, "low": min(ys), "high": max(ys), "duration": duration(float(np.mean(ys)), coupon, mid)}
        row["reliable"] = row["liquid"] and row["high"] - row["low"] <= MAX_WIDTH
        out.append(row)
    return sorted(out, key=lambda x: x["years"])


def assess(rows: list[dict], day: datetime, d, cash_rate: float) -> list[Assessment]:
    """Watch the reliable quotes that pay more than bills; everything else is no trade."""
    out = []
    for r in rows:
        if not r["reliable"]:
            continue
        mid = (r["low"] + r["high"]) / 2
        extra = mid - cash_rate
        rate = lambda bp: -r["duration"] * bp / 1e4
        out.append(Assessment(
            "Bonds", r["name"], "Hold to maturity", "WATCH" if extra > 0 else "NO-TRADE",
            f"Yields {r['low']:.2%} to {r['high']:.2%} a year if held to maturity." if r["high"] - r["low"] > 5e-5 else f"Yields {mid:.2%} a year if held to maturity.",
            support=[f"{extra * 100:+.2f} points against the 3-month rate of {cash_rate:.2%}."],
            against=["Selling early means taking the market price, and few buyers trade on the exchange."] + ([] if r["years"] < 1 else [f"A one-point rise in yields would cut the price by about {r['duration']:.1f}%."]),
            scenarios={"Yields fall 1 point": rate(-100), "Yields rise 1 point": rate(100)} if r["years"] >= 1 else {},
            uncertainty="The file omits the maturity month and whether interest is included in the price, so the yield is a range." if "coupon" in r else "The date and price are exact; the yield is simple interest to maturity.",
            costs="Brokerage and tax on interest are not deducted.", entry_exit=f"Last price {r['price']:.2f}, Rs {r['traded'] / 1e5:,.1f} lakh traded.",
            invalid_if="The money may be needed before maturity.", stamps=[stamp("nse_cash", day, d)]))
    return out

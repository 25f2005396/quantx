"""Your own holdings, read from data/holdings.csv (symbol,quantity,average_cost). No broker login is involved."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .. import DATA
from ..agents import Limits
from ..risk import var_es
from .assess import Assessment

FILE = DATA / "holdings.csv"


def load(path=FILE) -> pd.DataFrame | None:
    if not path.exists():
        return None
    h = pd.read_csv(path)
    h.columns = [c.strip().lower() for c in h.columns]
    if not {"symbol", "quantity", "average_cost"} <= set(h.columns):
        raise ValueError("holdings.csv needs the columns symbol, quantity, average_cost")
    h["symbol"] = h["symbol"].astype(str).str.strip().str.upper()
    for c in ("quantity", "average_cost"):
        h[c] = pd.to_numeric(h[c], errors="coerce")
    if h["symbol"].duplicated().any() or not (h["quantity"] > 0).all() or not (h["average_cost"] > 0).all():
        raise ValueError("holdings.csv needs one row per symbol, with a positive quantity and average cost")
    return h


def review(h: pd.DataFrame, panel, prices: pd.Series, lim: Limits = Limits()) -> dict:
    """prices: latest unadjusted close per symbol. Symbols without one are listed, not guessed."""
    known = h[h["symbol"].isin(prices.index)].copy()
    unknown = sorted(set(h["symbol"]) - set(known["symbol"]))
    if known.empty:
        raise ValueError("none of the holdings has a price here: only NIFTY 200 shares are covered")
    known["price"] = known["symbol"].map(prices)
    known["value"] = known["price"] * known["quantity"]
    known["gain"] = known["price"] / known["average_cost"] - 1
    known["weight"] = known["value"] / known["value"].sum()
    known["sector"] = known["symbol"].map(panel.sector)
    sectors = known.groupby("sector")["weight"].sum().sort_values(ascending=False)
    r = panel.returns[known["symbol"]].tail(500).dropna()
    p = r @ known.set_index("symbol")["weight"] if len(r) >= 250 else None
    risk = None if p is None else {"var95": var_es(p)["hist_var"], "es95": var_es(p)["hist_es"], "worst_fall": float(((1 + p).cumprod() / (1 + p).cumprod().cummax() - 1).min()), "days": len(p)}
    out = []
    for x in known.itertuples():
        over = [f"{x.weight:.0%} of the portfolio, above the {lim.max_position:.0%} limit used here."] if x.weight > lim.max_position else []
        if sectors[x.sector] > lim.max_sector:
            over.append(f"{x.sector} is {sectors[x.sector]:.0%} of the portfolio, above the {lim.max_sector:.0%} limit used here.")
        out.append(Assessment("Your holdings", x.symbol, "As held", "WATCH" if over else "HOLD", f"{x.gain:+.1%} on cost, {x.weight:.0%} of the portfolio.",
                              against=over, uncertainty="Limits come from the paper desk, not from your circumstances.", entry_exit="Consider reducing to the limit." if over else "", invalid_if="Your goals or limits differ."))
    return {"value": float(known["value"].sum()), "cost": float((known["quantity"] * known["average_cost"]).sum()), "risk": risk, "unpriced": unknown,
            "sectors": [{"sector": k, "weight": float(v)} for k, v in sectors.items()], "assessments": out}

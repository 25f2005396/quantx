"""Transaction costs for NSE equities.

Statutory rates as published by Zerodha for 2026. The Union Budget 2026 raised futures STT to
0.05% from 1 April 2026 and left equity STT alone. Current rates are applied to all history,
which overstates past futures costs: an error in the conservative direction.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np


@dataclass(frozen=True)
class CostModel:
    name: str
    brokerage: float        # fraction of value
    brokerage_cap: float    # rupees per order
    stt_buy: float
    stt_sell: float
    exchange: float
    stamp_buy: float
    sebi: float = 10 / 1e7
    gst: float = 0.18
    dp_charge: float = 0.0  # rupees per scrip per sell day, delivery only
    half_spread: float = 0.0002   # assumption: large caps quote roughly 1-4 bps wide
    liquid: float = 1e9           # daily rupees traded below which the assumed spread widens
    impact: float = 0.5           # square-root impact coefficient, in daily volatilities

    def fees(self, value, buy):
        """Rupee fees for traded value(s); `buy` is a bool or boolean array."""
        value = np.abs(np.asarray(value, dtype=float))
        brok = np.minimum(value * self.brokerage, self.brokerage_cap)
        exch, sebi = value * self.exchange, value * self.sebi
        tax = np.where(buy, value * (self.stt_buy + self.stamp_buy), value * self.stt_sell)
        dp = np.where(buy, 0.0, np.where(value > 0, self.dp_charge, 0.0))
        return brok + exch + sebi + tax + self.gst * (brok + exch + sebi) + dp

    def slippage(self, value, adv, daily_vol):
        """One-way slippage as a price fraction: half-spread plus square-root impact.
        The spread grows as traded value falls: 2 bps at Rs 100 crore a day, 6 bps at Rs 11 crore."""
        adv = np.maximum(adv, 1.0)
        part = np.abs(value) / adv
        return self.half_spread * np.clip(np.sqrt(self.liquid / adv), 1, 10) + self.impact * np.nan_to_num(daily_vol, nan=0.02) * np.sqrt(part)

    def round_trip(self, value: float, adv: float, daily_vol: float) -> float:
        """Estimated buy-then-sell cost as a fraction of value."""
        fees = float(self.fees(value, True) + self.fees(value, False)) / value
        return fees + 2 * float(self.slippage(value, adv, daily_vol))

    def scaled(self, k: float) -> "CostModel":
        """Every component times k, for cost-sensitivity runs."""
        names = ("brokerage", "brokerage_cap", "stt_buy", "stt_sell", "exchange", "stamp_buy", "sebi",
                 "dp_charge", "half_spread", "impact")
        return replace(self, name=f"{self.name} x{k:g}", **{n: getattr(self, n) * k for n in names})


DELIVERY = CostModel("NSE delivery", 0.0, 0.0, 0.001, 0.001, 0.0000307, 0.00015, dp_charge=15.34)
INTRADAY = CostModel("NSE intraday", 0.0003, 20.0, 0.0, 0.00025, 0.0000307, 0.00003)
FUTURES = CostModel("NSE stock futures", 0.0003, 20.0, 0.0, 0.0005, 0.0000183, 0.00002)

"""Charges as they stood on each date, for replaying history. `costs.py` holds today's.

Where a rate or its first day could not be confirmed, the higher of the candidates is used, so costs may be overstated
but not understated. Those cases:
  - NSE's present fees (0.00307% shares, 0.00183% futures) carry no published start date that could be found. They are
    applied from 1 October 2024, when the last dated fees, which were lower, began.
  - Fees before January 2021 are the ones NSE went back to when it reversed that month's 6% rise; larger brokers paid less.
  - Stamp duty before July 2020 was set by each state. Rs 1,000 a crore on both sides is used.
  - SEBI's fee before April 2019 is taken as Rs 20 a crore. It was cut to Rs 15 at a date that could not be confirmed.
Sources: Zerodha bulletins 347967, 373933 and 391488, NSE press release of 24 March 2023, Finance Act 2023, SEBI (Payment
of Fees) amendments of 2019 and 2020, PIB release 1635399, and Zerodha's page on STT for April 2026.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from ..costs import DELIVERY, FUTURES, CostModel


@dataclass(frozen=True)
class Schedule:
    name: str
    steps: tuple[tuple[str, CostModel], ...]      # first day, charges from then on

    def on(self, day: str) -> CostModel:
        found = [c for first, c in self.steps if first <= day]
        if not found:
            raise ValueError(f"no charges are known for {day}")
        return found[-1]


FIRST = "2016-06-01"       # service tax with its two cesses reached 15% that day
GST = ((FIRST, 0.15), ("2017-07-01", 0.18))
SEBI = ((FIRST, 20e-7), ("2019-04-03", 10e-7), ("2020-06-01", 5e-7), ("2021-04-01", 10e-7))
SHARE_FEE = ((FIRST, 0.0000325), ("2021-01-01", 0.0000345), ("2023-04-01", 0.0000325), ("2024-04-01", 0.0000322), ("2024-10-01", DELIVERY.exchange))
FUTURE_FEE = ((FIRST, 0.000019), ("2021-01-01", 0.00002), ("2023-04-01", 0.000019), ("2024-04-01", 0.0000188), ("2024-10-01", FUTURES.exchange))
FUTURE_STT = ((FIRST, 0.0001), ("2023-04-01", 0.000125), ("2024-10-01", 0.0002), ("2026-04-01", FUTURES.stt_sell))
UNIFORM_STAMP = "2020-07-01"


def _at(steps, day):
    return [x for first, x in steps if first <= day][-1]


def _schedule(name: str, today: CostModel, fee, stt, old_stamp: float) -> Schedule:
    days = sorted({d for table in (GST, SEBI, fee, stt) for d, _ in table} | {UNIFORM_STAMP})
    out = []
    for d in days:
        old = old_stamp if d < UNIFORM_STAMP else None       # charged on sales too, so it is added to the tax on them
        out.append((d, replace(today, name=f"{name} from {d}", exchange=_at(fee, d), gst=_at(GST, d), sebi=_at(SEBI, d),
                               stamp_buy=today.stamp_buy if old is None else old, stt_sell=_at(stt, d) + (old or 0.0))))
    return Schedule(name, tuple(out))


DELIVERY_THEN = _schedule("NSE delivery", DELIVERY, SHARE_FEE, ((FIRST, DELIVERY.stt_sell),), 0.0001)
FUTURES_THEN = _schedule("NSE stock futures", FUTURES, FUTURE_FEE, FUTURE_STT, 0.00003)


def tick(day: str, price):
    """Smallest price step on NSE. The exchange fixes each share's band from a month-end close; the price itself is used."""
    price = np.asarray(price, float)
    if day < "2024-06-10":
        return np.full(price.shape, 0.05)
    if day < "2025-04-15":
        return np.where(price < 250, 0.01, 0.05)
    return np.select([price < 250, price <= 1000, price <= 5000, price <= 10000, price <= 20000], [0.01, 0.05, 0.1, 0.5, 1.0], 5.0)

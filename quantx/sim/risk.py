"""Limits a run may not cross. The engine applies them after the strategy has spoken and the strategy cannot see or change them.

The numbers are the practice account's (`agents.Limits`), so a simulated run answers for the same rules. Differences, all
because whole portfolios are simulated here and not single trades:
  - the limit on the number of shares is off unless given, as most strategies hold more than twelve
  - correlation between holdings is not limited
  - a stop is measured from the price the share opened at when bought, not from the close before
  - buying put off by a bad day is done when the bad days are over, or a monthly strategy would sit out a month

Limits bind when something is ordered, at the latest prices. A holding that grows past one is not sold for that alone.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..agents import Limits as Desk
from ..data import Panel
from ..scanner import STOP_ATR

DESK = Desk()


@dataclass(frozen=True)
class Limits:
    """Fractions of equity. None switches a rule off."""
    max_position: float | None = DESK.max_position
    max_sector: float | None = DESK.max_sector          # of its long or its short side, whichever is larger
    max_gross: float | None = DESK.max_gross
    max_names: int | None = None
    daily_loss: float | None = DESK.daily_loss          # nothing is bought or sold short after a worse day
    max_drawdown: float | None = DESK.max_drawdown      # everything is closed, and the run trades no more
    stop_ranges: float | None = STOP_ATR                # distance of the stop, in average daily ranges
    target_ranges: float | None = None                  # distance at which a gain is taken
    risk_per_trade: float | None = DESK.risk_per_trade  # most that may be lost when a stop is hit at its price

    def __post_init__(self):
        for name in ("max_position", "max_sector", "max_gross", "max_names", "daily_loss", "max_drawdown", "stop_ranges", "target_ranges", "risk_per_trade"):
            x = getattr(self, name)
            if x is not None and not x > 0:
                raise ValueError(f"{name} must be above zero, or None to switch it off")

    def share(self, spread: float) -> float:
        """Largest weight of one share whose average daily range is `spread` of its price."""
        most = np.inf if self.max_position is None else self.max_position
        if self.stop_ranges and self.risk_per_trade:
            most = min(most, self.risk_per_trade / (self.stop_ranges * spread)) if np.isfinite(spread) and spread > 0 else 0.0
        return most

    def fit(self, weights: dict[str, float], spread: dict[str, float], sector: dict[str, str]) -> tuple[dict[str, float], list[str]]:
        """Cut target weights until none breaks a limit. What is cut stays in cash. Returns the weights and what was done."""
        out, notes = {s: float(w) for s, w in weights.items() if w}, []
        for s, w in out.items():
            most = self.share(spread.get(s, np.nan))
            if abs(w) > most + 1e-12:
                out[s] = float(np.sign(w) * most)
                notes.append(f"{s} cut from {abs(w):.1%} to {most:.1%}")
        out = {s: w for s, w in out.items() if w}
        if self.max_names is not None and len(out) > self.max_names:
            keep = sorted(out, key=lambda s: (-abs(out[s]), s))[:self.max_names]
            notes.append(f"{len(out) - len(keep)} shares left out: the limit is {self.max_names}")
            out = {s: w for s, w in out.items() if s in keep}
        if self.max_sector is not None:
            sides = defaultdict(float)
            for s, w in out.items():
                sides[sector.get(s, s), w > 0] += abs(w)
            for (name, long), total in sides.items():
                if total > self.max_sector + 1e-12:
                    notes.append(f"{name} cut from {total:.1%} to {self.max_sector:.1%}")
                    out = {s: w * self.max_sector / total if sector.get(s, s) == name and (w > 0) == long else w for s, w in out.items()}
        gross = sum(map(abs, out.values()))
        if self.max_gross is not None and gross > self.max_gross + 1e-12:
            notes.append(f"everything cut from {gross:.1%} to {self.max_gross:.1%}")
            out = {s: w * self.max_gross / gross for s, w in out.items()}
        return out, notes

    def room(self, symbol: str, side: int, book: dict[str, float], spread: float, sector: dict[str, str]) -> tuple[float, str]:
        """How large one holding may become, as a weight, next to the others in `book`; and the limit that decides it."""
        others = {s: w for s, w in book.items() if s != symbol and w}
        mine = sector.get(symbol, symbol)
        beside = sum(abs(w) for s, w in others.items() if sector.get(s, s) == mine and w * side > 0)
        answers = [(self.share(spread), "the limit for one share")]
        if self.max_sector is not None:
            answers.append((self.max_sector - beside, f"the limit for {mine}"))
        if self.max_gross is not None:
            answers.append((self.max_gross - sum(map(abs, others.values())), "the limit on everything held"))
        if self.max_names is not None and len(others) >= self.max_names:
            answers.append((0.0, "the limit on the number of shares"))
        most, why = min(answers, key=lambda x: x[0])
        return max(most, 0.0), why


def daily_range(p: Panel) -> pd.DataFrame:
    """Average true range over 14 sessions as a fraction of the close, known at each close."""
    before = p.close.ffill().shift()
    tr = np.maximum(p.high, before) - np.minimum(p.low, before)
    return tr.rolling(14, min_periods=5).mean() / p.close

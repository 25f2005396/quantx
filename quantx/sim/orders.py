"""An order and the states it may pass through."""
from __future__ import annotations

from dataclasses import dataclass, field

NEXT = {
    "created": {"submitted"},
    "submitted": {"accepted", "rejected", "cancelled", "expired"},
    "accepted": {"partial", "filled", "cancelled", "expired"},
    "partial": {"partial", "filled", "cancelled", "expired"},
    "filled": set(), "cancelled": set(), "rejected": set(), "expired": set(),
}


@dataclass(frozen=True)
class Want:
    """What a strategy asks for: buy (positive) or sell (negative) this many shares or units of a future.

    With neither price it is a market order. `limit` is the worst price it accepts. `stop` holds it back until the market
    trades there, and then it is a market order: it can fill at any price beyond. Prices are traded ones, not adjusted.
    Orders of one symbol that share a `pair` name belong together: what one trades, the others no longer ask for."""
    symbol: str
    qty: int
    reason: str = ""
    limit: float | None = None
    stop: float | None = None
    keep: int | None = None      # sessions before it expires, if not the run's usual number
    pair: str = ""


@dataclass(frozen=True)
class Target:
    """What a strategy wants to hold, as fractions of equity. It replaces every unfinished order, and a symbol left out is
    sold. Quantities are worked out from opening prices, as the standard backtester does, or the evening before: see Config.sized."""
    weights: dict[str, float]
    reason: str = ""
    units: dict[str, int] | None = None      # the whole book in shares or units instead, for contracts bought in lots


@dataclass(frozen=True)
class Fill:
    order: int           # -1 when a share that stopped trading is written off, or a future expires
    time: str
    symbol: str
    qty: int
    price: float
    reference: float     # the market price before slippage
    fee: float
    realised: float      # profit on what this fill closed, before fees


@dataclass
class Order:
    id: int
    symbol: str
    qty: int
    reason: str
    decided: str                 # when the strategy asked
    status: str = "created"
    note: str = ""               # why it was rejected, cancelled or left to expire
    fills: list[Fill] = field(default_factory=list)
    sessions: int = 0            # sessions it has been open for trading
    limit: float | None = None
    stop: float | None = None
    keep: int | None = None
    pair: str = ""
    by: str = "strategy"         # or "guard" for a stop or target set on a holding, or "risk" for a forced sale
    triggered: bool = False      # the stop price has been reached

    @property
    def filled(self) -> int:
        return sum(f.qty for f in self.fills)

    @property
    def left(self) -> int:
        return self.qty - self.filled

    @property
    def open(self) -> bool:
        return self.status in ("accepted", "partial")

    @property
    def price(self) -> float | None:
        """Average price paid or received."""
        return sum(f.qty * f.price for f in self.fills) / self.filled if self.fills else None

    def waits_at_open(self, price: float) -> bool:
        """Whether the opening price is not good enough yet. A stop that is reached is a market order from then on."""
        side = 1 if self.qty > 0 else -1
        if self.stop is not None and not self.triggered:
            return (price - self.stop) * side < 0
        return self.limit is not None and (price - self.limit) * side > 0

    def move(self, status: str, note: str = "") -> None:
        if status not in NEXT[self.status]:
            raise ValueError(f"order {self.id} cannot go from {self.status} to {status}")
        self.status = status
        self.note = note or self.note

    def add(self, f: Fill) -> None:
        if f.qty == 0 or f.qty * self.left <= 0 or abs(f.qty) > abs(self.left):
            raise ValueError(f"order {self.id} has {self.left} left and cannot fill {f.qty}")
        self.fills.append(f)
        self.move("partial" if self.left else "filled")

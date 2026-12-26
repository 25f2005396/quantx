"""Cash, positions, margin and profit of one simulated account.

Equity is worked out twice, by two separate routes:
  what is held     cash + shares at market + futures gains not yet paid in
  what happened    capital + realised + unrealised - fees + interest - borrowing + payouts
`check` compares them and the engine calls it at every close, so a mistake stops the run instead of bending a result.

Shares are paid for in full. A borrowed share sold short brings in cash, but the cost of buying it back is held against
it, so the proceeds cannot be spent. A future costs nothing to open: margin is set aside, and each day's gain or loss is
paid in cash at the close. Average entry prices and profits exclude fees, which are kept separately.
"""
from __future__ import annotations

from collections import defaultdict
from copy import copy
from dataclasses import dataclass, replace

SHARE, FUTURE = "share", "future"
PAISA = 0.01


@dataclass(frozen=True)
class Margin:
    """Fraction of position value set aside. There is no default: without a rate, the position cannot be opened."""
    future: float | None = None
    short: float | None = None    # borrowed shares sold short, on top of the proceeds

    def rate(self, kind: str, qty: float) -> float | None:
        return self.future if kind == FUTURE else self.short if qty < 0 else 0.0


@dataclass(frozen=True)
class Position:
    kind: str
    qty: int          # negative when short
    entry: float      # average price, before fees
    mark: float       # last price it was valued at
    paid: float       # futures: price up to which gains and losses have been paid in cash
    opened: str

    @property
    def value(self) -> float:
        return self.qty * self.mark

    @property
    def unrealised(self) -> float:
        return self.qty * (self.mark - self.entry)

    @property
    def unpaid(self) -> float:
        return self.qty * (self.mark - self.paid) if self.kind == FUTURE else 0.0


class Unbalanced(RuntimeError):
    """The two sets of books disagree."""


class Account:
    def __init__(self, capital: float, margin: Margin = Margin()):
        if not capital > 0:
            raise ValueError("capital must be positive")
        self.capital, self.margin = float(capital), margin
        self.cash = float(capital)
        self.positions: dict[str, Position] = {}     # a Position never changes; it is replaced, so copies are cheap
        self.realised = self.fees = self.interest = self.borrowing = self.payouts = 0.0
        self.entries: list[tuple[str, str, float]] = [("start", "capital", float(capital))]     # every movement of cash
        self.rates: dict[str, float] = {}            # margin rates that apply to single symbols, before those in `margin`
        self._added = (0, 0.0)       # entries already added up, and their total

    # --- what is held

    def _shares(self, sign: int) -> float:
        return sum(x.value for x in self.positions.values() if x.kind == SHARE and x.qty * sign > 0)

    @property
    def long_value(self) -> float:
        return self._shares(1)

    @property
    def owed(self) -> float:
        """What it would cost to buy back the shares sold short."""
        return -self._shares(-1)

    @property
    def invested(self) -> float:
        """What the shares now held were bought for."""
        return sum(x.qty * x.entry for x in self.positions.values() if x.kind == SHARE and x.qty > 0)

    @property
    def equity(self) -> float:
        return self.cash + self.long_value - self.owed + sum(x.unpaid for x in self.positions.values())

    @property
    def unrealised(self) -> float:
        return sum(x.unrealised for x in self.positions.values())

    @property
    def collateral(self) -> float:
        """Margin set aside for futures and borrowed shares."""
        return sum(self.margin_on(s) for s in self.positions)

    def margin_on(self, symbol: str) -> float:
        x = self.positions[symbol]
        rate = self.rates.get(symbol) if x.kind == FUTURE else None
        return abs(x.value) * ((self.margin.rate(x.kind, x.qty) if rate is None else rate) or 0.0)

    @property
    def available(self) -> float:
        """Cash free to spend. Futures losses not yet paid count against it; gains wait until they are paid."""
        return self.cash - self.owed - self.collateral + sum(min(x.unpaid, 0.0) for x in self.positions.values())

    @property
    def cover(self) -> float:
        """Like `available`, but with today's futures gains: whether margin is short. Not all of it can be spent yet."""
        return self.cash - self.owed - self.collateral + sum(x.unpaid for x in self.positions.values())

    @property
    def gross(self) -> float:
        return sum(abs(x.value) for x in self.positions.values())

    @property
    def net(self) -> float:
        return sum(x.value for x in self.positions.values())

    # --- what happens

    def _post(self, when: str, what: str, amount: float) -> None:
        self.cash += amount
        self.entries.append((when, what, amount))

    def trade(self, when: str, symbol: str, kind: str, qty: int, price: float, fee: float) -> float:
        """Record a fill and return the profit it realised, before fees. Selling more than is held turns the position short."""
        if qty == 0 or qty != int(qty) or not price > 0 or not fee >= 0:
            raise ValueError("a fill needs a whole quantity, a positive price and a fee that is not negative")
        old = self.positions.get(symbol)
        if old and old.kind != kind:
            raise ValueError(f"{symbol} is already held as a {old.kind}")
        have = old.qty if old else 0
        closing = min(abs(qty), abs(have)) * (1 if have > 0 else -1) if have * qty < 0 else 0    # signed like the holding
        gain = closing * (price - old.entry) if closing else 0.0
        if kind == SHARE:
            self._post(when, "shares sold" if qty < 0 else "shares bought", -qty * price)
        elif closing:
            self._post(when, "futures closed", closing * (price - old.paid))
        self._post(when, "fees", -fee)
        self.fees += fee
        self.realised += gain
        now = have + qty
        if now == 0:
            del self.positions[symbol]
        elif have * now <= 0:      # new, or turned from long to short
            self.positions[symbol] = Position(kind, now, price, price, price, when)
        elif closing:
            self.positions[symbol] = replace(old, qty=now, mark=price)
        else:
            blend = lambda x: (have * x + qty * price) / now
            self.positions[symbol] = replace(old, qty=now, entry=blend(old.entry), paid=blend(old.paid), mark=price)
        return gain

    def after(self, symbol: str, kind: str, qty: int, price: float, fee: float) -> "Account":
        """A copy with this fill applied, for asking whether it can be afforded."""
        x = copy(self)
        x.positions, x.entries = dict(self.positions), []
        x.trade("", symbol, kind, qty, price, fee)
        return x

    def mark(self, prices: dict[str, float]) -> None:
        """Value holdings at these prices. One without a price keeps its last value."""
        for s, p in prices.items():
            if s in self.positions and p > 0:
                self.positions[s] = replace(self.positions[s], mark=float(p))

    def settle(self, when: str) -> float:
        """Pay the day's futures gains and losses in cash; returns the total."""
        total = 0.0
        for s, x in list(self.positions.items()):
            if x.unpaid:
                total += x.unpaid
                self._post(when, f"futures settlement {s}", x.unpaid)
                self.positions[s] = replace(x, paid=x.mark)
        return total

    def earn(self, when: str, rate: float, on_margin: bool = True) -> float:
        """Interest on idle cash for the period. Proceeds of short sales earn nothing, nor does cash lodged as margin if
        `on_margin` is False."""
        got = max(min(self.cash, self.equity) - (0.0 if on_margin else self.collateral), 0.0) * rate
        if got:
            self._post(when, "interest", got)
            self.interest += got
        return got

    def borrow(self, when: str, rate: float) -> float:
        """Charge for borrowed shares for the period."""
        cost = self.owed * rate
        if cost:
            self._post(when, "borrowing", -cost)
            self.borrowing += cost
        return cost

    def split(self, when: str, symbol: str, ratio: float) -> float:
        """Turn each unit held into `ratio` units. The fraction left over is sold at the adjusted price; returns that cash."""
        x = self.positions[symbol]
        if not ratio > 0:
            raise ValueError("a split ratio must be positive")
        now = int(x.qty * ratio + (1e-9 if x.qty > 0 else -1e-9))
        new = replace(x, qty=now, entry=x.entry / ratio, mark=x.mark / ratio, paid=x.paid / ratio)
        part = x.qty * ratio - now
        cash = part * (new.mark if x.kind == SHARE else new.mark - new.paid)
        if abs(part) > 1e-6:
            self._post(when, f"fraction of a share {symbol}", cash)
            self.realised += part * (new.mark - new.entry)
        else:
            cash = 0.0
        if now:
            self.positions[symbol] = new
        else:
            del self.positions[symbol]
        return cash

    def payout(self, when: str, symbol: str, each: float) -> float:
        """Cash paid on every share held; whoever is short pays it to the lender. Futures holders get nothing, but where NSE
        adjusts a contract for the payout, the price gains are counted from moves down with it."""
        x = self.positions[symbol]
        if x.kind == FUTURE:
            self.positions[symbol] = replace(x, entry=x.entry - each, paid=x.paid - each)
        got = x.qty * each if x.kind == SHARE else 0.0
        if got:
            self._post(when, f"payout {symbol}", got)
            self.payouts += got
        return got

    # --- does it add up

    def check(self, everything: bool = False) -> None:
        """Compare the books. Cash entries are added up as they arrive; `everything` adds them all again from the start."""
        by_events = self.capital + self.realised + self.unrealised - self.fees + self.interest - self.borrowing + self.payouts
        if abs(self.equity - by_events) > PAISA / 2:
            raise Unbalanced(f"holdings are worth {self.equity:.4f}, but events add up to {by_events:.4f}")
        n, total = (0, 0.0) if everything else self._added
        posted = total + sum(x for _, _, x in self.entries[n:])
        self._added = len(self.entries), posted
        if abs(self.cash - posted) > PAISA / 2:
            raise Unbalanced(f"cash is {self.cash:.4f}, but its entries add up to {posted:.4f}")

    def movements(self) -> dict[str, float]:
        out = defaultdict(float)
        for _, what, x in self.entries:
            out[what] += x
        return dict(out)

    def snapshot(self) -> dict:
        names = ("equity", "cash", "available", "invested", "long_value", "owed", "collateral", "gross", "net", "realised", "unrealised", "fees", "interest", "borrowing", "payouts")
        return {k: getattr(self, k) for k in names}

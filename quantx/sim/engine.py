"""The simulation loop: one queue of timed work, one log, one account.

A session runs in this order:
  09:00  interest and borrowing since the last session; splits and payouts; waiting orders are accepted or rejected
  09:15  opening prices arrive; accepted orders trade, those that free cash first
  15:30  the day's range is known, so limit and stop orders reached during it are filled
         closing prices arrive; holdings are valued, futures settled, the books checked
         then the strategy sees the close, and its orders are checked and sent for a later session

A strategy receives a View, which can only return rows up to the present. An order decided at a close trades at the
earliest at the next session's open.

Risk rules (`risk.Limits`) come after the strategy and before the market. They cut or refuse orders, put a stop and a
target on what is bought, and close everything after too deep a fall. Separately, an account whose margin no longer
covers its positions gets a call at the close, and if it is still short at the next open, positions are closed there.

Daily bars do not say in what order prices came, so for orders waiting inside the day:
  - a limit order fills at its price only if the market traded beyond it. Merely touching it does not fill: other orders
    were in the queue first
  - a stop fills at its price, or at the open if the market opened beyond it, and slips from there
  - when a stop and a limit were both reached, the stop is taken to have come first
  - an order that got a chance at the open does not get another the same day
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from typing import Protocol

import numpy as np
import pandas as pd

from ..costs import DELIVERY, FUTURES, CostModel
from ..data import Panel
from .account import FUTURE, SHARE, Account, Margin
from .charges import Schedule, tick
from .events import CLOSE, OPEN, PRE_OPEN, Log, Queue, Stage, at
from .orders import Fill, Order, Target, Want
from .risk import Limits, daily_range
from .traded import Traded, plain

# When purchases cost more than there is: serve them in the order sent, cut all of them alike, or let the account borrow
# without limit, which no broker does but the standard backtester assumes for pairs.
FUNDING = ("in order", "pro rata", "unlimited")
ALWAYS = 10 ** 9      # sessions a stop, a target or a forced sale stays in the market
FIELDS = ("open", "high", "low", "close", "volume", "turnover", "member")


@dataclass(frozen=True)
class Instrument:
    kind: str = SHARE
    lot: int = 1
    last_day: str = ""      # a future is settled for good at this day's settlement price


@dataclass(frozen=True)
class Config:
    capital: float = 1e7
    share_costs: CostModel | Schedule = DELIVERY       # a Schedule charges what applied on each date
    future_costs: CostModel | Schedule = FUTURES
    slippage: float = 0.0             # fixed fraction of price, against the order
    delay: int = 1                    # sessions between a decision and its first chance to trade
    keep: int = 5                     # sessions an order may wait before it expires
    margin: Margin = Margin()
    borrow_rate: float | None = None  # a year. None: shares cannot be sold short, as NSE delivery requires
    funding: str = "in order"         # see FUNDING
    min_trade: float = 0.0            # a target closer than this fraction of equity to the holding is left alone
    sized: str = "open"               # targets become quantities at the "open" they trade at, or at the "close" they were decided on
    limits: Limits | None = None
    margin_earns: bool = True         # whether cash lodged as margin earns interest
    settle_after: int = 5             # sessions without a price before a holding is written off at its last one

    def __post_init__(self):
        if self.delay < 1:
            raise ValueError("an order decided at the close cannot trade before the next session")
        if self.keep < 1 or not 0 <= self.slippage < 1:
            raise ValueError("keep must be at least 1, and slippage at least 0 and below 1")
        if self.funding not in FUNDING:
            raise ValueError(f"funding must be one of {', '.join(FUNDING)}")
        if self.sized not in ("open", "close"):
            raise ValueError("sized must be open or close")
        if self.limits and not self.margin_earns:
            raise ValueError("portfolio limits are not yet worked out for books of futures")
        if self.settle_after < 2:
            raise ValueError("one missing price does not mean a share has stopped trading")


class View:
    """What is knowable at one close. Every answer is a copy, so a strategy cannot change the data either."""

    def __init__(self, panel: Panel, i: int, account: Account, waiting: dict[str, int], prices: dict[str, float]):
        self.__panel, self.__i = panel, i
        self.prices = prices        # latest traded prices: what limit and stop prices must be set against
        self.date, self.symbols = panel.dates[i], list(panel.symbols)
        self.equity, self.available = account.equity, account.available
        self.held = {s: x.qty for s, x in account.positions.items()}
        self.waiting = waiting      # unfilled quantity of orders already sent

    def history(self, name: str, n: int | None = None) -> pd.DataFrame:
        """The last n rows of one field, ending today. Prices here are adjusted, so returns are right but levels are not."""
        if name not in FIELDS:
            raise KeyError(f"no field {name!r}; choose from {', '.join(FIELDS)}")
        if n is not None and n < 1:
            raise ValueError("ask for at least one row")
        i = self.__i + 1
        return getattr(self.__panel, name).iloc[0 if n is None else max(0, i - n):i].copy()

    def index(self, n: int | None = None) -> pd.DataFrame:
        if n is not None and n < 1:
            raise ValueError("ask for at least one row")
        i = self.__i + 1
        return self.__panel.index.iloc[0 if n is None else max(0, i - n):i].copy()


class Strategy(Protocol):
    def on_close(self, view: View) -> list[Want] | Target: ...


class Fills(Protocol):
    """How much of an order trades in session i when the market is at this price, and what it gets. Zero means none.
    `used` is what earlier orders took from the same share that day."""
    def offer(self, order: Order, price: float, i: int, used: int) -> tuple[int, float]: ...


class AtOpen:
    """All of it, a fixed fraction worse than quoted."""

    def __init__(self, slippage: float):
        self.slippage = slippage

    def offer(self, order: Order, price: float, i: int, used: int) -> tuple[int, float]:
        return order.left, price * (1 + self.slippage * np.sign(order.left))


class Modelled:
    """Up to a fixed share of average traded value a day, paying half the assumed spread plus square-root impact.
    Volume and volatility are averages up to the session before. A share without them does not trade."""

    def __init__(self, panel: Panel, costs: CostModel = DELIVERY, participation: float = 0.05, lots: pd.DataFrame | None = None):
        self.lots = None if lots is None else lots.to_numpy(float)       # contracts trade in whole lots, which change on some days
        self.col = {s: j for j, s in enumerate(panel.symbols)}
        self.adv = np.nan_to_num(panel.turnover.rolling(20, min_periods=5).mean().to_numpy(float))
        self.vol = panel.returns.rolling(20, min_periods=5).std().to_numpy(float)
        self.costs, self.participation = costs, participation

    def offer(self, order: Order, price: float, i: int, used: int) -> tuple[int, float]:
        j = self.col[order.symbol]
        adv = self.adv[i - 1, j]
        qty = self._whole(int(max(min(abs(order.left), self.participation * adv // price - used), 0)), i, j) if adv > 0 else 0
        sign = 1 if order.left > 0 else -1
        return qty * sign, price * (1 + sign * float(self.costs.slippage(qty * price, adv, self.vol[i - 1, j])))

    def _whole(self, qty: int, i: int, j: int) -> int:
        return qty if self.lots is None else int(qty - qty % self.lots[i, j])


class Realistic(Modelled):
    """Modelled, and also held to what the day allowed:
      - no more than the same share of the volume that really traded
      - on a day with a single price the share was stuck at its limit: nothing can be sold after a fall or bought after a
        rise, as there was nobody on the other side. With no change, nothing trades
      - half the spread is never less than half a price step, which matters for cheap shares"""

    def __init__(self, panel: Panel, traded: Traded, costs: CostModel = DELIVERY, participation: float = 0.05, ticks: bool = True, lots: pd.DataFrame | None = None):
        super().__init__(panel, costs, participation, lots)
        self.volume = np.nan_to_num(traded.volume.to_numpy(float))
        self.single = (traded.high == traded.low).to_numpy()
        self.move = (panel.close / panel.close.ffill().shift() - 1).to_numpy(float)       # adjusted, so an ex-date is no fall
        self.days, self.ticks = [str(d.date()) for d in panel.dates], ticks

    def offer(self, order: Order, price: float, i: int, used: int) -> tuple[int, float]:
        j = self.col[order.symbol]
        if self.single[i, j] and not self.move[i, j] * order.left < 0:
            return 0, price
        qty, got = super().offer(order, price, i, used)
        most = self._whole(max(int(self.participation * self.volume[i, j]) - used, 0), i, j)
        if abs(qty) > most:
            qty = most if qty > 0 else -most
            got = price * (1 + (1 if qty > 0 else -1) * float(self.costs.slippage(qty * price, self.adv[i - 1, j], self.vol[i - 1, j])))
        if self.ticks and qty:
            spread = float(self.costs.slippage(0.0, self.adv[i - 1, j], 0.0))
            got += (1 if qty > 0 else -1) * max(float(tick(self.days[i], price)) / 2 - spread * price, 0.0)
        return qty, got


@dataclass
class Run:
    config: Config
    curve: pd.DataFrame                 # one row per close: equity, cash, exposure and so on
    orders: list[Order]
    fills: list[Fill]                   # in the order they happened
    log: Log
    account: Account
    stopped: str = ""                   # why the run ended early, if it did
    simulated: bool = field(default=True, init=False)

    @property
    def returns(self) -> pd.Series:
        return self.curve["equity"].pct_change().iloc[1:]


class Engine:
    def __init__(self, panel: Panel, strategy: Strategy, config: Config = Config(), instruments: dict[str, Instrument] | None = None,
                 fills: Fills | None = None, start: int = 0, end: int | None = None, traded: Traded | None = None, margins: pd.DataFrame | None = None,
                 lots: pd.DataFrame | None = None):
        self.p, self.strategy, self.cfg = panel, strategy, config
        self.what = {s: Instrument() for s in panel.symbols} | (instruments or {})
        self.rule = fills or AtOpen(config.slippage)
        self.start, self.end = range(len(panel.dates))[start], len(panel.dates) if end is None else end
        t = traded or plain(panel)
        self.O, self.H, self.L, self.C = (x.to_numpy(float) for x in (t.open, t.high, t.low, t.close))
        if self.C.shape != (len(panel.dates), len(panel.symbols)):
            raise ValueError("the traded prices do not cover the same sessions and shares as the panel")
        self.lots = None if lots is None else lots.reindex(index=panel.dates, columns=panel.symbols).to_numpy(float)
        self.margins = None if margins is None else margins.reindex(index=panel.dates, columns=panel.symbols).to_numpy(float)
        self.sector = {s: str(x) for s, x in panel.sector.items() if isinstance(x, str)}
        self.spread = daily_range(panel).to_numpy(float) if config.limits else None
        self.splits, self.payouts = t.split.to_numpy(float), t.payout.to_numpy(float)
        self.days = [str(d.date()) for d in panel.dates]
        self.col = {s: j for j, s in enumerate(panel.symbols)}
        rows = np.arange(len(panel.dates))[:, None]
        self.seen = np.maximum.accumulate(np.where(np.isfinite(self.C), rows, -1))     # latest session with a close, as of each row
        if self.end - self.start < 2 or self.end > len(panel.dates):
            raise ValueError("a run needs at least two sessions, all of them in the data")

    # --- the run

    def run(self) -> Run:
        self.acc, self.log, self.q = Account(self.cfg.capital, self.cfg.margin), Log(), Queue()
        self.orders: list[Order] = []
        self.fills: list[Fill] = []
        self.live: list[Order] = []         # sent and not yet finished
        self.rows, self.stopped, self.i = {}, "", self.start
        self.terms = dict(self.what)            # lot sizes change with splits; a run starts from the original ones
        self._set_margins(self.start)
        self._set_lots(self.start)
        self.peak = self.last = self.cfg.capital
        self.halted = self.killed = False
        self.target: Target | None = None       # the latest one acted on
        self.pending: Target | None = None      # one whose purchases were put off
        self.out: set[str] = set()              # sold by a stop or target, and still wanted by the strategy
        first = self.p.dates[self.start]
        self.log.add(at(first, PRE_OPEN), "RUN_STARTED", capital=self.cfg.capital, sessions=self.end - self.start, config=asdict(self.cfg), simulated=True)
        self._schedule(self.start)
        while len(self.q) and not self.stopped:
            when, work, args = self.q.pop()
            work(when, *args)
        last = self.log.events[-1].time
        for o in self.live:
            if o.open or o.status == "submitted":
                self._end(last, o, "expired", "the run ended")
        self.acc.check(everything=True)
        self.log.add(last, "RUN_STOPPED", reason=self.stopped or "last session reached", equity=self.acc.equity)
        return Run(self.cfg, pd.DataFrame.from_dict(self.rows, orient="index"), self.orders, self.fills, self.log, self.acc, self.stopped)

    def _schedule(self, i: int) -> None:
        """Queue one session. The next is queued at its close, so nothing later is ever in the queue but accepted orders."""
        day = self.p.dates[i]
        if i > self.start:
            self.q.push(at(day, PRE_OPEN), Stage.CARRY, self._carry, i)
        self.q.push(at(day, OPEN), Stage.PRICES, self._opened, i)
        self.q.push(at(day, OPEN), Stage.SIZE, self._call, i)
        self.q.push(at(day, OPEN), Stage.EXECUTE, self._execute, i)
        self.q.push(at(day, CLOSE), Stage.EXECUTE, self._during, i)
        self.q.push(at(day, CLOSE), Stage.VALUE, self._value, i)
        self.q.push(at(day, CLOSE), Stage.DECIDE, self._decide, i)

    def _set_margins(self, i: int) -> None:
        """Rates worked out at session i's close. They hold until the next one."""
        if self.margins is not None:
            row = self.margins[i]
            self.acc.rates = {s: float(row[j]) for s, j in self.col.items() if np.isfinite(row[j])}

    def _set_lots(self, i: int) -> None:
        if self.lots is not None:
            for s, j in self.col.items():
                if self.terms[s].kind == FUTURE and np.isfinite(self.lots[i, j]) and self.lots[i, j] != self.terms[s].lot:
                    self.terms[s] = replace(self.terms[s], lot=int(self.lots[i, j]))

    def _carry(self, when: datetime, i: int) -> None:
        self.i = i
        self._set_lots(i)
        if got := self.acc.earn(when.isoformat(), float(self.p.cash.iloc[i]), self.cfg.margin_earns):
            self.log.add(when, "INTEREST", amount=got)
        if self.cfg.borrow_rate and self.acc.owed:
            days = (self.p.dates[i] - self.p.dates[i - 1]).days
            self.log.add(when, "BORROWING", amount=self.acc.borrow(when.isoformat(), self.cfg.borrow_rate * days / 365), days=days)

        for j in np.flatnonzero((self.splits[i] != 1) | (self.payouts[i] != 0)):
            self._event(when, self.p.symbols[j], float(self.splits[i, j]), float(self.payouts[i, j]))

    def _event(self, when: datetime, s: str, ratio: float, each: float) -> None:
        """A split or payout on its ex-date. Orders still waiting are restated, as their owner would have done."""
        if s in self.acc.positions and each:
            self.log.add(when, "PAYOUT", symbol=s, each=each, amount=self.acc.payout(when.isoformat(), s, each))
            # The price falls by as much, and is marked down now so that nothing is counted twice before the open.
            self.acc.mark({s: max(self.acc.positions[s].mark - each, 1e-6)})
            for o in self.live:
                if o.symbol == s and o.by == "guard":        # what was paid out is no loss
                    o.limit, o.stop = (None if x is None else max(x - each, 1e-6) for x in (o.limit, o.stop))
        if ratio != 1:
            if s in self.acc.positions:
                self.log.add(when, "SPLIT", symbol=s, ratio=ratio, fraction=self.acc.split(when.isoformat(), s, ratio), held=self._held(s))
            for o in self.live:
                if o.symbol == s and (o.open or o.status == "submitted"):
                    price = lambda x: None if x is None else x / ratio
                    self._change(when, o, int(o.left * ratio), "restated for the split")
                    o.limit, o.stop = price(o.limit), price(o.stop)

    def _change(self, when: datetime, o: Order, left: int, why: str) -> None:
        o.qty = o.filled + left
        self.log.add(when, "ORDER_CHANGED", order=o.id, left=left, reason=why)
        if not left:
            self._end(when, o, "cancelled", why)

    def _opened(self, when: datetime, i: int) -> None:
        """Holdings are revalued before anything trades, so an overnight gap counts against what can be spent."""
        opening = self.O[i]
        self.log.add(when, "MARKET_DATA", at="open", prices=int(np.isfinite(opening).sum()))
        self.acc.mark({s: float(opening[self.col[s]]) for s in self.acc.positions if np.isfinite(opening[self.col[s]])})
        for s, x in list(self.acc.positions.items()):
            j = self.col[s]
            if i and not np.isfinite(opening[j]) and self.seen[i - 1, j] <= i - self.cfg.settle_after:
                fee = self._fee(x.kind, -x.qty, x.mark)
                self._book(when, -1, s, x.kind, -x.qty, x.mark, x.mark, fee)
                self.log.add(when, "DELISTED", symbol=s, qty=x.qty, price=x.mark, last_price_on=str(self.p.dates[self.seen[i - 1, j]].date()))
                for o in self.live:
                    if o.open and o.symbol == s:
                        self._end(when, o, "cancelled", "the share stopped trading")

    def _size(self, when: datetime, i: int, t: Target) -> None:
        """Turn target weights into orders, replacing whatever was unfinished: at this session's opening prices, or, when
        sized at the close, at the prices of the session before it."""
        early = self.cfg.sized == "close"
        if self.killed:
            return
        for o in list(self.live):
            if o.by == "strategy" and (o.open or o.status == "submitted"):
                self._end(when, o, "cancelled", "replaced by a new target")
        for s, w in t.weights.items():
            if not np.isfinite(w):
                raise ValueError(f"the target for {s} is not a number")
        self.target, late, weights = t, [], t.weights
        if self.cfg.limits:
            self.out = {s for s in self.out if weights.get(s)}
            weights = {s: w for s, w in weights.items() if s not in self.out}
            spread = {s: self._spread(s, i - 1) for s in weights if s in self.col}
            weights, notes = self.cfg.limits.fit(weights, spread, self.sector)
            if notes:
                self.log.add(when, "LIMITS_APPLIED", changes=notes)
        equity = self.acc.equity
        for s in dict.fromkeys([*(t.weights if t.units is None else t.units), *self.acc.positions]):
            w, have, j = float(weights.get(s, 0.0)), self._held(s), self.col.get(s)
            price = np.nan if j is None else self.O[i, j] if not early and np.isfinite(self.O[i, j]) else self.C[self.seen[i - 1, j], j] if self.seen[i - 1, j] >= 0 else np.nan
            lot = self.terms[s].lot if s in self.terms else 1
            want = t.units.get(s, 0) if t.units is not None else int(w * equity / price / lot) * lot if np.isfinite(price) else 0
            if want == have or w and abs(want - have) * price < self.cfg.min_trade * equity:
                continue
            if self.halted and abs(want) > abs(have) or self.halted and want * have < 0:
                late.append(s)
                want = have if want * have > 0 else 0
                if want == have:
                    continue
            o = self._create(when, Want(s, want - have, t.reason), fitted=True)
            if o.status == "submitted" and early:
                self.q.push(at(self.p.dates[i], PRE_OPEN), Stage.ACCEPT, self._accept, o)
            elif o.status == "submitted":
                self._accept(when, o)
        self.pending = t if late else None
        if late:
            self.log.add(when, "PUT_OFF", symbols=late, reason="the account had a bad day")

    def _spread(self, s: str, i: int) -> float:
        return float(self.spread[max(i, 0), self.col[s]])

    def _call(self, when: datetime, i: int) -> None:
        """If margin is still short at the open, close what uses margin, largest first, then shares, until it is not."""
        if self.cfg.funding == "unlimited" or self.acc.cover >= 0:
            return
        for o in list(self.live):
            if o.open and (o.by == "strategy" and self._grows(o) or o.by == "risk" and o.keep == 1):
                self._end(when, o, "cancelled", "margin was short")
        after = self.acc
        for s in sorted(self.acc.positions, key=lambda s: (-self.acc.margin_on(s), -abs(self.acc.positions[s].value), s)):
            if after.cover >= 0:
                break
            x, lot = self.acc.positions[s], self.terms[s].lot
            if any(o.by == "risk" and o.open and o.symbol == s for o in self.live) or not np.isfinite(self.O[i, self.col[s]]):
                continue
            side = -1 if x.qty > 0 else 1
            left = lambda n: after.after(s, x.kind, side * n * lot, x.mark, self._fee(x.kind, side * n * lot, x.mark))
            a, b = 0, abs(x.qty) // lot
            if left(b).cover >= 0:
                while b - a > 1:
                    m = (a + b) // 2
                    a, b = (a, m) if left(m).cover >= 0 else (m, b)
            after = left(b)
            self._force(when, s, side * b * lot, "margin call", keep=1)

    def _force(self, when: datetime, s: str, qty: int, why: str, keep: int = ALWAYS, on: int | None = None) -> None:
        o = self._create(when, Want(s, qty, why, keep=keep), by="risk")
        if on is None:
            self._accept(when, o)
        elif on < self.end:
            self.q.push(at(self.p.dates[on], PRE_OPEN), Stage.ACCEPT, self._accept, o)

    def _grows(self, o: Order) -> bool:
        have = self._held(o.symbol)
        return abs(have + o.left) > abs(have) or have * (have + o.left) < 0

    def _execute(self, when: datetime, i: int) -> None:
        """Orders that shrink a holding go first, because they free cash; otherwise first sent, first traded."""
        shrinks = lambda o: self._held(o.symbol) * o.left < 0
        live = sorted((o for o in self.live if o.open), key=lambda o: (not shrinks(o), o.id))
        self.used: dict[str, int] = {}
        self.tried: set[int] = set()          # orders that had their chance at the open
        offers = []
        for o in live:
            o.sessions += 1
            quoted = float(self.O[i, self.col[o.symbol]])
            if np.isfinite(quoted) and quoted > 0 and not o.waits_at_open(quoted):
                self.tried.add(o.id)
                if o.stop is not None and not o.triggered:
                    self._trigger(when, o)
                if x := self._offer(o, quoted, i):
                    offers.append(x)
        if self.cfg.funding == "pro rata":
            self._share_out(when, offers)
        else:
            for x in offers:
                self._trade(when, *x)
        self._expire(when, i, [o for o in live if o.limit is None and (o.stop is None or o.triggered)])

    def _offer(self, o: Order, quoted: float, i: int) -> tuple | None:
        used = self.used.get(o.symbol, 0)
        qty, price = self.rule.offer(o, quoted, i, used)
        if not qty:
            return None
        if qty * o.left < 0 or abs(qty) > abs(o.left) or qty % self.terms[o.symbol].lot or not price > 0:
            raise ValueError(f"the fill rule returned {qty} at {price} for an order with {o.left} left")
        if o.limit is not None:
            price = min(price, o.limit) if qty > 0 else max(price, o.limit)
        self.used[o.symbol] = used + abs(qty)
        return o, qty, price, quoted

    def _during(self, when: datetime, i: int) -> None:
        """Fill what the day's range reached: stops first, then limits, each group in the order sent."""
        waiting = [o for o in self.live if o.open and (o.limit is not None or o.stop is not None)]
        for o in sorted(waiting, key=lambda o: (o.stop is None, o.id)):
            j = self.col[o.symbol]
            high, low = self.H[i, j], self.L[i, j]
            if not o.open or o.id in self.tried or not (np.isfinite(high) and np.isfinite(low) and np.isfinite(self.O[i, j])):
                continue
            if o.stop is not None:
                if (high < o.stop) if o.qty > 0 else (low > o.stop):
                    continue
                self._trigger(when, o)
                level = o.stop
            elif (low >= o.limit) if o.qty > 0 else (high <= o.limit):
                continue
            else:
                level = o.limit
            if x := self._offer(o, level, i):
                self._trade(when, *x)
        self._expire(when, i, waiting)
        self.live = [o for o in self.live if o.open or o.status == "submitted"]

    def _trigger(self, when: datetime, o: Order) -> None:
        o.triggered = True
        self.log.add(when, "ORDER_TRIGGERED", order=o.id, symbol=o.symbol, stop=o.stop)

    def _expire(self, when: datetime, i: int, orders: list[Order]) -> None:
        for o in orders:
            keep = o.keep or self.cfg.keep
            if o.open and o.sessions >= keep:
                self._end(when, o, "expired", f"not completed in {keep} sessions" if np.isfinite(self.O[i, self.col[o.symbol]]) else "no price to trade at")

    def _value(self, when: datetime, i: int) -> None:
        close = self.C[i]
        self.log.add(when, "MARKET_DATA", at="close", prices=int(np.isfinite(close).sum()))
        prices = {s: float(close[self.col[s]]) for s in self.acc.positions if np.isfinite(close[self.col[s]])}
        self.acc.mark(prices)
        missing = sorted(set(self.acc.positions) - set(prices))
        if paid := self.acc.settle(when.isoformat()):
            self.log.add(when, "FUTURES_SETTLED", amount=paid)
        self._expiries(when, i)
        self._set_margins(i)
        self.acc.check()
        now = self.acc.snapshot()
        self.rows[self.p.dates[i]] = now
        self.log.add(when, "MARKED", **now, without_price=missing)
        if now["equity"] <= 0:
            self.stopped = "the account was wiped out"
            return
        if self.cfg.funding != "unlimited" and self.acc.cover < -0.005:
            self.log.add(when, "MARGIN_CALL", short=-self.acc.cover)
        self._judge(when, i, now["equity"])

    def _expiries(self, when: datetime, i: int) -> None:
        """Close futures on their last day at that day's settlement price. Stock futures are settled in shares, so delivery
        charges apply. One whose last day had no price is closed at its last settlement price, and the log says so."""
        for s, x in list(self.acc.positions.items()):
            if x.kind == FUTURE and self.terms[s].last_day and self.days[i] >= self.terms[s].last_day:
                fee = self._fee(SHARE, -x.qty, x.mark)
                self._book(when, -1, s, x.kind, -x.qty, x.mark, x.mark, fee)
                self.log.add(when, "EXPIRED", symbol=s, qty=x.qty, price=x.mark, priced=bool(np.isfinite(self.C[i, self.col[s]])))
        for o in list(self.live):
            if (last := self.terms[o.symbol].last_day) and self.days[i] >= last and (o.open or o.status == "submitted"):
                self._end(when, o, "cancelled", "the contract has expired")

    def _judge(self, when: datetime, i: int, equity: float) -> None:
        """The two limits on losses, judged at the close."""
        lim, day = self.cfg.limits, equity / self.last - 1
        self.peak, self.last = max(self.peak, equity), equity
        if not lim or self.killed:
            return
        fall = equity / self.peak - 1
        if lim.max_drawdown and fall < -lim.max_drawdown:
            self.killed, self.pending = True, None
            self.log.add(when, "TRADING_STOPPED", fall=fall, limit=lim.max_drawdown)
            for o in list(self.live):
                if o.open or o.status == "submitted":
                    self._end(when, o, "cancelled", "the drawdown limit stopped all trading")
            for s, x in list(self.acc.positions.items()):
                self._force(when, s, -x.qty, "drawdown limit", on=i + 1)
            return
        self.halted = bool(lim.daily_loss and day < -lim.daily_loss)
        if self.halted:
            for o in list(self.live):
                if o.by == "strategy" and (o.open or o.status == "submitted") and self._grows(o):
                    self._end(when, o, "cancelled", "the account had a bad day")
                    self.pending = self.target

    def _decide(self, when: datetime, i: int) -> None:
        waiting: dict[str, int] = {}
        for o in self.live:
            if o.by == "strategy":
                waiting[o.symbol] = waiting.get(o.symbol, 0) + o.left
        self.log.add(when, "INDICATORS", history=i + 1)
        asked = [] if self.killed else self.strategy.on_close(View(self.p, i, self.acc, waiting, self._prices(i)))
        if not isinstance(asked, Target) and not asked and self.pending and not self.halted:
            asked = self.pending
        if isinstance(asked, Target):
            self.pending = None
        if isinstance(asked, Target):
            self.log.add(when, "SIGNAL", weights={s: float(w) for s, w in asked.weights.items() if w}, reason=asked.reason)
            due = i + self.cfg.delay
            if due < self.end and self.cfg.sized == "close":       # the evening before it trades
                self.q.push(at(self.p.dates[due - 1], CLOSE), Stage.ORDER, self._size, due, asked)
            elif due < self.end:
                self.q.push(at(self.p.dates[due], OPEN), Stage.SIZE, self._size, due, asked)
            asked = []
        for w in asked:
            self.log.add(when, "SIGNAL", symbol=w.symbol, qty=w.qty, reason=w.reason)
            self.q.push(when, Stage.ORDER, self._order, i, w)
        if i + 1 < self.end:
            self._schedule(i + 1)

    def _prices(self, i: int) -> dict[str, float]:
        return {s: float(self.C[self.seen[i, j], j]) for s, j in self.col.items() if self.seen[i, j] >= 0}

    # --- one order

    def _order(self, when: datetime, i: int, w: Want) -> None:
        self._send(self._create(when, w), i)

    def _send(self, o: Order, i: int) -> None:
        """Have an order decided at session i's close accepted before the session it may first trade in."""
        if o.status == "submitted" and i + self.cfg.delay < self.end:
            self.q.push(at(self.p.dates[i + self.cfg.delay], PRE_OPEN), Stage.ACCEPT, self._accept, o)

    def _create(self, when: datetime, w: Want, by: str = "strategy", fitted: bool = False) -> Order:
        """Check, create and send. A refused request is still kept as a rejected order. `fitted` means that the limits
        were applied to the whole target already."""
        no, qty, why = self._refusal(w), w.qty, ""
        if not no and by == "strategy" and self.cfg.limits and not fitted:
            qty, why = self._allowed(w)
            no = "" if qty else why
        self.log.add(when, "RISK_CHECK", symbol=w.symbol, qty=w.qty, passed=not no, reason=no or why)
        o = Order(len(self.orders), w.symbol, qty or w.qty, w.reason, when.isoformat(), limit=w.limit, stop=w.stop, keep=w.keep, pair=w.pair, by=by)
        self.orders.append(o)
        self.log.add(when, "ORDER_CREATED", order=o.id, symbol=o.symbol, qty=o.qty, limit=o.limit, stop=o.stop)
        o.move("submitted")
        self.log.add(when, "ORDER_SUBMITTED", order=o.id)
        if no:
            self._end(when, o, "rejected", no)
        else:
            self.live.append(o)
        return o

    def _refusal(self, w: Want) -> str:
        """Why this request can never be sent. Shorts are judged again when they trade, on what is held by then."""
        x = self.terms.get(w.symbol)
        if x is None or w.symbol not in self.col:
            return "no prices for this symbol"
        if x.kind == FUTURE and x.last_day and self.days[self.i] >= x.last_day:
            return "the contract has expired"
        if isinstance(w.qty, bool) or not isinstance(w.qty, (int, np.integer)) or w.qty == 0:
            return "the quantity must be a whole number other than zero"
        if w.qty % x.lot:
            return f"the quantity must be a multiple of the lot size, {x.lot}"
        if w.limit is not None and w.stop is not None:
            return "an order has a limit price or a stop price, not both"
        if any(x is not None and not (np.isfinite(x) and x > 0) for x in (w.limit, w.stop)) or w.keep is not None and w.keep < 1:
            return "limit, stop and keep must be above zero"
        return self._forbidden(w.symbol, w.qty)

    def _allowed(self, w: Want) -> tuple[int, str]:
        """How much of a single request fits the limits, next to what is held and already ordered."""
        have = self._held(w.symbol) + sum(o.left for o in self.live if o.by == "strategy" and o.symbol == w.symbol)
        now = have + w.qty
        if self.killed:
            return 0, "the drawdown limit stopped all trading"
        if abs(now) <= abs(have) and now * have >= 0:
            return w.qty, ""
        if self.halted:
            return 0, "nothing is bought after a bad day"
        equity, latest, side = self.acc.equity, self._prices(self.i), 1 if now > 0 else -1
        if w.symbol not in latest:
            return 0, "no price to judge its size by"
        book: dict[str, float] = {s: x.value / equity for s, x in self.acc.positions.items()}
        for o in self.live:
            if o.by == "strategy" and o.symbol in latest:
                book[o.symbol] = book.get(o.symbol, 0.0) + o.left * latest[o.symbol] / equity
        most, why = self.cfg.limits.room(w.symbol, side, book, self._spread(w.symbol, self.i), self.sector)
        lot = self.terms[w.symbol].lot
        if abs(now) * latest[w.symbol] <= most * equity:
            return w.qty, ""
        fits = int(most * equity / latest[w.symbol] / lot) * lot
        qty = side * fits - have
        return (qty, f"cut to {qty} by {why}") if qty * w.qty > 0 else (0, f"no room under {why}")

    def _forbidden(self, symbol: str, qty: int) -> str:
        x, have = self.terms[symbol], self._held(symbol)
        if x.kind == FUTURE and self.cfg.margin.future is None and symbol not in self.acc.rates and abs(have + qty) > abs(have):
            return "no margin rate is set for futures"
        if x.kind == SHARE and qty < 0 and have + qty < 0:
            if self.cfg.borrow_rate is None:
                return "shares cannot be held short overnight in the cash market"
            if self.cfg.margin.short is None:
                return "no margin rate is set for borrowed shares"
        return ""

    def _accept(self, when: datetime, o: Order) -> None:
        if o.status != "submitted":      # withdrawn since
            return
        o.move("accepted")
        self.log.add(when, "ORDER_ACCEPTED", order=o.id)

    def _held(self, symbol: str) -> int:
        x = self.acc.positions.get(symbol)
        return x.qty if x else 0

    def _fee(self, kind: str, qty: int, price: float) -> float:
        costs = self.cfg.share_costs if kind == SHARE else self.cfg.future_costs
        if isinstance(costs, Schedule):
            costs = costs.on(self.days[self.i])
        return float(costs.fees(qty * price, qty > 0))

    def _affordable(self, symbol: str, kind: str, qty: int, price: float) -> int:
        """The most of this order the account can pay for. Closing a holding is always allowed."""
        fits = lambda n: n == 0 or self.acc.after(symbol, kind, n * sign, price, self._fee(kind, n * sign, price)).available >= 0
        sign, lot, have = 1 if qty > 0 else -1, self.terms[symbol].lot, self._held(symbol)
        if fits(abs(qty)):
            return qty
        low = min(abs(qty), abs(have)) if have * qty < 0 else 0
        a, b = low // lot, abs(qty) // lot        # a fits or only closes; b does not fit
        while b - a > 1:
            m = (a + b) // 2
            a, b = (m, b) if fits(m * lot) else (a, m)
        return a * lot * sign

    def _share_out(self, when: datetime, offers: list) -> None:
        """Sales first; if the purchases then cost more than the cash there is, every one is cut by the same fraction."""
        for x in offers:
            if x[1] < 0:
                self._trade(when, *x)
        buys = [x for x in offers if x[1] > 0]
        cost = sum(qty * price + self._fee(self.terms[o.symbol].kind, qty, price) for o, qty, price, _ in buys)
        have = max(self.acc.available, 0.0)
        for o, qty, price, quoted in buys:
            lot = self.terms[o.symbol].lot
            self._trade(when, o, qty, price, quoted, most=int(qty * have / cost / lot) * lot if cost > have else qty)

    def _trade(self, when: datetime, o: Order, offered: int, price: float, quoted: float, most: int | None = None) -> None:
        """Fill what the market offers, cut to what can be paid for. `most` is a limit already worked out."""
        if not o.open:                      # a stop on the same holding went first
            return
        if abs(offered) > abs(o.left):
            offered = o.left
        if o.by != "strategy":              # these only ever close
            have = self._held(o.symbol)
            if have * offered >= 0:
                return self._end(when, o, "cancelled", "nothing left to close")
            offered = offered if abs(offered) <= abs(have) else -have
        if no := self._forbidden(o.symbol, offered):      # judged now, on what earlier orders have left
            return self._end(when, o, "cancelled", no)
        kind = self.terms[o.symbol].kind
        qty = most if most is not None else offered if self.cfg.funding == "unlimited" else self._affordable(o.symbol, kind, offered, price)
        if qty:
            o.add(self._book(when, o.id, o.symbol, kind, qty, price, quoted, self._fee(kind, qty, price)))
            for other in self.live if o.pair else ():
                if other is not o and other.pair == o.pair and other.symbol == o.symbol and other.left * qty > 0 and (other.open or other.status == "submitted"):
                    self._change(when, other, other.left - (qty if abs(qty) < abs(other.left) else other.left), "the other order of the pair traded")
        if qty != offered:
            self._end(when, o, "cancelled", "not enough free cash for the rest" if qty else "not enough free cash")
        if qty and self.cfg.limits:
            self._protect(when, o, qty, quoted)

    def _protect(self, when: datetime, o: Order, qty: int, quoted: float) -> None:
        """Keep one stop and one target on every holding, for exactly its size. They are set when it is opened and stay
        where they are if it grows. One filled during the day is protected from the next session, as the day's range may
        have come before it."""
        s, have, lim = o.symbol, self._held(o.symbol), self.cfg.limits
        guards = [x for x in self.live if x.by == "guard" and x.symbol == s and (x.open or x.status == "submitted")]
        if o.by == "guard":
            self.out.add(s)
            for x in list(self.live):      # what the stop sold, the strategy need not sell again
                if x.by != "guard" and x.symbol == s and x.left * qty > 0 and (x.open or x.status == "submitted"):
                    self._change(when, x, x.left - (qty if abs(qty) < abs(x.left) else x.left), "a stop or target closed it first")
            return
        if have * (have - qty) <= 0:       # opened, closed, or turned round
            for x in guards:
                self._end(when, x, "cancelled", "the holding it protected is gone")
            guards = []
        for x in guards:
            if x.left != -have:
                self._change(when, x, -have, "the holding changed size")
        spread = self._spread(s, self.i - 1)
        if guards or not have or not (lim.stop_ranges or lim.target_ranges) or not np.isfinite(spread):
            return
        side = 1 if have > 0 else -1
        for name, far in (("stop", lim.stop_ranges and -lim.stop_ranges), ("limit", lim.target_ranges)):
            level = quoted * (1 + side * far * spread) if far else 0.0
            if level > 0:
                g = self._create(when, Want(s, -have, "stop" if name == "stop" else "target", keep=ALWAYS, pair=f"guard {s} {o.id}", **{name: level}), by="guard")
                self.log.add(when, "GUARD_SET", order=g.id, symbol=s, side=name, price=level)
                if when.time() == OPEN:
                    self._accept(when, g)
                elif self.i + 1 < self.end:
                    self.q.push(at(self.p.dates[self.i + 1], PRE_OPEN), Stage.ACCEPT, self._accept, g)

    def _book(self, when: datetime, order: int, symbol: str, kind: str, qty: int, price: float, quoted: float, fee: float) -> Fill:
        gain = self.acc.trade(when.isoformat(), symbol, kind, qty, price, fee)
        f = Fill(order, when.isoformat(), symbol, qty, price, quoted, fee, gain)
        self.fills.append(f)
        self.log.add(when, "FILL", **asdict(f))
        self.log.add(when, "ACCOUNT_UPDATED", cash=self.acc.cash, available=self.acc.available, held=self._held(symbol))
        return f

    def _end(self, when: datetime, o: Order, status: str, note: str) -> None:
        o.move(status, note)
        self.log.add(when, f"ORDER_{status.upper()}", order=o.id, symbol=o.symbol, left=o.left, reason=note)


def simulate(panel: Panel, strategy: Strategy, config: Config = Config(), **more) -> Run:
    return Engine(panel, strategy, config, **more).run()

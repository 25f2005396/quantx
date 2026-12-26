"""Time, and the record of what happened.

Work waits in a queue ordered by time, then by stage of the session, then by when it was added. Time never runs
backwards: adding work earlier than the present is an error. Each thing that happens is written to the log once, in order.
"""
from __future__ import annotations

import hashlib
import heapq
import json
from dataclasses import dataclass
from datetime import datetime, time
from enum import IntEnum
from zoneinfo import ZoneInfo

import pandas as pd

IST = ZoneInfo("Asia/Kolkata")
# Usual NSE hours. Daily bars do not record the hours of special sessions, such as Diwali's evening one.
PRE_OPEN, OPEN, CLOSE = time(9, 0), time(9, 15), time(15, 30)


class Stage(IntEnum):
    """Order of work that falls at the same moment."""
    CARRY = 0      # interest and borrowing since the last session
    ACCEPT = 1     # the exchange accepts or rejects waiting orders
    PRICES = 2     # opening prices arrive
    SIZE = 3       # target weights become orders
    EXECUTE = 4    # orders trade
    VALUE = 5      # closing prices arrive; holdings are valued and futures settled
    DECIDE = 6     # the strategy sees the close
    ORDER = 7      # its orders are checked and sent


# Everything the log can hold, in the order one order lives through it.
KINDS = ("MARKET_DATA", "INDICATORS", "SIGNAL", "RISK_CHECK", "ORDER_CREATED", "ORDER_SUBMITTED", "ORDER_ACCEPTED", "ORDER_REJECTED", "FILL", "ORDER_CANCELLED",
         "ORDER_EXPIRED", "ACCOUNT_UPDATED", "INTEREST", "BORROWING", "MARKED", "FUTURES_SETTLED", "DELISTED", "SPLIT", "PAYOUT", "ORDER_CHANGED", "ORDER_TRIGGERED", "LIMITS_APPLIED", "PUT_OFF", "GUARD_SET", "MARGIN_CALL", "EXPIRED", "TRADING_STOPPED", "RUN_STARTED", "RUN_STOPPED")


def at(day: pd.Timestamp, clock: time) -> datetime:
    return datetime.combine(day.date(), clock, IST)


@dataclass(frozen=True)
class Event:
    seq: int
    time: datetime
    kind: str
    data: dict


class Log:
    def __init__(self):
        self.events: list[Event] = []

    def add(self, when: datetime, kind: str, **data) -> Event:
        if kind not in KINDS:
            raise ValueError(f"unknown event {kind!r}")
        if self.events and when < self.events[-1].time:
            raise ValueError(f"{kind} at {when} comes after an event at {self.events[-1].time}")
        e = Event(len(self.events), when, kind, data)
        self.events.append(e)
        return e

    def of(self, *kinds: str) -> list[Event]:
        return [e for e in self.events if e.kind in kinds]

    def digest(self) -> str:
        """Fingerprint of the whole run: the same inputs must give the same value."""
        h = hashlib.sha256()
        for e in self.events:
            h.update(json.dumps([e.seq, e.time.isoformat(), e.kind, e.data], sort_keys=True, default=str).encode())
        return h.hexdigest()


class Queue:
    def __init__(self):
        self._heap, self._n, self.now = [], 0, None

    def __len__(self) -> int:
        return len(self._heap)

    def push(self, when: datetime, stage: Stage, work, *args) -> None:
        if self.now and (when, stage) < self.now:
            raise ValueError(f"cannot schedule work at {when}, stage {stage.name}: it is already {self.now[0]}, stage {self.now[1].name}")
        heapq.heappush(self._heap, (when, stage, self._n, work, args))
        self._n += 1

    def pop(self):
        when, stage, _, work, args = heapq.heappop(self._heap)
        self.now = (when, stage)
        return when, work, args

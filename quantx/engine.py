"""Build and drive the C++ matching engine, plus a simulated market that runs on it.

The order flow is the zero-intelligence model of Cont, Stoikov & Talreja (2010): Poisson limit
orders whose rate decays with distance from the opposite best, Poisson market orders, and a
constant cancellation rate per resting order. It is synthetic and is labelled so everywhere.
"""
from __future__ import annotations

import ctypes as C
import json
import subprocess
import sys
from functools import lru_cache
from shutil import which

import numpy as np

from . import BUILD, ROOT

WIN = sys.platform == "win32"
LIB = BUILD / ("qxengine.dll" if WIN else "libqxengine.so")
BUY, SELL = 0, 1
LIMIT, MARKET, IOC, FOK, POST_ONLY = range(5)
STATUS = ("resting", "filled", "cancelled", "rejected")


class _Trade(C.Structure):
    _fields_ = [("seq", C.c_uint64), ("maker", C.c_uint64), ("taker", C.c_uint64), ("price", C.c_int64),
                ("qty", C.c_int64), ("taker_side", C.c_int32), ("pad", C.c_int32)]


class _Result(C.Structure):
    _fields_ = [("id", C.c_uint64), ("filled", C.c_int64), ("resting", C.c_int64), ("status", C.c_int32)]


class _Level(C.Structure):
    _fields_ = [("price", C.c_int64), ("qty", C.c_int64), ("orders", C.c_int64)]


def build() -> dict:
    cxx = which("g++") or which("clang++")
    if not cxx:
        raise SystemExit("No C++ compiler found. Install g++ 12+ (on Windows, MSYS2 UCRT64) and put it on PATH.")
    BUILD.mkdir(exist_ok=True)
    ext = ".exe" if WIN else ""
    base = [cxx, "-std=c++20", "-Wall", "-Wextra", "-I", str(ROOT / "engine/include")] + (["-static"] if WIN else ["-pthread"])
    test, bench = BUILD / f"test_book{ext}", BUILD / f"bench{ext}"
    jobs = [subprocess.Popen(base + extra) for extra in (
        ["-O3", "-shared"] + ([] if WIN else ["-fPIC"]) + [str(ROOT / "engine/src/capi.cpp"), "-o", str(LIB)],
        ["-O1", "-D_GLIBCXX_ASSERTIONS", str(ROOT / "engine/tests/test_book.cpp"), "-o", str(test)],
        ["-O3", "-march=native", str(ROOT / "engine/bench/bench.cpp"), "-o", str(bench)])]
    if any([j.wait() for j in jobs]):
        raise SystemExit("engine build failed")
    subprocess.run([test], check=True)
    out = subprocess.run([bench], check=True, capture_output=True, text=True).stdout
    (BUILD / "bench.json").write_text(out)
    print(out)
    return json.loads(out)


@lru_cache(maxsize=1)
def _lib():
    if not LIB.exists():
        raise FileNotFoundError("Matching engine not built. Run: python -m quantx build")
    L = C.CDLL(str(LIB))
    P, i32, i64, u64 = C.c_void_p, C.c_int32, C.c_int64, C.c_uint64
    for name, res, args in [
        ("create", P, [i64, i32]), ("destroy", None, [P]), ("submit", i32, [P, i32, i32, i64, i64, C.POINTER(_Result)]),
        ("modify", i32, [P, u64, i64, i64, C.POINTER(_Result)]), ("cancel", i32, [P, u64]), ("best", i64, [P, i32]),
        ("open_qty", i64, [P, u64]), ("live", i64, [P]), ("depth", i32, [P, i32, C.POINTER(_Level), i32]),
        ("take_trades", i32, [P, C.POINTER(_Trade), i32])]:
        f = getattr(L, "qx_" + name)
        f.restype, f.argtypes = res, args
    return L


class OrderBook:
    """Python face of qx::OrderBook. Prices are integer ticks."""

    def __init__(self, min_price: int, levels: int):
        self._l, self._r, self._buf = _lib(), _Result(), (_Trade * 256)()
        self._h = self._l.qx_create(min_price, levels)
        if not self._h:
            raise ValueError("levels must be between 1 and 262144, and the lowest price must not be negative")

    def __del__(self):
        if getattr(self, "_h", None):
            self._l.qx_destroy(self._h)
            self._h = None

    def _out(self, code: int) -> dict:
        if code:
            raise ValueError("invalid order arguments")
        r = self._r
        return {"id": r.id, "filled": r.filled, "resting": r.resting, "status": STATUS[r.status]}

    def submit(self, side, type_, price, qty) -> dict:
        return self._out(self._l.qx_submit(self._h, side, type_, price, qty, self._r))

    def modify(self, oid, price, qty) -> dict:
        return self._out(self._l.qx_modify(self._h, oid, price, qty, self._r))

    def cancel(self, oid) -> bool:
        return bool(self._l.qx_cancel(self._h, oid))

    def best(self, side) -> int | None:
        p = self._l.qx_best(self._h, side)
        return None if p < 0 else p

    def live(self) -> int:
        return self._l.qx_live(self._h)

    def depth(self, side, n=10) -> list[dict]:
        buf = (_Level * n)()
        return [{"price": x.price, "qty": x.qty, "orders": x.orders} for x in buf[:self._l.qx_depth(self._h, side, buf, n)]]

    def trades(self) -> list[tuple[int, int, int]]:
        """(price, qty, taker_side) executed since the last call."""
        out = []
        while k := self._l.qx_take_trades(self._h, self._buf, 256):
            out += [(t.price, t.qty, t.taker_side) for t in self._buf[:k]]
        return out


class SimulatedMarket:
    MID, REACH = 10_000, 12

    def __init__(self, seed=0, limit_rate=1.2, decay=0.6, market_rate=1.1, cancel_rate=0.12, mean_size=20):
        self.g = np.random.default_rng(seed)
        self.book = OrderBook(0, 20_000)
        lam = limit_rate / np.arange(1, self.REACH + 1) ** decay
        self.lam, self.cum, self.mu, self.theta = lam.sum(), np.cumsum(lam) / lam.sum(), market_rate, cancel_rate
        self.size, self.ids, self.last, self.time = mean_size, [], self.MID, 0.0
        for d in range(1, self.REACH + 1):
            for side in (BUY, SELL):
                for _ in range(4):
                    self._limit(side, self.MID + (-d if side == BUY else d))

    def _qty(self) -> int:
        return 1 + int(self.g.exponential(self.size))

    def _limit(self, side, price):
        r = self.book.submit(side, LIMIT, price, self._qty())
        if r["status"] == "resting":
            self.ids.append(r["id"])

    def mid(self) -> float:
        b, a = self.book.best(BUY), self.book.best(SELL)
        if b is not None and a is not None:
            self.last = (a + b) / 2
        return self.last

    def event(self) -> None:
        live = self.book.live()
        total = 2 * self.lam + 2 * self.mu + self.theta * live
        self.time += self.g.exponential(1 / total)
        u = self.g.random() * total
        side = int(self.g.integers(2))
        if u < 2 * self.lam:
            d = int(np.searchsorted(self.cum, self.g.random())) + 1
            opp = self.book.best(1 - side)
            ref = opp if opp is not None else int(self.last)
            self._limit(side, ref - d if side == BUY else ref + d)
        elif u < 2 * (self.lam + self.mu):
            self.book.submit(side, MARKET, 0, self._qty())
        else:
            while self.ids:  # ids of filled orders are dropped as they are met
                k = int(self.g.integers(len(self.ids)))
                self.ids[k], self.ids[-1] = self.ids[-1], self.ids[k]
                if self.book.cancel(self.ids.pop()):
                    break

    def run(self, n: int) -> None:
        for _ in range(n):
            self.event()


def snapshot(seed=0, events=4000, levels=12) -> dict:
    """A simulated session: closing ladder, mid path, tape and order-flow imbalance."""
    m = SimulatedMarket(seed)
    m.run(1000)
    m.book.trades()
    path, tape, spreads = [], [], []
    for k in range(events):
        m.event()
        tape += [(round(m.time, 2), *t) for t in m.book.trades()]
        if k % max(1, events // 300) == 0:
            path.append((round(m.time, 2), m.mid()))
            if None not in (b := (m.book.best(BUY), m.book.best(SELL))):
                spreads.append(b[1] - b[0])
    bids, asks = m.book.depth(BUY, levels), m.book.depth(SELL, levels)
    qb, qa = sum(x["qty"] for x in bids[:5]), sum(x["qty"] for x in asks[:5])
    vol = sum(t[2] for t in tape)
    return {"bids": bids, "asks": asks, "mid": path, "tape": [dict(zip(("time", "price", "qty", "side"), t)) for t in tape[-25:]][::-1],
            "stats": {"trades": len(tape), "volume": vol, "vwap": sum(t[1] * t[2] for t in tape) / max(vol, 1), "mean_spread": float(np.mean(spreads)),
                      "imbalance": (qb - qa) / max(qb + qa, 1), "signed_flow": sum(t[2] * (1 if t[3] == BUY else -1) for t in tape), "live_orders": m.book.live()}}


def execution_study(sizes=(50, 200, 400, 800), slices=(1, 5, 20), seeds=30, horizon=600) -> list[dict]:
    """Cost of buying a parent order, versus the arrival mid, sent as n equal market orders spread
    over a fixed number of market events. In ticks, mean and standard error across seeds."""
    out = []
    for q in sizes:
        for n in slices:
            cost, done = [], []
            for seed in range(seeds):
                m = SimulatedMarket(1000 + seed)
                m.run(400)
                arrival, paid, got = m.mid(), 0, 0
                m.book.trades()
                left = q
                for k in range(n):
                    child = left // (n - k)
                    m.book.submit(BUY, MARKET, 0, child)
                    fills = m.book.trades()
                    paid += sum(p * x for p, x, _ in fills)
                    got += sum(x for _, x, _ in fills)
                    left -= child
                    if k < n - 1:
                        m.run(horizon // n)
                        m.book.trades()
                if got:
                    cost.append(paid / got - arrival)
                done.append(got / q)
            out.append({"size": q, "slices": n, "cost": float(np.mean(cost)), "se": float(np.std(cost, ddof=1) / np.sqrt(len(cost))), "filled": float(np.mean(done))})
    return out

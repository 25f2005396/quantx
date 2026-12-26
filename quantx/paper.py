"""Paper desk: the autonomous loop, run bar by bar over real history up to the latest close.

One step is one session: execute orders queued last night at today's open, check stops against
today's low, mark to market, apply loss limits, then convene the committee on today's close and
queue tomorrow's orders. State, fills, decisions and a hash-chained audit log share one SQLite
transaction, so a crash can never leave them disagreeing.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

from . import DATA
from .agents import Book, Limits, convene
from .backtest import SETTLE_AFTER, simulate
from .costs import DELIVERY
from .data import Panel
from .risk import (ANN, drawdown, risk_contributions, shrunk_cov, stats, stress, var_es)
from .scanner import HORIZON, Scanner
from .strategies import equal_weight

SCHEMA = """
create table if not exists state(id integer primary key check(id=1), json text not null);
create table if not exists fills(id integer primary key, date text, symbol text, side text, qty int, price real,
  reference real, fees real, reason text, pnl real);
create table if not exists equity(date text primary key, equity real, cash real, invested real);
create table if not exists audit(seq integer primary key, date text, kind text, payload text, prev text, hash text);
"""
PARTICIPATION = 0.05


class CalendarMismatch(ValueError):
    """The account was built on sessions that differ from the current trading calendar."""


def _hash(prev: str, date: str, kind: str, payload: str) -> str:
    return hashlib.sha256("\x1f".join((prev, date, kind, payload)).encode()).hexdigest()


def clean(x):
    """JSON-safe copy: numpy scalars to Python, non-finite floats to None."""
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, (np.bool_, bool)):
        return bool(x)
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return float(x) if np.isfinite(x) else None
    return x


class PaperDesk:
    def __init__(self, panel: Panel, scanner: Scanner | None = None, path: Path | None = None, limits: Limits = Limits()):
        self.p, self.sc, self.lim = panel, scanner or Scanner(panel), limits
        self.path = path or DATA / f"paper_{panel.slug}.db"
        self._basket: tuple | None = None
        with closing(self._db()) as db, db:
            db.executescript(SCHEMA)
        if self._load() is None:
            self.reset()

    def _db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    def _load(self) -> dict | None:
        with closing(self._db()) as db:
            row = db.execute("select json from state").fetchone()
        return json.loads(row[0]) if row else None

    def _audit(self, db, date: str, kind: str, payload: dict) -> None:
        last = db.execute("select hash from audit order by seq desc limit 1").fetchone()
        prev, body = last[0] if last else "genesis", json.dumps(clean(payload), sort_keys=True)
        db.execute("insert into audit(date,kind,payload,prev,hash) values(?,?,?,?,?)", (date, kind, body, prev, _hash(prev, date, kind, body)))

    def _save(self, db, s: dict) -> None:
        db.execute("insert or replace into state values(1,?)", (json.dumps(clean(s)),))

    def reset(self, sessions: int = 250, capital: float = 1e7) -> None:
        """Start a fresh account `sessions` bars before the latest close. The audit log survives."""
        t = max(len(self.p.dates) - 1 - max(sessions, 0), 300)
        day = str(self.p.dates[t].date())
        s = {"date": day, "cash": capital, "capital": capital, "peak": capital, "positions": {}, "orders": [], "killed": False, "halt": ""}
        with closing(self._db()) as db, db:
            db.execute("delete from fills")
            db.execute("delete from equity")
            self._audit(db, day, "RESET", {"capital": capital, "limits": self.lim.__dict__})
            self._save(db, s)
            db.execute("insert into equity values(?,?,?,?)", (day, capital, capital, 0.0))

    def _rebase(self, s: dict, t: int) -> None:
        """New dividends rescale all earlier adjusted prices when data is re-downloaded. Rescale
        holdings by the same factor so the account's value does not jump."""
        for sym, x in s["positions"].items():
            now = float(self.p.close[sym].ffill().iloc[t])
            k = now / x["mark"]
            if abs(k - 1) > 1e-9:
                q = round(x["qty"] / k)
                s["cash"] += (x["qty"] / k - q) * now
                x.update(qty=q, entry=x["entry"] * k, stop=x["stop"] * k, mark=now)
        for o in s["orders"]:
            k = float(self.p.close[o["symbol"]].ffill().iloc[t]) / o["reference"]
            o.update(qty=round(o["qty"] / k), reference=o["reference"] * k)
            if o["stop"] is not None:
                o["stop"] *= k

    def _fill(self, db, s, t, sym, qty, ref, reason, stop=None) -> int:
        """Execute up to the liquidity cap; qty < 0 sells. Returns the signed quantity filled."""
        # One missing price blanks these averages for 20 sessions. The last known values are used, so a stop or the
        # kill switch can still sell.
        adv, vol = (float(x[sym].iloc[:t].ffill().iloc[-1]) for x in (self.sc.adv, self.sc.vol))
        known = np.isfinite([adv, vol]).all()
        n = min(abs(qty), int(PARTICIPATION * adv / ref)) if known else 0
        sign = 1 if qty > 0 else -1
        price = ref * (1 + sign * float(DELIVERY.slippage(n * ref, adv, vol)))
        if sign > 0 and known:
            n = min(n, int(s["cash"] / (price * 1.0015)))
        if n <= 0:
            self._audit(db, s["date"], "REJECT", {"symbol": sym, "qty": qty, "reason": "no cash or liquidity"})
            return 0
        fee, pnl = float(DELIVERY.fees(n * price, sign > 0)), None
        s["cash"] -= sign * n * price + fee
        if sign > 0:
            s["positions"][sym] = {"qty": n, "entry": price, "cost": n * price + fee, "stop": stop, "mark": price, "opened": s["date"], "reason": reason}
        else:
            x = s["positions"][sym]
            share = n / x["qty"]
            pnl = n * price - fee - x["cost"] * share
            x["cost"] *= 1 - share
            x["qty"] -= n
            if x["qty"] == 0:
                del s["positions"][sym]
        row = (s["date"], sym, "BUY" if sign > 0 else "SELL", n, price, ref, fee, reason, pnl)
        db.execute("insert into fills(date,symbol,side,qty,price,reference,fees,reason,pnl) values(?,?,?,?,?,?,?,?,?)", row)
        self._audit(db, s["date"], "FILL", dict(zip(("date", "symbol", "side", "qty", "price", "reference", "fees", "reason", "pnl"), row)))
        return sign * n

    def _settle(self, db, s: dict, sym: str) -> None:
        """The stock has stopped trading: close the position at its last mark, with normal fees."""
        x = s["positions"].pop(sym)
        value = x["qty"] * x["mark"]
        fee = float(DELIVERY.fees(value, False))
        s["cash"] += value - fee
        row = (s["date"], sym, "SELL", x["qty"], x["mark"], x["mark"], fee, "delisted", value - fee - x["cost"])
        db.execute("insert into fills(date,symbol,side,qty,price,reference,fees,reason,pnl) values(?,?,?,?,?,?,?,?,?)", row)
        self._audit(db, s["date"], "FILL", dict(zip(("date", "symbol", "side", "qty", "price", "reference", "fees", "reason", "pnl"), row)))

    def calendar_problem(self) -> str | None:
        """Sessions in the account must be exactly the exchange's sessions, or its interest and curve are wrong."""
        with closing(self._db()) as db:
            have = pd.DatetimeIndex([r[0] for r in db.execute("select date from equity order by date")])
        real = self.p.dates[(self.p.dates >= have[0]) & (self.p.dates <= have[-1])]
        extra, lost = have.difference(real), real.difference(have)
        if not len(extra) and not len(lost):
            return None
        said = [f"{word} {', '.join(str(d.date()) for d in x[:3])}{' and others' if len(x) > 3 else ''}"
                for word, x in (("includes days the exchange was shut:", extra), ("misses sessions:", lost)) if len(x)]
        return f"This account {' and '.join(said)}. Restart it to continue."

    def step(self) -> bool:
        """Advance one session. False when already at the latest bar."""
        if problem := self.calendar_problem():
            raise CalendarMismatch(problem)
        s = self._load()
        t = int(self.p.dates.searchsorted(pd.Timestamp(s["date"])))
        if t + 1 >= len(self.p.dates):
            return False
        self._rebase(s, t)
        t += 1
        s["date"] = str(self.p.dates[t].date())
        with closing(self._db()) as db, db:
            s["cash"] += s["cash"] * float(self.p.cash.iloc[t])
            queue, s["orders"] = sorted(s["orders"], key=lambda o: o["qty"]), []  # sells first, to free cash
            for o in queue:
                ref = self.p.open[o["symbol"]].iloc[t]
                if not np.isfinite(ref):
                    self._audit(db, s["date"], "REJECT", {"symbol": o["symbol"], "qty": o["qty"], "reason": "no trade today"})
                elif o["qty"] < 0:
                    if o["symbol"] in s["positions"]:
                        self._fill(db, s, t, o["symbol"], -s["positions"][o["symbol"]]["qty"], float(ref), o["reason"])
                elif ref <= o["stop"]:
                    self._audit(db, s["date"], "REJECT", {"symbol": o["symbol"], "qty": o["qty"], "reason": "opened below its stop"})
                else:
                    self._fill(db, s, t, o["symbol"], o["qty"], float(ref), o["reason"], o["stop"])
            for sym, x in list(s["positions"].items()):
                if self.p.close[sym].last_valid_index() <= self.p.dates[t - SETTLE_AFTER]:
                    self._settle(db, s, sym)
                    continue
                low, op = self.p.low[sym].iloc[t], self.p.open[sym].iloc[t]
                if low <= x["stop"]:  # a gap through the stop fills at the open, not at the stop
                    self._fill(db, s, t, sym, -x["qty"], float(min(op, x["stop"])), "stop")
            invested = 0.0
            for sym, x in s["positions"].items():
                x["mark"] = float(self.p.close[sym].ffill().iloc[t])
                invested += x["qty"] * x["mark"]
            eq = s["cash"] + invested
            prev = db.execute("select equity from equity order by date desc limit 1").fetchone()[0]
            db.execute("insert or replace into equity values(?,?,?,?)", (s["date"], eq, s["cash"], invested))
            s["peak"] = max(s["peak"], eq)
            s["halt"] = f"The account lost {1 - eq / prev:.1%} today, past the {self.lim.daily_loss:.0%} daily limit." if eq / prev - 1 < -self.lim.daily_loss else ""
            if eq / s["peak"] - 1 < -self.lim.max_drawdown and not s["killed"]:
                self._kill(db, s, f"Drawdown passed {self.lim.max_drawdown:.0%}")
            self._queue(db, s, t, eq)
            self._save(db, s)
        return True

    def _queue(self, db, s: dict, t: int, eq: float) -> None:
        s["orders"] = []  # rebuilt every night; also replaces what _kill queued a moment ago
        for sym, x in s["positions"].items():
            held = t - int(self.p.dates.searchsorted(pd.Timestamp(x["opened"])))
            if (held >= HORIZON - 1 or s["killed"]):
                s["orders"].append({"symbol": sym, "qty": -x["qty"], "reference": x["mark"], "stop": None,
                                    "reason": "kill switch" if s["killed"] else "time exit"})
        if s["killed"]:
            return
        w = {k: x["qty"] * x["mark"] / eq for k, x in s["positions"].items()}
        for d in convene(self.sc, t, Book(eq, w, s["halt"]), self.lim):
            self._audit(db, s["date"], "DECISION", d)
            if d["action"] == "BUY":
                s["orders"].append({"symbol": d["symbol"], "qty": int(d["weight"] * eq / d["reference_price"]), "reason": d["setup"],
                                    "reference": d["reference_price"], "stop": d["stop"]})

    def _kill(self, db, s: dict, why: str) -> None:
        s["killed"] = True
        s["orders"] = [{"symbol": k, "qty": -x["qty"], "reference": x["mark"], "stop": None, "reason": "kill switch"}
                       for k, x in s["positions"].items()]
        self._audit(db, s["date"], "KILL", {"reason": why})

    def kill(self, why: str = "Operator") -> None:
        """Cancel every entry and queue the whole book for sale. Only a reset re-arms the desk."""
        s = self._load()
        if s["killed"]:
            return
        with closing(self._db()) as db, db:
            self._kill(db, s, why)
            self._save(db, s)

    def verify(self) -> dict:
        """Recompute the hash chain; any edited, removed or reordered row breaks it."""
        prev, n = "genesis", 0
        with closing(self._db()) as db:
            for seq, date, kind, body, p, h in db.execute("select * from audit order by seq"):
                if p != prev or h != _hash(prev, date, kind, body):
                    return {"intact": False, "entries": n, "broken_at": seq}
                prev, n = h, n + 1
        return {"intact": True, "entries": n, "head": prev}

    def audit(self, limit=100, kind: str | None = None, symbol: str | None = None) -> list[dict]:
        q, a = "select seq,date,kind,payload,hash from audit where 1=1", []
        if kind:
            q, a = q + " and kind=?", a + [kind]
        if symbol:
            q, a = q + " and json_extract(payload,'$.symbol')=?", a + [symbol]
        with closing(self._db()) as db:
            rows = db.execute(q + " order by seq desc limit ?", a + [limit]).fetchall()
        return [{"seq": r[0], "date": r[1], "kind": r[2], "payload": json.loads(r[3]), "hash": r[4]} for r in rows]

    def book(self) -> Book:
        s = self._load()
        eq = s["cash"] + sum(x["qty"] * x["mark"] for x in s["positions"].values())
        return Book(eq, {k: x["qty"] * x["mark"] / eq for k, x in s["positions"].items()},
                    "The kill switch is on." if s["killed"] else s["halt"])

    def summary(self) -> dict:
        s = self._load()
        with closing(self._db()) as db:
            curve = pd.read_sql("select * from equity order by date", db)
            fills = pd.read_sql("select * from fills order by id", db)
        eq = curve["equity"].iloc[-1]
        closed = fills["pnl"].dropna().astype(float)
        out = {"date": s["date"], "latest_bar": str(self.p.dates[-1].date()), "equity": eq, "cash": s["cash"], "killed": s["killed"],
               "halt": s["halt"], "calendar_problem": self.calendar_problem(), "return": eq / s["capital"] - 1, "fees": float(fills["fees"].sum()), "trades_closed": len(closed),
               "win_rate": float((closed > 0).mean()) if len(closed) else None, "realised_pnl": float(closed.sum()),
               "positions": [{"symbol": k, "sector": self.p.sector[k], **x, "value": x["qty"] * x["mark"], "weight": x["qty"] * x["mark"] / eq,
                              "pnl": x["qty"] * x["mark"] - x["cost"]} for k, x in s["positions"].items()],
               "orders": s["orders"], "limits": self.lim.__dict__}
        return clean(out)

    def _benchmarks(self, days) -> tuple[list, list]:
        """Growth of 1 over the account's life in the research basket (every member, rebalanced monthly, after
        costs, bought on day one) and in cash. Gaps where the account's calendar is wrong."""
        start = int(self.p.dates.searchsorted(pd.Timestamp(days[0])))
        if self._basket is None or self._basket[0] != start:
            w = equal_weight(self.p)
            now = self.p.member.iloc[start] & self.p.close.iloc[start].notna()
            w.iloc[start] = now / now.sum()
            self._basket = start, simulate(self.p, w, start=start).equity
        eq = self._basket[1]
        cash = (1 + self.p.cash.iloc[start:]).cumprod()
        at = pd.DatetimeIndex(days)
        return (eq / eq.iloc[0]).reindex(at).tolist(), (cash / cash.iloc[0]).reindex(at).tolist()

    def analytics(self) -> dict:
        """Curve, fills and forward-looking risk of the current book."""
        s = self.summary()
        with closing(self._db()) as db:
            curve = pd.read_sql("select * from equity order by date", db, index_col="date")["equity"]
            fills = pd.read_sql("select * from fills order by id desc limit 200", db)
        t = int(self.p.dates.searchsorted(pd.Timestamp(s["date"])))
        basket, cash = self._benchmarks(curve.index)
        out = {"curve": {"dates": list(curve.index), "equity": (curve / curve.iloc[0]).tolist(), "drawdown": drawdown(curve).tolist(),
                         "benchmark": basket, "cash": cash},
               "stats": stats(curve.set_axis(pd.DatetimeIndex(curve.index)).pct_change().dropna(), self.p.cash) if len(curve) > 20 else None,
               "fills": fills.astype(object).where(fills.notna(), None).to_dict("records")}
        w = pd.Series({x["symbol"]: x["weight"] for x in s["positions"]}, dtype=float)
        if len(w):
            r = self.p.returns[w.index].iloc[max(0, t - 251):t + 1].dropna()
            cov = shrunk_cov(r)
            out["risk"] = var_es((r * w).sum(axis=1)) | {
                "vol": float(np.sqrt(w @ cov @ w.to_numpy() * ANN)), "contributions": dict(zip(w.index, risk_contributions(w.to_numpy(), cov))),
                "sectors": w.groupby(self.p.sector[w.index]).sum().to_dict(), "correlation": {"symbols": list(w.index), "matrix": r.corr().to_numpy().tolist()},
                "stress": stress(w, self.p.close)}
        return clean(out)

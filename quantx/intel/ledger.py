"""Permanent record of every forecast, written before the outcome and never changed.

Each row carries the hash of the row before it, and the database refuses updates and deletions, so editing the past
breaks the chain. Outcomes go in a second table. A forecast is accepted only before the market opens on the first
session it covers; one made later would already have seen part of the answer.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, time

import numpy as np
import pandas as pd

from .. import DATA
from .sources import IST

FILE = DATA / "forecasts.db"
OPEN = time(9, 15)
SCHEMA = """
create table if not exists forecast(id integer primary key, made_at text, model text, version text, target text, instrument text,
  origin text, first_session text, horizon int, probability real, base_rate real, inputs text, prev text, hash text, unique(model, target, instrument, origin, horizon));
create table if not exists outcome(id integer primary key references forecast(id), resolved_at text, end_session text, value real, happened int);
create trigger if not exists keep_f before update on forecast begin select raise(abort, 'forecasts cannot be changed'); end;
create trigger if not exists keep_d before delete on forecast begin select raise(abort, 'forecasts cannot be deleted'); end;
create trigger if not exists keep_o before update on outcome begin select raise(abort, 'outcomes cannot be changed'); end;
create trigger if not exists keep_x before delete on outcome begin select raise(abort, 'outcomes cannot be deleted'); end;
"""
FIELDS = ["made_at", "model", "version", "target", "instrument", "origin", "first_session", "horizon", "probability", "base_rate", "inputs"]


class TooLate(ValueError):
    pass


class Ledger:
    def __init__(self, path=FILE):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.db.close()

    @staticmethod
    def _hash(prev: str, row: dict) -> str:
        return hashlib.sha256((prev + json.dumps([row[k] for k in FIELDS], separators=(",", ":"))).encode()).hexdigest()

    def add(self, rows: list[dict], now: datetime | None = None) -> int:
        """Store forecasts; a repeat of one already stored is ignored, so the first version stands."""
        now = now or datetime.now(IST)
        n = 0
        with self.db:
            last = self.db.execute("select hash from forecast order by id desc limit 1").fetchone()
            prev = last["hash"] if last else ""
            for r in rows:
                first = datetime.combine(pd.Timestamp(r["first_session"]).date(), OPEN, IST)
                if now >= first:
                    raise TooLate(f"the market opened at {first:%d %b %H:%M}, so this would not be a forecast")
                if not 0 < r["probability"] < 1:
                    raise ValueError("a probability must lie strictly between 0 and 1")
                row = {**r, "made_at": now.isoformat(timespec="seconds"), "probability": round(float(r["probability"]), 6), "base_rate": round(float(r["base_rate"]), 6),
                       "inputs": json.dumps(r["inputs"], sort_keys=True)}
                h = self._hash(prev, row)
                c = self.db.execute(f"insert or ignore into forecast({','.join(FIELDS)},prev,hash) values({','.join('?' * (len(FIELDS) + 2))})", [row[k] for k in FIELDS] + [prev, h])
                if c.rowcount:
                    prev, n = h, n + 1
        return n

    def verify(self) -> dict:
        prev = ""
        for r in self.db.execute("select * from forecast order by id"):
            if r["prev"] != prev or self._hash(prev, dict(r)) != r["hash"]:
                return {"ok": False, "broken_at": r["id"]}
            prev = r["hash"]
        return {"ok": True, "entries": self.db.execute("select count(*) from forecast").fetchone()[0]}

    def pending(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("select f.* from forecast f left join outcome o using(id) where o.id is null order by f.id")]

    def resolve(self, find, now: datetime | None = None) -> int:
        """find(forecast) returns (end session, value, happened), or None while the outcome is unknown."""
        now = (now or datetime.now(IST)).isoformat(timespec="seconds")
        n = 0
        with self.db:
            for f in self.pending():
                got = find(f)
                if got:
                    self.db.execute("insert into outcome values(?,?,?,?,?)", (f["id"], now, str(pd.Timestamp(got[0]).date()), float(got[1]), int(got[2])))
                    n += 1
        return n

    def scorecard(self) -> list[dict]:
        """Live results only, by model. Days, not forecasts, are the sample: 200 shares on one day are one test."""
        q = "select f.model, f.target, f.horizon, f.origin, f.probability p, f.base_rate b, o.happened y from forecast f join outcome o using(id)"
        d = pd.DataFrame([dict(r) for r in self.db.execute(q)])
        waiting = pd.DataFrame([dict(r) for r in self.db.execute("select f.model, f.target, f.horizon, count(*) n from forecast f left join outcome o using(id) where o.id is null group by 1,2,3")])
        out = {(r.model, r.target, r.horizon): {"model": r.model, "target": r.target, "horizon": int(r.horizon), "waiting": int(r.n), "scored": 0, "days": 0} for r in waiting.itertuples()} if len(waiting) else {}
        for key, g in d.groupby(["model", "target", "horizon"]) if len(d) else []:
            brier, base = ((g["p"] - g["y"]) ** 2).mean(), ((g["b"] - g["y"]) ** 2).mean()
            row = out.setdefault(key, {"model": key[0], "target": key[1], "horizon": int(key[2]), "waiting": 0})
            row.update(scored=len(g), days=int(g["origin"].nunique()), hit_rate=float(((g["p"] > 0.5) == (g["y"] == 1)).mean()), brier=float(brier), base_brier=float(base), skill=float(1 - brier / base) if base else None)
        return list(out.values())

    def recent(self, n: int = 40) -> list[dict]:
        q = "select f.made_at, f.model, f.target, f.instrument, f.origin, f.first_session, f.horizon, f.probability, f.base_rate, o.value, o.happened from forecast f left join outcome o using(id) order by f.id desc limit ?"
        return [dict(r) for r in self.db.execute(q, (n,))]


def calibration(p, y, edges=(0, 0.35, 0.45, 0.5, 0.55, 0.65, 1.0001)) -> list[dict]:
    """When it said 60%, how often did it happen?"""
    p, y = np.asarray(p, float), np.asarray(y, float)
    out = []
    for a, b in zip(edges, edges[1:]):
        m = (p >= a) & (p < b)
        if m.any():
            out.append({"from": a, "to": min(b, 1.0), "n": int(m.sum()), "said": float(p[m].mean()), "happened": float(y[m].mean())})
    return out

"""HTTP API and static dashboard. Local, single user: the CLI binds to 127.0.0.1 only."""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from functools import lru_cache
from threading import Lock
from typing import Annotated, Literal

import numpy as np
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import BUILD, DATA, ROOT, data, engine, market, options, universe
from .agents import decide
from .paper import CalendarMismatch, PaperDesk, clean
from .risk import CASH
from .scanner import MIN_T, SETUPS, Scanner


class Desk:
    def __init__(self, slug: str):
        self.u = universe.get(slug)
        self.p = data.load(slug)
        self.sc = Scanner(self.p)
        self.paper = PaperDesk(self.p, self.sc)
        self.lock = Lock()  # serialises account changes


_desks: dict[str, Desk] = {}
_opening = Lock()   # two first requests must not both create the account


def desk(universe: Literal[*universe.UNIVERSES] = universe.DEFAULT) -> Desk:
    with _opening:
        if universe not in _desks:
            _desks[universe] = Desk(universe)
        return _desks[universe]


On = Annotated[Desk, Depends(desk)]


@asynccontextmanager
async def lifespan(_):
    if (DATA / "manifest.json").exists():
        desk()
    yield


app = FastAPI(title="QuantX", lifespan=lifespan)


@app.exception_handler(FileNotFoundError)
async def missing(_: Request, e: FileNotFoundError):
    return JSONResponse({"detail": str(e)}, 503)


@app.exception_handler(CalendarMismatch)
async def mismatch(_: Request, e: CalendarMismatch):
    return JSONResponse({"detail": str(e)}, 409)


def same_origin(x_quantx: str = Header(None)):
    """A custom header cannot be sent cross-site without a CORS grant, which this app never gives."""
    if x_quantx != "1":
        raise HTTPException(403, "missing X-QuantX header")


@app.get("/api/status")
def status(d: On):
    m = data.manifest()
    return clean({"universe": d.u.name, "corrections": m["corrections"], "mode": "PAPER", "live_trading": "disabled: no broker adapter exists", "fetched_at": m["fetched_at"], "source": m["source"],
                  "fingerprint": data.fingerprint(), "latest_bar": str(d.p.dates[-1].date()), "symbols": len(d.p.symbols), "members": int(d.p.member.iloc[-1].sum()), "sessions": len(d.p.dates),
                  "failed": [k for k, v in m["files"].items() if "error" in v], "quality": data.quality(d.p),
                  "bench": json.loads((BUILD / "bench.json").read_text()) if (BUILD / "bench.json").exists() else None})


@app.get("/api/market")
def get_market(d: On):
    return clean({"universe": d.u.name} | market.overview(d.p, d.sc.regime, d.u.index))


@app.get("/api/scanner")
def get_scanner(d: On):
    t = len(d.p.dates) - 1
    typical = float(np.median([d.sc.cost(s, t) for s in d.p.symbols if d.p.member[s].iloc[t]]))
    return clean({"date": str(d.p.dates[t].date()), "opportunities": d.sc.scan(t), "avoid": d.sc.avoid(t), "typical_cost": typical, "min_t": MIN_T,
                  "setups": [{"name": k, "rule": v, **d.sc.evidence(k, t, typical)} for k, v in SETUPS.items()]})


@app.get("/api/committee/{setup}/{symbol}")
def committee(setup: str, symbol: str, d: On):
    for o in d.sc.scan():
        if o["symbol"] == symbol and o["setup"] == setup:
            return clean(decide(d.sc, -1, o, d.paper.book(), d.paper.lim))
    raise HTTPException(404, "that setup is not active on the latest bar")


@app.get("/api/research")
def research(d: On):
    f = DATA / f"research_{d.u.slug}.json"
    if not f.exists():
        raise HTTPException(503, "No research yet. Run: python -m quantx research")
    r = json.loads(f.read_text())
    return clean(r | {"stale": r["data"] != data.fingerprint()})


@app.get("/api/paper")
def paper(d: On):
    return d.paper.summary() | d.paper.analytics()


class Steps(BaseModel):
    n: int = Field(1, ge=1, le=60)


class Reset(BaseModel):
    sessions: int = Field(250, ge=0, le=1000)


@app.post("/api/paper/step", dependencies=[Depends(same_origin)])
def step(b: Steps, d: On):
    with d.lock:
        n = 0
        while n < b.n and d.paper.step():
            n += 1
    return {"advanced": n}


@app.post("/api/paper/reset", dependencies=[Depends(same_origin)])
def reset(b: Reset, d: On):
    with d.lock:
        d.paper.reset(b.sessions)
    return {"ok": True}


@app.post("/api/paper/kill", dependencies=[Depends(same_origin)])
def kill(d: On):
    with d.lock:
        d.paper.kill()
    return {"ok": True}


@app.get("/api/audit")
def audit(d: On, limit: int = 100, kind: str | None = None, symbol: str | None = None):
    return {"chain": d.paper.verify(), "entries": d.paper.audit(min(max(limit, 1), 500), kind or None, symbol or None)}


class Leg(BaseModel):
    kind: str = Field(pattern="^(call|put)$")
    strike: float = Field(gt=0)
    qty: float = Field(ge=-100, le=100)


class OptionQuery(BaseModel):
    spot: float = Field(gt=0, le=1e7)
    strike: float = Field(gt=0, le=1e7)
    days: float = Field(ge=1, le=1825)
    vol: float = Field(ge=0.01, le=3)
    rate: float = Field(CASH, ge=-0.05, le=0.5)
    div: float = Field(0.012, ge=0, le=0.5)
    call: bool = True
    legs: list[Leg] = Field([], max_length=8)
    rho: float = Field(-0.6, gt=-1, lt=1)
    vol_of_vol: float = Field(0.5, gt=0.01, le=3)
    kappa: float = Field(3.0, gt=0.01, le=20)


@app.get("/api/options/defaults")
def option_defaults(d: On):
    i = d.p.index.iloc[-1]
    return clean({"spot": i["^NSEI"], "vol": i.get("^INDIAVIX", 15) / 100})


@app.post("/api/options", dependencies=[Depends(same_origin)])
def price(q: OptionQuery):
    T = q.days / 365
    a = (q.spot, q.strike, T, q.rate, q.vol, q.div)
    try:
        mc = options.monte_carlo(*a, call=q.call)
        smile = []
        for days in (7, 30, 90, 365):
            F = q.spot * np.exp((q.rate - q.div) * days / 365)
            K = F * np.exp(np.linspace(-1.6, 1.6, 17) * q.vol * np.sqrt(days / 365))
            px = options.heston(q.spot, K, days / 365, q.rate, q.vol ** 2, q.kappa, q.vol ** 2, q.vol_of_vol, q.rho, q.div)
            smile.append({"days": days, "x": np.log(K / F) / (q.vol * np.sqrt(days / 365)),
                          "iv": [options.implied_vol(float(c), q.spot, float(k), days / 365, q.rate, q.div) for c, k in zip(px, K)]})
        out = {"black_scholes": options.black_scholes(*a, call=q.call), "tree": options.binomial(*a, call=q.call),
               "american": options.binomial(*a, call=q.call, american=True), "monte_carlo": mc[0], "mc_error": mc[1],
               "greeks": options.greeks(*a, call=q.call),
               "smile": [s | {"x": s["x"].tolist()} for s in smile]}
        if q.legs:
            out["strategy"] = options.strategy([l.model_dump() for l in q.legs], q.spot, T, q.rate, q.vol, q.div)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return clean({k: float(v) if isinstance(v, np.ndarray) and v.ndim == 0 else v for k, v in out.items()} | {"greeks": {k: float(v) for k, v in out["greeks"].items()}})


@app.get("/api/book")
def book(seed: int = 1, events: int = 4000):
    return clean(engine.snapshot(abs(seed), min(max(events, 100), 20_000)))


@app.get("/api/book/execution")
@lru_cache(maxsize=1)
def execution():
    return clean(engine.execution_study())


app.mount("/", StaticFiles(directory=ROOT / "web", html=True))

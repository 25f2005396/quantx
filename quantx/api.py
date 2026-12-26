"""HTTP API and static dashboard for one owner. `access` decides which devices may use it."""
from __future__ import annotations

import json
import logging
import subprocess
import sys
from contextlib import asynccontextmanager
from datetime import date
from functools import lru_cache
from pathlib import Path
from threading import Lock, Thread
from typing import Annotated, Literal

import numpy as np
import pandas as pd
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import BUILD, DATA, ROOT, access, data, engine, market, options, simulator, site, universe
from .agents import decide
from .intel import report as daily
from .paper import CalendarMismatch, PaperDesk, clean
from .risk import CASH
from .scanner import MIN_T, SETUPS, Scanner
from .strategies import SPECS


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


app = FastAPI(title="QuantX", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def every_request(request: Request, call_next):
    """Check who is asking and how much they send, then add the security headers."""
    if request.method not in ("GET", "HEAD") and int(request.headers.get("content-length") or 0) > site.MAX_BODY:
        r = JSONResponse({"detail": "That request is too large."}, 413)
    else:
        r = await access.gate(request, call_next)
    return site.protect(request.url.path, r)


app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.exception_handler(FileNotFoundError)
async def missing(_: Request, e: FileNotFoundError):
    logging.getLogger("uvicorn.error").warning("missing file: %s", e)
    return JSONResponse({"detail": "Market data is missing. Open the dashboard and press Update data."}, 503)


@app.exception_handler(RequestValidationError)
async def refused(_: Request, e: RequestValidationError):
    """Which figure was wrong and why. The figure itself is not repeated: NaN cannot be written as JSON."""
    return JSONResponse({"detail": [{"loc": [str(x) for x in d["loc"]], "msg": d["msg"]} for d in e.errors()]}, 422)


@app.exception_handler(Exception)
async def broken(request: Request, _: Exception):
    """The server log keeps the details; the browser is not told about files or code."""
    return site.protect(request.url.path, JSONResponse({"detail": "Something went wrong inside QuantX. The details are in the QuantX window on the computer."}, 500))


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


@app.get("/api/companies")
def companies(d: On):
    """Company names of today's members, so people can search by name."""
    x = pd.read_csv(DATA / f"{d.u.slug}.csv")
    return dict(zip(x["Symbol"], x["Company Name"]))


@app.get("/api/scanner")
def get_scanner(d: On):
    t = len(d.p.dates) - 1
    typical = d.sc.typical_cost(t)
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
        raise HTTPException(503, "The strategies have not been tested yet. Open the dashboard and press Update data.")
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
def audit(d: On, limit: int = 100, kind: Annotated[str | None, Query(max_length=20)] = None, symbol: Annotated[str | None, Query(max_length=30)] = None):
    return {"chain": d.paper.verify(), "entries": d.paper.audit(min(max(limit, 1), 500), kind or None, symbol or None)}


class Leg(BaseModel):
    kind: str = Field(pattern="^(call|put)$")
    strike: float = Field(gt=0, le=1e7)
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
def book(seed: Annotated[int, Query(ge=0, lt=2 ** 31)] = 1, events: Annotated[int, Query(ge=100, le=20_000)] = 4000):
    return clean(engine.snapshot(seed, events))


@app.get("/api/book/execution")
@lru_cache(maxsize=1)
def execution():
    return clean(engine.execution_study())


_building = Lock()


@app.get("/api/report")
def get_report():
    r = daily.latest()
    if r is None:
        raise HTTPException(503, "No daily report yet. Open the dashboard and press Update data.")
    return r


@app.post("/api/report", dependencies=[Depends(same_origin)])
def make_report():
    """Rebuild from the sources, reusing recent downloads. One at a time, so the sources see one visitor."""
    if not _building.acquire(blocking=False):
        raise HTTPException(409, "A report is already being built.")
    try:
        r = daily.build(say=lambda _: None)
        daily.save(r)
        return {"generated_at": r["generated_at"], "errors": r["errors"]}
    finally:
        _building.release()


class Phone(BaseModel):
    on: bool
    password: str | None = Field(None, min_length=access.MIN_LENGTH, max_length=200)


@app.get("/api/phone")
def get_phone(request: Request):
    return access.state(request)


@app.post("/api/phone", dependencies=[Depends(same_origin)])
def set_phone(b: Phone, request: Request):
    if not access.is_owner(request):
        raise HTTPException(403, "Only the computer running QuantX can change this.")
    if b.password:
        access.set_password(b.password)
    if not b.on:
        access.turn_off()
    elif not access.state(request)["password_set"]:
        raise HTTPException(422, "Choose a password first.")
    else:
        try:
            access.turn_on(app, request.url.port or 80)
        except RuntimeError as e:
            raise HTTPException(503, str(e))
    return access.state(request)


UPDATE = [("Downloading prices", "fetch"), ("Testing the strategies again", "research"), ("Writing today's report", "report")]
_update = {"running": False, "step": "", "at": 0, "steps": len(UPDATE), "error": ""}


def _run(command: str) -> None:
    """One step in its own process, so a heavy download or test cannot slow or crash the dashboard."""
    r = subprocess.run([sys.executable, "-m", "quantx", command], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        logging.getLogger("uvicorn.error").error("%s failed:\n%s", command, r.stderr[-4000:])
        raise RuntimeError(_plain((r.stderr.strip().splitlines() or [f"{command} failed"])[-1]))


def _plain(text: str) -> str:
    """An error without the names of folders on this computer."""
    for folder in (ROOT, Path.home()):
        for x in (str(folder).replace("\\", "\\\\"), str(folder), folder.as_posix()):
            text = text.replace(x, "")
    return text[:300]


def _update_all() -> None:
    try:
        for i, (text, command) in enumerate(UPDATE, 1):
            _update.update(step=text, at=i)
            _run(command)
            if command == "fetch":      # the next request opens the desks again on the new prices
                with _opening:
                    _desks.clear()
    except Exception as e:
        _update["error"] = _plain(str(e))
    finally:
        _update["running"] = False
        _building.release()


@app.get("/api/update")
def get_update():
    return _update


@app.post("/api/update", dependencies=[Depends(same_origin)], status_code=202)
def start_update():
    """Prices, research and report, one after another in the background."""
    if _runner.state["running"]:
        raise HTTPException(409, "A simulation is running. Update the data when it has finished.")
    if not _building.acquire(blocking=False):
        raise HTTPException(409, "An update is already running.")
    _update.update(running=True, error="", step=UPDATE[0][0], at=1)
    Thread(target=_update_all, daemon=True).start()
    return _update


_runner = simulator.Runner()


class Simulation(BaseModel):
    strategy: Literal[*SPECS]
    setting: str = Field(simulator.WALK, pattern=r"^(walk|\d{1,3})$")
    shares: list[Annotated[str, Field(max_length=30)]] = Field([], max_length=400)
    sector: str = Field("", max_length=60)
    first: date | None = None
    last: date | None = None
    capital: float = Field(1e7, ge=1e4, le=1e10)
    rules: Literal["realistic", "standard"] = "realistic"
    book: Literal["", "futures", "shares"] = ""
    charges: Literal["dated", "today"] = "dated"
    fee_times: float = Field(1, ge=0, le=5)
    slippage_times: float = Field(1, ge=0, le=5)
    participation: float = Field(0.05, ge=0.001, le=0.25)
    delay: int = Field(1, ge=1, le=5)
    keep: int = Field(0, ge=0, le=20)
    limits: bool = False


@app.get("/api/simulator")
def simulator_choices(d: On):
    """What can be simulated on this stock list, and everything that has been."""
    known, verdicts = [], simulator.verdicts()
    for k, s in SPECS.items():
        try:
            walk = str(d.p.dates[d.p.dates.get_loc(simulator.folds(d.u.slug, k)[0]["from"]) - 1].date())
        except simulator.Refused as e:
            walk = None
            why = str(e)
        known.append({"name": k, "hypothesis": s.hypothesis, "rule": s.math, "settings": simulator.settings(k, d.p.breadth), "walk_from": walk, "why_not": None if walk else why,
                      "pairs": not s.long_only, "verdict": verdicts.get(f"{d.u.slug} {k}")})
    runs = _runner.store.runs()
    # An unfinished row is a run that was cut off, unless it is the one running now.
    for x in runs:
        if _runner.state["running"] and x["run"] == _runner.state["run"]:
            x["state"] = "running"
    return clean({"universe": d.u.name, "strategies": known, "sectors": sorted(set(d.p.sector.dropna())), "symbols": d.p.symbols, "fixed_from": str(d.p.dates[simulator.WARMUP].date()),
                  "last": min(simulator.LAST, str(d.p.dates[-1].date())), "locked": simulator.LAST, "job": _runner.state, "intact": _runner.store.intact(),
                  "tried": len({x["key"] for x in runs}), "runs": [{k: v for k, v in x.items() if k != "key"} | {"choices": simulator.describe(x["request"]), "list": universe.get(x["request"]["universe"]).name} for x in runs[:200]]})


@app.get("/api/simulator/job")
def simulator_job():
    return _runner.state


@app.post("/api/simulator", dependencies=[Depends(same_origin)], status_code=202)
def simulate(b: Simulation, d: On):
    """Start one simulation. Nothing here reaches a broker: there is no code that could."""
    if _update["running"]:
        raise HTTPException(409, "The data is being updated. Try again when that has finished.")
    asked = b.model_dump() | {"first": str(b.first or ""), "last": str(b.last or ""), "shares": tuple(s.strip().upper() for s in b.shares if s.strip())}
    try:
        return _runner.start(simulator.check(simulator.Request(universe=d.u.slug, **asked), d.p))
    except simulator.Refused as e:
        raise HTTPException(422, str(e))
    except RuntimeError as e:
        raise HTTPException(409, str(e))


@app.post("/api/simulator/stop", dependencies=[Depends(same_origin)])
def stop_simulation():
    if not _runner.state["running"]:
        raise HTTPException(409, "No simulation is running.")
    _runner.stop()
    return {"ok": True}


@app.get("/api/simulator/runs/{run}")
def simulation(run: int):
    x = next((x for x in _runner.store.runs() if x["run"] == run), None)
    if x is None:
        raise HTTPException(404, "There is no simulation with that number.")
    r = x["request"]
    # The same strategy on the same list, whatever the other choices: each one was another chance to look good by luck.
    tried = {y["key"] for y in _runner.store.runs() if (y["request"]["universe"], y["request"]["strategy"]) == (r["universe"], r["strategy"])}
    return clean({k: v for k, v in x.items() if k != "key"} | {"result": _runner.store.result(run), "tried": len(tried), "choices": simulator.describe(r), "verdict": simulator.verdicts().get(f"{r['universe']} {r['strategy']}"),
                  "universe": universe.get(r["universe"]).name, "untouched": _runner.untouched(run) if x["state"] == "done" else None})


@app.get("/api/simulator/runs/{run}/{what}")
def simulation_rows(run: int, what: Literal["orders", "trades"], state: Annotated[str, Query(max_length=12)] = "", share: Annotated[str, Query(max_length=30)] = "",
                    worst: bool = False, page: Annotated[int, Query(ge=0, le=100_000)] = 0):
    got = _runner.listing(run, what, state, share.strip().upper(), worst, page)
    if got is None:
        raise HTTPException(404, "The orders of this simulation were not kept.")
    return got


@app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def unknown(rest: str):
    raise HTTPException(404, "QuantX has nothing at that address.")


@app.get("/")
@app.get("/privacy.html")
@app.get("/terms.html")
def public(request: Request):
    return site.page(request.url.path)


app.get("/robots.txt")(site.robots)
app.get("/sitemap.xml")(site.sitemap)


@app.get("/favicon.ico")
def favicon():
    return FileResponse(site.WEB / "icon.ico")


app.mount("/", StaticFiles(directory=ROOT / "web", html=True))

"""One simulation from request to stored result: the chosen strategy in the event-driven engine, beside the standard backtester.

The two are compared one assumption at a time. The first step gives the event engine exactly the standard backtester's
assumptions, and there they must agree to the paisa; each later step makes one thing real, and what the return does then is
what that assumption is worth. The standard backtester and its published results are only read.

Two rules protect the evidence:
  - sessions after the last one the strategies were judged on are not simulated. They are being kept unseen for the final
    test (docs/EVIDENCE.md), and looking at them here would use them up
  - every run asked for is recorded for good before it starts, also when it fails or is stopped. The record can be added to
    and not changed, so how many settings were tried is always known
"""
from __future__ import annotations

import hashlib
import json
import logging
import multiprocessing
import os
import platform
import sqlite3
import zlib
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock, Thread

import numpy as np
import pandas as pd

from . import DATA, backtest, universe
from .costs import DELIVERY, CostModel
from .data import Panel, fingerprint, load
from .evidence import PROTOCOL, conditions
from .paper import clean
from .research import WARMUP
from .risk import drawdown
from .sim import futures, measure, traded
from .sim.account import Margin
from .sim.charges import DELIVERY_THEN, FUTURES_THEN, Schedule
from .sim.compare import Weights, limit_steps, standard_rules
from .sim.engine import Config, Modelled, Realistic, Run, simulate
from .strategies import SPECS, equal_weight

LAST = PROTOCOL["seen_until"]       # sessions after this are kept for the final test
LEAST = 60                          # sessions in a run
WALK = "walk"                       # settings as chosen during the walk-forward test, not picked now
STORE = DATA / "sims.db"
DETAIL = DATA / "sims"              # orders and trades of each run
CODE = ("strategies.py", "backtest.py", "costs.py", "simulator.py", "sim/*.py")


class Refused(ValueError):
    """A request that cannot be simulated, with the reason in plain words."""


@dataclass(frozen=True)
class Request:
    universe: str = universe.DEFAULT
    strategy: str = "momentum"
    setting: str = WALK                    # or the number of one fixed setting, in the strategy's list
    shares: tuple[str, ...] = ()           # empty: every member of the list on each date
    sector: str = ""
    first: str = ""                        # empty: as early as possible
    last: str = ""
    capital: float = 1e7
    rules: str = "realistic"               # or "standard": the standard backtester's own assumptions
    book: str = ""                         # pairs only: "futures" (real contracts) or "shares" (borrowed free of charge)
    charges: str = "dated"                 # or "today"
    fee_times: float = 1.0
    slippage_times: float = 1.0
    participation: float = 0.05
    delay: int = 1
    keep: int = 0                          # 0: the usual number, 5 sessions, or 3 for futures
    limits: bool = False                   # the practice account's risk limits


# --- what may be asked

def settings(name: str, breadth: int) -> list[str]:
    return [", ".join(f"{k.replace('_', ' ')} {v}" for k, v in c.items()) for c in SPECS[name].configs(breadth)]


def folds(slug: str, name: str) -> list[dict]:
    """The settings chosen for each half-year of the published walk-forward test."""
    f = DATA / f"research_{slug}.json"
    if not f.exists():
        raise Refused("The strategies have not been tested yet. Open the dashboard and press Update data.")
    r = json.loads(f.read_text())
    if r["data"] != fingerprint():
        raise Refused("Prices have changed since the strategies were tested. Press Update data on the dashboard first, or choose one fixed setting.")
    return next(s for s in r["strategies"] if s["name"] == name)["folds"]


def check(q: Request, p: Panel) -> Request:
    """The request with its blanks filled in, or a refusal that says why."""
    if q.strategy not in SPECS:
        raise Refused("There is no such strategy.")
    spec = SPECS[q.strategy]
    if q.setting != WALK and not (q.setting.isdigit() and int(q.setting) < len(spec.configs(p.breadth))):
        raise Refused("There is no such setting for this strategy.")
    if spec.long_only and q.book:
        raise Refused("Only the pairs strategy can be run on futures.")
    book = q.book or ("" if spec.long_only else "futures" if q.rules == "realistic" else "shares")
    if book == "futures" and q.rules != "realistic":
        raise Refused("Real futures contracts can only be run with realistic fills.")
    if book == "futures" and q.limits:
        raise Refused("The risk limits are not worked out for futures. Turn them off, or run the pairs on share prices.")
    shares = tuple(sorted(set(q.shares)))
    if unknown := [s for s in shares if s not in p.symbols]:
        raise Refused(f"Not in this stock list at any time since {p.dates[0].year}: {', '.join(unknown[:5])}.")
    if shares and q.sector:
        raise Refused("Choose shares or a sector, not both.")
    if q.sector and q.sector not in set(p.sector.dropna()):
        raise Refused("There is no such sector.")
    names = shares or ([s for s in p.symbols if p.sector.get(s) == q.sector] if q.sector else p.symbols)
    if len(names) < (1 if spec.long_only else 2):
        raise Refused("Pairs need at least two shares.")

    earliest = p.dates.get_loc(pd.Timestamp(folds(q.universe, q.strategy)[0]["from"])) - 1 if q.setting == WALK else WARMUP
    last = p.dates.searchsorted(pd.Timestamp(LAST), side="right") - 1
    a, b = (pd.Timestamp(x) if x else None for x in (q.first, q.last))
    i = earliest if a is None else int(p.dates.searchsorted(a))
    j = last if b is None else int(p.dates.searchsorted(b, side="right")) - 1
    if b is not None and b > pd.Timestamp(LAST) and len(p.dates) - 1 > last:
        raise Refused(f"Sessions after {on(LAST)} are being kept unseen for the final test of these strategies, so nothing is simulated there.")
    if i < earliest:
        raise Refused(f"This run can start on {on(p.dates[earliest])} at the earliest: before that, "
                      + ("no setting had been chosen from the past." if q.setting == WALK else "the strategy has too little history to work from."))
    if j - i < LEAST:
        raise Refused(f"A run needs at least {LEAST} sessions between its first and last date.")
    if not p.member.iloc[i:j + 1][list(names)].to_numpy().any():
        raise Refused("None of these shares was in the list during those dates.")
    return replace(q, shares=shares, first=str(p.dates[i].date()), last=str(p.dates[j].date()), book=book, keep=q.keep or (3 if book == "futures" else 5))


def describe(q: dict) -> str:
    """The choices of a stored request in one line."""
    times = lambda n: f"{q[n]:g} times the usual "
    out = ["settings chosen as it went" if q["setting"] == WALK else "fixed setting: " + settings(q["strategy"], universe.get(q["universe"]).breadth)[int(q["setting"])],
           ", ".join(q["shares"][:4]) + (f" and {len(q['shares']) - 4} more" if len(q["shares"]) > 4 else "") if q["shares"] else q["sector"] + " only" if q["sector"] else "all shares",
           {"realistic": "realistic rules", "standard": "the standard backtester's rules"}[q["rules"]]]
    out += [{"futures": "real futures", "shares": "share prices, which could not be traded"}[q["book"]]] if q["book"] else []
    out += ["today's fees on every date"] if q["charges"] == "today" else []
    out += [times("fee_times") + "fees"] if q["fee_times"] != 1 else []
    out += [times("slippage_times") + "slippage"] if q["slippage_times"] != 1 else []
    out += [f"at most {q['participation']:.1%} of a day's trading"] if q["participation"] != 0.05 else []
    out += [f"orders {q['delay']} sessions late"] if q["delay"] != 1 else []
    out += [f"orders wait {q['keep']} sessions"] if q["keep"] != (3 if q["book"] == "futures" else 5) else []
    out += ["risk limits on"] if q["limits"] else []
    return "; ".join(out)[:1].upper() + "; ".join(out)[1:]


# --- the run

@lru_cache(maxsize=1)
def _market(slug: str, data: str) -> tuple[Panel, traded.Traded]:
    p = load(slug)
    return p, traded.load(p)


def _inputs(q: Request) -> tuple[Panel, traded.Traded, int]:
    """The market as this run may see it: cut at its last session, with only the chosen shares open to the strategy."""
    return _cut(q, fingerprint())


@lru_cache(maxsize=1)
def _cut(q: Request, data: str) -> tuple[Panel, traded.Traded, int]:
    p, t = _market(q.universe, data)
    n = p.dates.get_loc(pd.Timestamp(q.last)) + 1
    p, t = p.until(n), traded.Traded(**{k: v.iloc[:n] for k, v in vars(t).items()})
    if q.shares or q.sector:
        chosen = [s in q.shares if q.shares else p.sector.get(s) == q.sector for s in p.symbols]
        p = replace(p, member=p.member & np.array(chosen))
    return p, t, p.dates.get_loc(pd.Timestamp(q.first))


def _weights(q: Request, k: int) -> pd.DataFrame:
    p = _inputs(q)[0]
    return SPECS[q.strategy].fn(p, **SPECS[q.strategy].configs(p.breadth)[k])


def join(p: Panel, parts: list[dict], made: dict[int, pd.DataFrame], start: int) -> pd.DataFrame:
    """One table of targets from the setting in force in each half-year, as `research._evaluate` joins them: a setting that
    gives no target on the day it takes over adopts what it was holding. The run's own first day is treated the same way."""
    out = pd.DataFrame(np.nan, p.dates, p.symbols)

    def standing(w, i):
        past = w.iloc[:i + 1].dropna(how="all")
        out.iloc[i] = past.iloc[-1].to_numpy() if len(past) else 0.0
    for x in parts:
        a, b, w = x["from"], x["to"], made[x["setting"]]
        if a >= len(p.dates):
            break
        out.iloc[a - 1:b] = w.iloc[a - 1:b].to_numpy()
        if out.iloc[a - 1].isna().all():
            standing(w, a - 1)
    if out.iloc[start].isna().all():
        standing(next(made[x["setting"]] for x in reversed(parts) if x["from"] - 1 <= start), start)
    return out


def _parts(q: Request, p: Panel) -> list[dict]:
    """Which setting decides from the close before row `from` up to the close before row `to`."""
    if q.setting != WALK:
        return [{"from": 1, "to": len(p.dates), "setting": int(q.setting)}]
    known, full = SPECS[q.strategy].configs(p.breadth), _market(q.universe, fingerprint())[0].dates
    out = []
    for f in folds(q.universe, q.strategy):
        a, b = full.get_loc(pd.Timestamp(f["from"])), full.get_loc(pd.Timestamp(f["to"]))
        if a < len(p.dates):
            out.append({"from": a, "to": min(b, len(p.dates) - 1), "setting": known.index(f["params"])})
    return out


FEES = ("brokerage", "brokerage_cap", "stt_buy", "stt_sell", "exchange", "stamp_buy", "sebi", "dp_charge")


def priced(c: CostModel | Schedule, fees: float, slippage: float):
    """Charges and slippage scaled separately."""
    if isinstance(c, Schedule):
        return Schedule(c.name, tuple((d, priced(x, fees, slippage)) for d, x in c.steps))
    return c if fees == slippage == 1 else replace(c, name=f"{c.name}, charges x{fees:g}, slippage x{slippage:g}",
                                                   **{n: getattr(c, n) * fees for n in FEES}, half_spread=c.half_spread * slippage, impact=c.impact * slippage)


SAME = {"traded": False, "dated": False, "early": False, "volume": False, "ticks": False, "lodged": False, "participation": 0.05, "fees": 1.0, "slippage": 1.0,
        "keep": 5, "delay": 1, "limits": False, "contracts": False}
MADE_REAL = {
    "traded": ("Prices as traded, whole shares", "Splits and dividends arrive as events. Adjusted prices hide them and let odd fractions trade."),
    "contracts": ("Real futures contracts", "Bought in whole lots, rolled every month, with margin set aside. The standard test uses share prices and borrows shares free of charge."),
    "dated": ("Charges as they were on each date", "The standard test charges today's rates on every date."),
    "early": ("Quantities fixed the evening before", "The standard test works out quantities at the very opening price it then trades at, which nobody can do."),
    "lodged": ("No interest on margin", "Cash lodged with the broker as margin earns nothing here."),
    "volume": ("Stuck prices and the day's real volume", "A share locked at its price limit cannot be traded, and an order takes only its part of what really traded that day."),
    "ticks": ("Spread of at least one price step", "Matters for cheap shares, where one step is a large part of the price."),
    "participation": ("Your limit on the share of volume", "How much of a day's trading one order may take."),
    "fees": ("Your multiple of charges", "Brokerage, taxes and exchange fees."), "slippage": ("Your multiple of slippage", "The spread and the push an order gives the price."),
    "keep": ("Your time limit for orders", "Sessions an unfinished order stays open."), "delay": ("Your delay before trading", "Sessions between a decision and its first chance to trade."),
    "limits": ("Risk limits", "The practice account's: largest share and sector, stops, no buying after a bad day, and out after a 12% fall.")}


def ladder(q: Request) -> list[tuple[str, str, dict]]:
    """Name, explanation and settings of each step from the standard backtester's assumptions to the ones asked for."""
    now = dict(SAME)
    out = [("Same assumptions as the standard backtester", "The event-driven engine under the old rules. The two must agree here.", dict(now))]
    real = q.rules == "realistic"
    want = {"contracts": q.book == "futures", "traded": real and q.book != "futures", "dated": q.charges == "dated", "early": real and q.book != "futures",
            "lodged": q.book == "futures", "volume": real, "ticks": real and q.slippage_times > 0, "participation": q.participation, "fees": q.fee_times,
            "slippage": q.slippage_times, "keep": q.keep, "delay": q.delay, "limits": q.limits}
    for k, v in want.items():
        if v != now[k]:
            now[k] = v
            if k == "contracts":
                now["keep"] = q.keep      # part of trading contracts, not a choice of its own
            out.append((*MADE_REAL[k], dict(now)))
    return out


def _run(q: Request, w: pd.DataFrame, s: dict) -> tuple[Run, object]:
    """The event engine under one set of assumptions. Also returns what names the share behind a contract."""
    p, t, start = _inputs(q)
    spec = SPECS[q.strategy]
    costs = priced(spec.costs, s["fees"], s["slippage"])
    if s["contracts"]:
        con, m = _contracts(q, w)
        at = lambda then, now: priced(then if s["dated"] else now, s["fees"], s["slippage"])
        cfg = Config(capital=q.capital, share_costs=at(DELIVERY_THEN, DELIVERY), future_costs=at(FUTURES_THEN, spec.costs), margin=Margin(), keep=s["keep"],
                     delay=s["delay"], margin_earns=not s["lodged"], funding="in order", sized="close")
        fills = Realistic(m["panel"], m["traded"], costs, s["participation"], s["ticks"], m["lots"]) if s["volume"] else Modelled(m["panel"], costs, s["participation"], m["lots"])
        run = simulate(m["panel"], futures.Book(w, con), cfg, fills=fills, instruments=m["instruments"], traded=m["traded"], lots=m["lots"], margins=m["margins"], start=start)
        return run, lambda c: con.share.get(c, c)
    rules = standard_rules(p, backtest.Config(capital=q.capital, costs=costs, participation=s["participation"], long_only=spec.long_only))
    cfg = replace(rules["config"], keep=s["keep"], delay=s["delay"], sized="close" if s["early"] else "open")
    if s["dated"]:
        cfg = replace(cfg, share_costs=priced(DELIVERY_THEN if spec.long_only else FUTURES_THEN, s["fees"], s["slippage"]))
    if s["volume"]:
        rules["fills"] = Realistic(p, t, costs, s["participation"], s["ticks"])
    if s["traded"]:
        rules["traded"] = t
    rules["config"] = cfg
    if s["limits"]:
        rules = next(r for name, r in limit_steps(rules, hedged=not spec.long_only) if name.startswith("all but"))
    return simulate(p, Weights(w), start=start, **rules), lambda c: c


def _contracts(q: Request, w: pd.DataFrame):
    """The futures these weights could have traded in: only contracts that could be picked while a share is wanted."""
    p, t, start = _inputs(q)
    table = futures.load()
    con = futures.Contracts(table, p, list(p.symbols))
    near = (w.ffill().fillna(0) != 0).rolling(20, min_periods=1).max().iloc[start - 1:] > 0
    ids = sorted({got[0] for s in p.symbols for d in near.index[near[s]] if (got := con.pick(s, str(d.date())))})
    if not ids:
        raise Refused("No pair was formed on these dates, or none had a futures contract that traded.")
    return con, con.market(ids, futures.adjusted_payouts(table, t))


def _brief(run: Run, cash: pd.Series) -> dict:
    done = measure.trades(run)[0]
    m = measure.metrics(run, cash, done)
    n = defaultdict(int)
    for o in run.orders:
        n[o.status] += 1
    return {k: m[k] for k in ("cagr", "total", "max_drawdown", "sharpe", "fills", "fees", "slippage", "slippage_rate", "cost_a_year", "turnover", "exposure", "trades", "end")} | {
        "orders": len(run.orders), "rejected": n["rejected"], "cancelled": n["cancelled"], "expired": n["expired"], "short_of_cash": sum("free cash" in o.note for o in run.orders)}


def _step(q: Request, w: pd.DataFrame, s: dict, detail: str = "") -> dict:
    """One run, in a worker process. Only the final one keeps its orders."""
    p, _, _ = _inputs(q)
    run, share = _run(q, w, s)
    out = {"brief": _brief(run, p.cash), "equity": run.curve["equity"], "stopped": run.stopped}
    if not detail:
        return out
    done, still = measure.trades(run)
    gains, other = measure.by_share(run, share)
    sectors = defaultdict(float)
    for x, v in gains.items():
        sectors[str(p.sector.get(x, "Other"))] += v
    line = lambda d: [{"name": k, "profit": v, "part": v / q.capital} for k, v in sorted(d.items(), key=lambda x: -x[1])]
    for t in done + still:
        t["share"] = share(t["symbol"])
    _write(detail, measure.order_rows(run, share), done, still)
    stops = [e.data | {"time": e.time.isoformat()} for e in run.log.of("TRADING_STOPPED")]
    return out | {"metrics": measure.metrics(run, p.cash, done), "exposure": run.curve["gross"] / run.curve["equity"], "shares": line(gains), "sectors": line(sectors), "other": line(other),
                  "endings": measure.endings(run), "open": len(still), "digest": run.log.digest(), "margin_calls": len(run.log.of("MARGIN_CALL")), "out": stops[0] if stops else None,
                  "write_offs": len(run.log.of("DELISTED")), "events": len(run.log.events)}


def _write(path: str, orders: list[dict], done: list[dict], still: list[dict]) -> None:
    db = sqlite3.connect(path)
    pack = lambda x: zlib.compress(json.dumps(clean(x), sort_keys=True).encode(), 6)
    with db:
        db.execute("create table orders(id integer primary key, share text, status text, by text, body blob)")
        db.execute("create table trades(id integer primary key, share text, state text, profit real, body blob)")
        db.executemany("insert into orders values(?,?,?,?,?)", [(o["id"], o["share"], o["status"], o["by"], pack(o)) for o in orders])
        db.executemany("insert into trades values(?,?,?,?,?)", [(i, t["share"], "open" if "closed" not in t else "won" if t["profit"] > 0 else "lost", t["profit"], pack(t))
                                                                for i, t in enumerate(done + still)])
        db.execute("create index by_status on orders(status)")
    db.close()


def execute(q: Request, detail: str, say=lambda text, at, of: None, run=map) -> dict:
    """Everything one request asks for. `q` has been through `check`. `run` is `map`, or a pool's."""
    data = fingerprint()
    p, _, start = _inputs(q)
    spec, parts, steps = SPECS[q.strategy], _parts(q, p), ladder(q)
    used = sorted({x["setting"] for x in parts})
    total = len(steps) + 2
    say("Working out what the strategy wanted", 1, total)
    w = join(p, parts, dict(zip(used, run(_weights, [q] * len(used), used))), start)
    say("Running the standard backtester", 2, total)
    cfg = backtest.Config(capital=q.capital, costs=spec.costs, long_only=spec.long_only)
    old = backtest.simulate(p, w, cfg, start)
    even = equal_weight(p)
    even = join(p, [{"from": 1, "to": len(p.dates), "setting": 0}], {0: even}, start)
    market = backtest.simulate(p, even, backtest.Config(capital=q.capital), start)
    free = steps[-1][2] | {"fees": 0.0, "slippage": 0.0, "ticks": False}
    jobs = [s for *_, s in steps] + [free]
    got = []
    for r in run(_step, [q] * len(jobs), [w] * len(jobs), jobs, [detail if i == len(steps) - 1 else "" for i in range(len(jobs))]):
        got.append(r)
        say("Replaying it order by order", min(2 + len(got), total), total)
    if fingerprint() != data or read_versions()["code"] != versions()["code"]:
        raise Refused("Prices or code changed while this was running, so its result was thrown away. Start QuantX again, then run it once more.")
    *rungs, nocost = got
    return _result(q, p, w, steps, old, market, rungs, nocost) | {"settings_used": [settings(q.strategy, p.breadth)[k] for k in used]}


def _result(q, p, w, steps, old, market, rungs, nocost) -> dict:
    last = rungs[-1]
    r, free = last["equity"].pct_change().iloc[1:], nocost["equity"].pct_change().iloc[1:]
    m, base, years = last["metrics"], market.returns, len(r) / backtest.ANN
    o = old.summary()
    standard = {"cagr": o["cagr"], "total": float(old.equity.iloc[-1] / q.capital - 1), "max_drawdown": o["max_drawdown"], "sharpe": o["sharpe"], "fills": old.orders, "fees": old.fees,
                "slippage": old.slippage, "slippage_rate": old.slippage / float((old.turnover * old.equity).sum()) if old.orders else 0.0, "cost_a_year": o["annual_cost_drag"],
                "turnover": o["annual_turnover"], "exposure": float(old.weights.abs().sum(axis=1).mean()), "end": float(old.equity.iloc[-1])}
    names = [{"name": n, "why": why, **x["brief"], "change": x["brief"]["cagr"] - (rungs[i - 1]["brief"]["cagr"] if i else x["brief"]["cagr"])} for i, ((n, why, _), x) in enumerate(zip(steps, rungs))]
    same = {"gap": float((rungs[0]["equity"] - old.equity).abs().max()), "fills": [old.orders, rungs[0]["brief"]["fills"]]}
    same["agree"] = same["gap"] < 1 and same["fills"][0] == same["fills"][1]
    b = market.summary()
    src = measure.sources(r, free, base, p.cash)
    costs = {"free": nocost["brief"]["cagr"], "paid": m["cagr"], "taken": nocost["brief"]["cagr"] - m["cagr"], "market": b["cagr"]}
    costs["material"] = costs["taken"] > measure.MATERIAL
    costs["flipped"] = bool(costs["free"] > costs["market"] >= costs["paid"])
    every = 1 if len(r) < 500 else 5
    keep = sorted({*range(0, len(last["equity"]), every), len(last["equity"]) - 1})
    grown = lambda e: (e / e.iloc[0]).iloc[keep].round(5).tolist()
    out = {
        "request": asdict(q), "period": {"first": q.first, "last": q.last, "sessions": len(r), "years": years}, "metrics": m, "standard": standard,
        "market": {k: b[k] for k in ("cagr", "max_drawdown", "sharpe", "sortino", "calmar")}, "same": same, "steps": names, "costs": costs, "sources": src,
        "conditions": measure.by_condition(r, base, conditions(p)), "years": [y | {"market": z["total"]} for y, z in zip(measure.calendar(r), measure.calendar(base))],
        "curve": {"dates": [str(d.date()) for d in last["equity"].index[keep]], "event": grown(last["equity"]), "standard": grown(old.equity), "market": grown(market.equity),
                  "drawdown": drawdown(last["equity"]).iloc[keep].round(5).tolist(), "exposure": last["exposure"].iloc[keep].round(4).tolist()},
        **{k: last[k] for k in ("shares", "sectors", "other", "endings", "open", "digest", "margin_calls", "out", "write_offs", "events", "stopped")}, "orders": last["brief"],
        "asked_nothing": not bool((w.iloc[p.dates.get_loc(pd.Timestamp(q.first)):].fillna(0) != 0).to_numpy().any())}
    out["why"], out["notes"] = why(out), notes(q, out)
    return clean(out)


def pts(x: float) -> str:
    return f"{abs(x) * 100:.1f} points"


def on(day) -> str:
    d = pd.Timestamp(day)
    return f"{d.day} {d:%b %Y}"


def why(x: dict) -> list[str]:
    """The comparison in sentences. Each is read off the numbers above it."""
    old, new, steps = x["standard"], x["metrics"], x["steps"]
    if not x["same"]["agree"]:
        return [f"The two engines did not agree under identical assumptions: they differ by up to Rs {x['same']['gap']:,.0f}. Until that is explained, the differences below cannot be trusted."]
    out = ["Under identical assumptions the two engines made the same trades and ended within one rupee of each other at every close, so everything that differs comes from the assumptions."]
    gap = new["cagr"] - old["cagr"]
    if len(steps) == 1:
        return out + ["Nothing else was changed, so the results are the same."]
    out.append(f"The event-driven result is {pts(gap)} a year {'higher' if gap > 0 else 'lower'}." if abs(gap) >= 0.0005 else "The yearly return is the same to a tenth of a point.")
    big = [s for s in sorted(steps[1:], key=lambda s: -abs(s["change"])) if abs(s["change"]) >= 0.001][:3]
    if big:
        out.append("The largest changes: " + "; ".join(f"{s['name'][0].lower() + s['name'][1:]} {'added' if s['change'] > 0 else 'took'} {pts(s['change'])}" for s in big) + ".")
        out.append("Each step is measured with the ones before it already in place. In another order the parts would be somewhat different, but not the total.")
    if x["orders"]["rejected"] + x["orders"]["expired"]:
        out.append(f"{x['orders']['rejected']} orders were rejected and {x['orders']['expired']} ran out of time. The standard backtester does not keep orders, so it cannot show this.")
    if gap > 0.0005:
        out.append("A higher return here does not mean that the strategy is better. The rules of the replay changed, and nothing about the strategy did.")
    return out


def notes(q: Request, x: dict) -> list[str]:
    """What a reader must know before believing this run."""
    out = []
    if x["stopped"]:
        out.append(f"The run ended early: {x['stopped']}.")
    if x["out"]:
        out.append(f"The risk limits closed everything on {on(x['out']['time'][:10])} after a fall of {-x['out']['fall']:.1%}. The account stayed in cash from then on.")
    if x["asked_nothing"]:
        out.append("The strategy never asked for a trade on these dates, so this is only interest on cash.")
    if q.setting != WALK:
        out.append("You picked this setting today, knowing how the past turned out. Only the walk-forward choice, made from earlier data alone, says anything about the future.")
    if q.shares:
        out.append("You picked these shares today. Shares that come to mind are often the ones that did well, and that makes any past result look better than it was.")
    if (q.shares or q.sector) and q.setting == WALK:
        out.append("The settings were chosen on the whole list, not on these shares alone.")
    if q.book == "shares":
        out.append("This could not have been traded: shares cannot be held short overnight in the Indian cash market. It is a what-if on share prices. Futures are the real way.")
    if x["period"]["years"] < 3:
        out.append(f"{x['period']['years']:.1f} years is too short to tell skill from luck.")
    return out


# --- the permanent record

def read_versions() -> dict:
    here = Path(__file__).parent
    files = sorted({f for x in CODE for f in here.glob(x)})
    one = lambda fs: hashlib.sha256(b"".join(f.read_bytes().replace(b"\r\n", b"\n") for f in fs)).hexdigest()[:16]
    return {"code": one(files), "strategy": one([here / "strategies.py"]), "python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__}


VERSIONS = read_versions()          # of the code that is loaded, not of what the files say later


def versions() -> dict:
    """What produced a result. The same request, code and data give the same result, event for event."""
    return VERSIONS


class Store:
    """Every run asked for and how it ended. Rows are chained by hash, and the database refuses changes and deletions."""

    def __init__(self, path: Path = STORE):
        self.path, self.lock = path, Lock()
        with self._open() as db:
            db.executescript("""
                create table if not exists rows(id integer primary key, time text not null, kind text not null, run integer not null, key text not null,
                  body text not null, prev text not null, hash text not null);
                create trigger if not exists keep_rows before delete on rows begin select raise(abort, 'the record is append-only'); end;
                create trigger if not exists keep_values before update on rows begin select raise(abort, 'the record is append-only'); end;""")

    def _open(self):
        db = sqlite3.connect(self.path, factory=_Closing)
        return db

    def add(self, kind: str, body: dict, run: int = 0, key: str = "") -> int:
        """Without a run number the row begins the next run. Returns the number."""
        with self.lock, self._open() as db:
            db.execute("begin immediate")
            last = db.execute("select id, hash from rows order by id desc limit 1").fetchone() or (0, "")
            run = run or db.execute("select coalesce(max(run), 0) + 1 from rows").fetchone()[0]
            row = (last[0] + 1, datetime.now(timezone.utc).isoformat(timespec="seconds"), kind, run, key, json.dumps(clean(body), sort_keys=True), last[1])
            db.execute("insert into rows values(?,?,?,?,?,?,?,?)", (*row, _hash(row)))
        return run

    def rows(self, where: str = "1", args=()) -> list[dict]:
        with self._open() as db:
            got = db.execute(f"select id, time, kind, run, key, body from rows where {where} order by id", args).fetchall()
        return [{"id": i, "time": t, "kind": k, "run": r, "key": key, "body": json.loads(b)} for i, t, k, r, key, b in got]

    def intact(self) -> bool:
        prev = ""
        with self._open() as db:
            for *row, h in db.execute("select * from rows order by id"):
                if row[-1] != prev or _hash(row) != h:
                    return False
                prev = h
        return True

    def runs(self) -> list[dict]:
        """One line for each run, newest first."""
        out = {}
        with self._open() as db:
            for i, t, kind, run, key, body in db.execute("select id, time, kind, run, key, case kind when 'done' then json_extract(body, '$.line') else body end from rows order by id"):
                b = json.loads(body)
                if kind == "asked":
                    out[run] = {"run": run, "time": t, "key": key, "request": b["request"], "versions": b["versions"], "state": "interrupted"}
                else:
                    out[run] |= {"state": kind, "ended": t} | b
        return sorted(out.values(), key=lambda x: -x["run"])

    def result(self, run: int) -> dict | None:
        got = self.rows("run = ? and kind = 'done'", (run,))
        return got[0]["body"]["result"] if got else None

    def same(self, key: str) -> int | None:
        with self._open() as db:
            got = db.execute("select run from rows where key = ? and kind = 'done' order by id desc limit 1", (key,)).fetchone()
        return got[0] if got else None


class _Closing(sqlite3.Connection):
    def __exit__(self, *e):
        try:
            return super().__exit__(*e)
        finally:
            self.close()


def _hash(row) -> str:
    return hashlib.sha256("\x1f".join(map(str, row)).encode()).hexdigest()


def key_of(q: Request) -> str:
    return hashlib.sha256(json.dumps([asdict(q), fingerprint(), versions()], sort_keys=True).encode()).hexdigest()[:24]


def verdicts() -> dict[str, dict]:
    """What the independent tests concluded about each strategy, if they were run on today's data."""
    f = DATA / "evidence" / "summary.json"
    if not f.exists():
        return {}
    s = json.loads(f.read_text())
    return {f"{x['universe']} {x['strategy']}": {"verdict": x["verdict"], "alpha": x["alpha"], "failed": x["failed"], "period": s["period"]} for x in s["strategies"]}


# --- one run at a time, in its own processes

def _stay_with(parent=None) -> None:
    """A worker must not outlive QuantX."""
    Thread(target=lambda: (multiprocessing.parent_process().join(), os._exit(1)), daemon=True).start()


class Runner:
    def __init__(self, store: Store | None = None, detail: Path = DETAIL, workers: int = 4):
        self._store, self.detail, self.workers = store, detail, workers
        self.busy, self.pool = Lock(), None
        self.state = {"running": False, "run": None, "step": "", "at": 0, "of": 0, "error": ""}
        self.stopping = False

    @property
    def store(self) -> Store:
        self._store = self._store or Store()
        return self._store

    def start(self, q: Request) -> dict:
        """Begin a checked request in the background. One already done with the same code and data is not run again."""
        key = key_of(q)
        if done := self.store.same(key):
            return {"run": done, "again": True}
        if not self.busy.acquire(blocking=False):
            raise RuntimeError("Another simulation is running. Wait for it to finish, or stop it.")
        try:
            n = self.store.add("asked", {"request": asdict(q), "versions": versions() | {"data": fingerprint()}}, key=key)
        except BaseException:
            self.busy.release()
            raise
        self.stopping = False
        self.state = {"running": True, "run": n, "step": "Opening the price history", "at": 0, "of": 0, "error": ""}
        Thread(target=self._work, args=(q, n, key), daemon=True).start()
        return {"run": n, "again": False}

    def stop(self) -> None:
        self.stopping = True
        if pool := self.pool:
            pool.kill_workers()

    def _work(self, q: Request, n: int, key: str) -> None:
        self.detail.mkdir(parents=True, exist_ok=True)
        tmp, t0 = self.detail / f"{n}.tmp", datetime.now(timezone.utc)
        tmp.unlink(missing_ok=True)
        error = ""
        try:
            with self._pool() as self.pool:
                def say(text, at, of):
                    if self.stopping:
                        raise Refused("stopped")
                    self.state.update(step=text, at=at, of=of)
                x = execute(q, str(tmp), say, self.pool.map)
            if self.stopping:
                raise Refused("stopped")
            sha = hashlib.sha256(tmp.read_bytes()).hexdigest()
            tmp.replace(self.detail / f"{n}.db")
            m = x["metrics"]
            line = {k: m[k] for k in ("cagr", "max_drawdown", "sharpe", "trades")} | {"standard": x["standard"]["cagr"], "market": x["market"]["cagr"], "agree": x["same"]["agree"]}
            self.store.add("done", {"line": line, "result": x, "detail": sha, "seconds": (datetime.now(timezone.utc) - t0).total_seconds()}, n, key)
        except BaseException as e:
            tmp.unlink(missing_ok=True)
            if self.stopping:
                self.store.add("stopped", {"error": "Stopped before it finished."}, n, key)
            else:
                known = isinstance(e, Refused)
                error = str(e) if known else "The simulation broke down. The details are in the QuantX window on the computer."
                if not known:
                    logging.getLogger("uvicorn.error").error("simulation %s failed", n, exc_info=e)
                self.store.add("failed", {"error": error, "kind": type(e).__name__}, n, key)
        finally:
            self.pool = None
            self.state |= {"running": False, "error": error, "stopped": self.stopping}
            self.busy.release()

    def _pool(self):
        return ProcessPoolExecutor(self.workers, mp_context=multiprocessing.get_context("spawn"), initializer=_stay_with)

    def listing(self, run: int, what: str, state: str = "", share: str = "", worst: bool = False, page: int = 0, size: int = 100) -> dict | None:
        """One page of a run's orders or trades."""
        f = self.detail / f"{run}.db"
        if not f.exists():
            return None
        field = {"orders": "status", "trades": "state"}[what]
        where, args = ["1"], []
        for name, v in ((field, state), ("share", share)):
            if v:
                where.append(f"{name} = ?")
                args.append(v)
        with sqlite3.connect(f"file:{f.as_posix()}?mode=ro", uri=True, factory=_Closing) as db:
            counts = dict(db.execute(f"select {field}, count(*) from {what} group by 1"))
            total = db.execute(f"select count(*) from {what} where {' and '.join(where)}", args).fetchone()[0]
            got = db.execute(f"select body from {what} where {' and '.join(where)} order by {'profit, id' if what == 'trades' and worst else 'id'} limit ? offset ?", (*args, size, page * size))
            return {"counts": counts, "total": total, "page": page, "size": size, "rows": [json.loads(zlib.decompress(b)) for (b,) in got]}

    def untouched(self, run: int) -> bool:
        """Whether the stored orders are the ones the record was made from."""
        got = self.store.rows("run = ? and kind = 'done'", (run,))
        f = self.detail / f"{run}.db"
        return bool(got) and f.exists() and hashlib.sha256(f.read_bytes()).hexdigest() == got[0]["body"]["detail"]

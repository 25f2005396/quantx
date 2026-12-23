"""Runs every strategy through the same validation protocol and stores the evidence.

For each strategy: backtest every grid configuration net of costs; pick parameters on a trailing
three-year window and trade them for the next six months; stitch those target weights and simulate
them once, so switching parameters pays its own costs. Only the stitched result is reported.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import replace
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import DATA, universe
from .backtest import Config, simulate
from .data import fingerprint, load, quality
from .risk import ANN, drawdown, kupiec, sharpe, stats
from .strategies import SPECS, equal_weight
from .validation import bootstrap_sharpe, deflated_sharpe, market_adjusted, mean_interval, nw_tstat, pbo, walk_forward

WARMUP = 252   # sessions before any strategy may trade
GATES = {"t_stat": 2.0, "dsr": 0.95, "pbo": 0.20}


def _config(spec, k=1.0) -> Config:
    return Config(costs=spec.costs.scaled(k) if k != 1 else spec.costs, long_only=spec.long_only)


def _grid(job: tuple[str, str]) -> tuple[list[pd.DataFrame], pd.DataFrame]:
    slug, name = job
    p, spec = load(slug), SPECS[name]
    W = [spec.fn(p, **c) for c in spec.configs(p.breadth)]
    R = pd.DataFrame({i: simulate(p, w, _config(spec), WARMUP).returns for i, w in enumerate(W)})
    return W, R


def _evaluate(args) -> dict:
    (slug, name), W, R, bench, trial_sr = args
    p, spec = load(slug), SPECS[name]
    configs = spec.configs(p.breadth)
    # A long-only book must beat the equal-weight universe; a market-neutral one must beat cash.
    cash = p.cash.reindex(bench.index)
    base = bench if spec.long_only else cash
    active = R.sub(base, axis=0)
    offset = len(p.dates) - len(R)
    folds = walk_forward(active, 0)
    stitched = pd.DataFrame(np.nan, p.dates, p.symbols)
    for a, b, k in folds:
        a, b = a + offset, b + offset
        block = W[k].iloc[a - 1:b - 1]          # decisions that trade on rows a..b-1
        stitched.iloc[a - 1:b - 1] = block.to_numpy()
        if block.iloc[0].isna().all():          # adopt the new config's standing target at the switch
            past = W[k].iloc[:a].dropna(how="all")
            stitched.iloc[a - 1] = past.iloc[-1].to_numpy() if len(past) else 0.0
    start = folds[0][0] + offset - 1
    res = simulate(p, stitched, _config(spec), start)
    r = res.returns
    b = base.reindex(r.index)
    act = r - b
    sens = {str(k): sharpe(r if k == 1 else simulate(p, stitched, _config(spec, k), start).returns, cash) for k in (0, 1, 2, 3)}
    twice = simulate(p, stitched, _config(spec, 2), start).returns - b
    m = {"t_stat": nw_tstat(act), **deflated_sharpe(act, trial_sr), "pbo": pbo(active.to_numpy()),
         "active_return": float(act.mean() * ANN), "active_at_2x_costs": float(twice.mean() * ANN),
         "sharpe_ci": bootstrap_sharpe(r - cash.reindex(r.index)), "active_ci": mean_interval(act),
         **market_adjusted(r - cash.reindex(r.index), (bench - cash).reindex(r.index))}
    fails = []
    if m["t_stat"] < GATES["t_stat"]:
        fails.append(f"active-return t-stat {m['t_stat']:.2f} is below {GATES['t_stat']:g}")
    if m["dsr"] < GATES["dsr"]:
        fails.append(f"deflated Sharpe probability {m['dsr']:.2f} is below {GATES['dsr']}")
    if m["pbo"] > GATES["pbo"]:
        fails.append(f"overfitting probability {m['pbo']:.2f} is above {GATES['pbo']}")
    if m["active_at_2x_costs"] <= 0:
        fails.append("no active return left at twice the assumed costs")
    # Rejection has two meanings: shown to lose against the benchmark, or simply not shown to beat it.
    verdict = "accepted" if not fails else "negative" if m["active_ci"][1] < 0 else "unproven"
    eq = (1 + r).cumprod()
    weekly = eq.iloc[::5]
    year = lambda x: ((1 + x).groupby(x.index.year).prod() - 1)
    return {
        "name": name, "hypothesis": spec.hypothesis, "math": spec.math, "assumptions": spec.assumptions,
        "costs": spec.costs.name, "benchmark": "equal-weight universe" if spec.long_only else "cash",
        "accepted": not fails, "verdict": verdict, "failures": fails, "oos": res.summary(), "validation": m,
        "cost_sensitivity": sens, "var_test": kupiec(r),
        "grid": [{"params": c, "sharpe": sharpe(R[i], cash), "active_return": float(active[i].mean() * ANN)}
                 for i, c in enumerate(configs)],
        "folds": [{"from": str(R.index[a].date()), "to": str(R.index[z - 1].date()), "params": configs[k],
                   "active_return": float(act.loc[R.index[a]:R.index[z - 1]].mean() * ANN)} for a, z, k in folds],
        "curve": {"dates": [str(d.date()) for d in weekly.index], "strategy": weekly.round(4).tolist(),
                  "benchmark": (1 + b).cumprod().iloc[::5].round(4).tolist(),
                  "drawdown": drawdown(eq).iloc[::5].round(4).tolist()},
        "years": [{"year": int(y), "strategy": float(v), "benchmark": float(year(b)[y])} for y, v in year(r).items()]}


def _benchmarks(slug: str) -> tuple[pd.Series, pd.Series]:
    p, u = load(slug), universe.get(slug)
    # The same basket built the wrong way, from today's list, to show what hindsight is worth.
    today = u.members_on(p.dates[-1])
    hindsight = replace(p, member=pd.DataFrame({s: s in today for s in p.symbols}, p.dates))
    return tuple(simulate(x, equal_weight(x), Config(), WARMUP).returns for x in (p, hindsight))


def _report(slug: str, out: list[dict], bench: pd.Series, biased: pd.Series, trials: int) -> dict:
    p, u = load(slug), universe.get(slug)
    first = out[0]["folds"][0]["from"]
    official = p.index[u.index].pct_change().loc[first:]
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "data": fingerprint(), "universe": u.name,
              "period": {"first": str(p.dates[0].date()), "last": str(p.dates[-1].date()), "oos_from": first},
              "gates": GATES, "benchmarks": {"equal-weight universe": stats(bench.loc[first:], p.cash),
                                             f"{u.name} price index": stats(official, p.cash),
                                             "Today's members, with hindsight": stats(biased.loc[first:], p.cash)},
              "caveats": [
                  f"Each date uses the {u.name} as it was then, including stocks later dropped or delisted. The hindsight "
                  "row holds today's members throughout and shows what ignoring this would have added.",
                  f"All {trials} configurations tried, across both universes, count as trials in the deflated Sharpe ratio.",
                  "Delisted stocks are priced from NSE's archive without dividends, about 1% a year on those stocks.",
                  f"{u.name} is a price index without dividends; strategies and the basket include them.",
                  "Idle cash earns, and Sharpe ratios subtract, India's 3-month rate for the month before (OECD).",
                  "Active return ignores market exposure; alpha removes it. Beta above 1 flatters the first in a rising market.",
                  "These years have been studied before, so they are not untouched. Only sessions after 2026-12-22 are.",
                  "Fills use daily opening prices with modelled spread and impact, not recorded quotes. Taxes are excluded."],
              "quality": quality(p), "strategies": out}
    if u.breadth > 1:
        report["caveats"].append("Pairs assumes every stock can be shorted through futures. Many mid-caps have none, so its result here is optimistic.")
    DATA.joinpath(f"research_{slug}.json").write_text(json.dumps(report))
    print(f"\n{u.name}, out of sample from {first}")
    for n, s in report["benchmarks"].items():
        print(f"  {n:32s} CAGR {s['cagr']:6.1%}  Sharpe {s['sharpe']:5.2f}  maxDD {s['max_drawdown']:.1%}")
    for s in out:
        o, v = s["oos"], s["validation"]
        print(f"  {s['name']:32s} CAGR {o['cagr']:6.1%}  Sharpe {o['sharpe']:5.2f}  maxDD {o['max_drawdown']:.1%}  "
              f"turnover {o['annual_turnover']:.1f}x  active t {v['t_stat']:5.2f}  DSR {v['dsr']:.2f}  PBO {v['pbo']:.2f}  "
              f"{s['verdict']}  beta {v['beta']:.2f}  alpha {v['alpha']:+.1%} (t {v['alpha_t']:.2f})")
    return report


def run() -> dict[str, dict]:
    t0 = time.time()
    slugs = list(universe.UNIVERSES)
    jobs = [(u, s) for u in slugs for s in SPECS]
    # A few processes, not one per job, so the machine remains usable.
    with ProcessPoolExecutor(min(5, os.cpu_count() or 1)) as pool:
        benches = dict(zip(slugs, pool.map(_benchmarks, slugs)))
        grids = dict(zip(jobs, pool.map(_grid, jobs)))
        # Every configuration of every strategy on every universe counts as a trial: that is how many we looked at.
        trials, cash = [], {u: load(u).cash for u in slugs}
        for (u, s), (_, R) in grids.items():
            a = R.sub(benches[u][0] if SPECS[s].long_only else cash[u].reindex(R.index), axis=0)
            trials += list((a.mean() / a.std()).fillna(0))
        done = dict(zip(jobs, pool.map(_evaluate, [(j, *grids[j], benches[j[0]][0], trials) for j in jobs])))
    print(f"{len(trials)} configurations, {time.time() - t0:.0f}s")
    return {u: _report(u, [done[u, s] for s in SPECS], *benches[u], len(trials)) for u in slugs}

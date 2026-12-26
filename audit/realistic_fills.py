"""What does each realistic assumption cost? The published walk-forward run of every strategy, with the assumptions of the
standard backtester replaced one at a time, in a fixed order. Reads data/; writes only the cache of traded prices.
    python audit/realistic_fills.py [nifty200|nifty50 ...]
"""
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from match_engines import walk_forward  # noqa: E402
from quantx import research, universe  # noqa: E402
from quantx.backtest import ANN, stats  # noqa: E402
from quantx.data import load  # noqa: E402
from quantx.sim import traded  # noqa: E402
from quantx.sim.compare import Weights, realistic_steps  # noqa: E402
from quantx.sim.engine import simulate  # noqa: E402
from quantx.strategies import SPECS  # noqa: E402


def job(x):
    slug, name, bench = x
    p = load(slug)
    t = traded.load(p)
    W, R = research._grid((slug, name))
    w, cfg, start = walk_forward(slug, name, W, R, bench)
    steps = realistic_steps(p, cfg, t)
    last = steps[-1][1]
    out = []
    for label, rules in steps + [("(all of it, one session later)", last | {"config": replace(last["config"], delay=2)})]:
        r = simulate(p, Weights(w), start=start, **rules)
        e = r.curve["equity"]
        years = len(r.returns) / ANN
        out.append((label, stats(r.returns)["cagr"], float((e / e.cummax() - 1).min()), len(r.fills), r.account.fees / years / e.mean(),
                    sum(abs(f.qty) * abs(f.price - f.reference) for f in r.fills) / years / e.mean(), sum(o.status == "expired" for o in r.orders),
                    sum("free cash" in o.note for o in r.orders), r.account.payouts, r.curve["cash"].min()))
    return slug, name, out


if __name__ == "__main__":
    slugs = sys.argv[1:] or list(universe.UNIVERSES)
    with ProcessPoolExecutor(min(5, os.cpu_count() or 1)) as pool:
        bench = dict(zip(slugs, (b[0] for b in pool.map(research._benchmarks, slugs))))
        for slug, name, out in pool.map(job, [(u, s, bench[u]) for u in slugs for s in SPECS]):
            print(f"\n{slug} {name}\n{'':50s} yearly   change  worst fall   fills  fees/yr  slippage/yr  expired  cut for cash")
            before = None
            for label, cagr, fall, fills, fees, slip, expired, cut, *_ in out:
                print(f"{label:50s} {cagr:7.2%} {'' if before is None else format(cagr - before, '+8.2%'):>8s}  {fall:9.1%}  {fills:7,}  {fees:6.2%}  {slip:10.2%}  {expired:7,}  {cut:7,}", flush=True)
                before = cagr

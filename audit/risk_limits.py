"""What do the risk limits cost and what do they protect? The published walk-forward run of every strategy with realistic
fills, first without limits and then with the practice account's, one at a time. Stops also leave less money invested,
which by itself makes falls smaller, so one more run holds as much as the run with stops did and uses none. It is a
yardstick, not a strategy: the amount is known only afterwards. Reads data/, writes nothing new.
    python audit/risk_limits.py [nifty200|nifty50 ...]
"""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from match_engines import walk_forward  # noqa: E402
from quantx import research, universe  # noqa: E402
from quantx.backtest import ANN, stats  # noqa: E402
from quantx.data import load  # noqa: E402
from quantx.sim import traded  # noqa: E402
from quantx.sim.compare import Weights, limit_steps, realistic_steps  # noqa: E402
from quantx.sim.engine import simulate  # noqa: E402
from quantx.strategies import SPECS  # noqa: E402


def job(x):
    slug, name, bench = x
    p = load(slug)
    W, R = research._grid((slug, name))
    w, cfg, start = walk_forward(slug, name, W, R, bench)
    real = realistic_steps(p, cfg, traded.load(p))[-1][1]
    out = []
    steps = [(label, w, rules) for label, rules in limit_steps(real, not cfg.long_only)]
    held = {}
    while steps:
        label, weights, rules = steps.pop(0)
        r = simulate(p, Weights(weights), start=start, **rules)
        held[label] = float((r.curve["gross"] / r.curve["equity"]).mean()), rules
        if label.startswith("stops"):
            before, calm = held["no buying after a 2% daily loss"]
            steps.insert(0, ("   as much invested, but no stops", w * (held[label][0] / before), calm))
        s, e = stats(r.returns, p.cash), r.curve["equity"]
        guards = [o for o in r.orders if o.by == "guard" and o.fills]
        gone = r.log.of("TRADING_STOPPED")
        out.append((label, s["cagr"], s["max_drawdown"], s["sharpe"], float(r.returns.min()), float((r.curve["gross"] / e).mean()),
                    sum(o.stop is not None for o in guards), sum(o.limit is not None for o in guards), len(r.log.of("PUT_OFF")),
                    (r.account.fees + sum(abs(f.qty) * abs(f.price - f.reference) for f in r.fills)) / e.mean() / (len(r.returns) / ANN), str(gone[0].time.date()) if gone else ""))
    return slug, name, out


if __name__ == "__main__":
    slugs = sys.argv[1:] or list(universe.UNIVERSES)
    with ProcessPoolExecutor(8) as pool:
        bench = dict(zip(slugs, (b[0] for b in pool.map(research._benchmarks, slugs))))
        for slug, name, out in pool.map(job, [(u, s, bench[u]) for u in slugs for s in SPECS]):
            print(f"\n{slug} {name}\n{'':42s} yearly  worst fall  Sharpe  worst day  invested  stops  targets  put off  costs/yr  stopped on")
            for label, cagr, fall, sharpe, day, gross, stops, targets, late, cost, gone in out:
                print(f"{label:42s} {cagr:6.1%}  {fall:9.1%}  {sharpe:6.2f}  {day:8.1%}  {gross:8.0%}  {stops:5d}  {targets:7d}  {late:7d}  {cost:7.2%}  {gone}", flush=True)

"""Does the event-driven simulator reproduce the standard backtester on real data?

Every setting of every strategy on both stock lists, plus the walk-forward run that the Strategies page reports, with the
same assumptions in both engines. Also works weights out again with the later data deleted. Reads data/, writes nothing.
    python audit/match_engines.py
"""
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quantx import DATA, research, universe  # noqa: E402
from quantx.data import fingerprint, load  # noqa: E402
from quantx.sim.compare import match, weights_use_only_the_past  # noqa: E402
from quantx.strategies import SPECS  # noqa: E402


def line(p, w, cfg, start):
    r = match(p, w, cfg, start)
    new = r["event"]
    return {"equity": r["equity_gap"], "fees": abs(r["fees"][0] - r["fees"][1]), "slippage": abs(r["slippage"][0] - r["slippage"][1]),
            "same_counts": r["fills"][0] == r["fills"][1] and r["partial"][0] == r["partial"][1], "fills": r["fills"][0], "partial": r["partial"][0],
            "cut": sum("free cash" in o.note for o in new.orders), "delisted": len(new.log.of("DELISTED")), "cagr": r["standard"].summary()["cagr"]}


def job(x):
    slug, name, bench = x
    p, spec = load(slug), SPECS[name]
    W, R = research._grid((slug, name))
    rows = [line(p, w, research._config(spec), research.WARMUP) for w in W]
    stitched, cfg, start = walk_forward(slug, name, W, R, bench)
    walk = line(p, stitched, cfg, start)
    saved = json.loads((DATA / f"research_{slug}.json").read_text())
    published = next(s for s in saved["strategies"] if s["name"] == name)["oos"]["cagr"]
    c = spec.configs(p.breadth)[0]
    n = len(p.dates)
    late = weights_use_only_the_past(p, lambda q: spec.fn(q, **c), W[0], [600, 900, 1300, 1700, 2100, n - 30])
    return slug, name, rows, walk, published, saved["data"], late


def walk_forward(slug, name, W, R, bench):
    """The weights, settings and first row of the walk-forward run, as the research code hands them to its backtester."""
    asked, real = [], research.simulate
    research.simulate = lambda *a: asked.append(a) or real(*a)      # listen in on the walk-forward run
    try:
        research._evaluate(((slug, name), W, R, bench, [0.0, 0.01, 0.02]))
    finally:
        research.simulate = real
    return asked[0][1:]


if __name__ == "__main__":
    ok = True
    slugs = list(universe.UNIVERSES)
    with ProcessPoolExecutor(min(5, os.cpu_count() or 1)) as pool:
        bench = dict(zip(slugs, (b[0] for b in pool.map(research._benchmarks, slugs))))
        for slug, name, rows, walk, published, data, late in pool.map(job, [(u, s, bench[u]) for u in slugs for s in SPECS]):
            every = rows + [walk]
            worst = {k: max(r[k] for r in every) for k in ("equity", "fees", "slippage")}
            good = max(worst.values()) < 0.01 and all(r["same_counts"] for r in every) and not late and (data != fingerprint() or abs(published - walk["cagr"]) < 1e-12)
            ok &= good
            print(f"{'same' if good else 'DIFFERENT':9s} {slug:8s} {name:14s} runs {len(every):2d}  fills {sum(r['fills'] for r in every):7,}  partial {sum(r['partial'] for r in every):4d}  "
                  f"cut for cash {sum(r['cut'] for r in every):6,}  delisted {sum(r['delisted'] for r in every):3d}  largest gap Rs {max(worst.values()):.1e}  "
                  f"walk-forward {walk['cagr']:.4%}, published {published:.4%}  peeking on {late or 'no date'}", flush=True)
    raise SystemExit(0 if ok else 1)

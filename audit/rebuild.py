"""Rebuild daily series behind the published research, with independent selection and stitching code.
Read-only: writes pickles to the folder given as the first argument, never to data/."""
import json, os, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from quantx import data, universe
from quantx.backtest import Config, simulate
from quantx.strategies import SPECS, equal_weight

def job(a):
    slug, name, out = a
    p = data.load(slug)
    if name == "bench":
        r = simulate(p, equal_weight(p), Config(), 252); r.returns.to_pickle(f"{out}/{slug}_bench.pkl"); return
    spec = SPECS[name]; cfg = lambda k=1: Config(costs=spec.costs.scaled(k) if k != 1 else spec.costs, long_only=spec.long_only)
    W = [spec.fn(p, **c) for c in spec.configs(p.breadth)]
    R = pd.DataFrame({i: simulate(p, w, cfg(), 252).returns for i, w in enumerate(W)})
    base = simulate(p, equal_weight(p), Config(), 252).returns if spec.long_only else p.cash.reindex(R.index)
    A = R.sub(base, axis=0)
    # own walk-forward: position in calendar rows, chosen on rows strictly before the fold
    n, off = len(A), len(p.dates) - len(A); T = pd.DataFrame(np.nan, p.dates, p.symbols); picks = []
    for s in range(756, n, 126):
        w = A.iloc[s - 756:s]; k = int((w.mean() / w.std()).fillna(-np.inf).to_numpy().argmax()); e = min(s + 126, n); picks.append(k)
        first = s + off - 1
        T.iloc[first:e + off - 1] = W[k].iloc[first:e + off - 1].to_numpy()
        if T.iloc[first].isna().all():
            h = W[k].iloc[:first + 1].dropna(how="all"); T.iloc[first] = h.iloc[-1].to_numpy() if len(h) else 0.0
    st = 756 + off - 1
    res = {k: simulate(p, T, cfg(k), st) for k in (0, 1, 2)}
    pd.to_pickle({"R": R, "A": A, "base": base, "picks": picks, "oos": {k: v.returns for k, v in res.items()}, "turnover": res[1].turnover,
                  "weights": res[1].weights, "targets": T}, f"{out}/{slug}_{name}.pkl")

if __name__ == "__main__":
    out = sys.argv[1]; jobs = [(u, s, out) for u in universe.UNIVERSES for s in ["bench", *SPECS]]
    with ProcessPoolExecutor(6) as ex: list(ex.map(job, jobs))
    for u in universe.UNIVERSES:
        rep = {s["name"]: s for s in json.loads((ROOT / f"data/research_{u}.json").read_text())["strategies"]}
        for s in SPECS:
            d = pd.read_pickle(f"{out}/{u}_{s}.pkl"); r = d["oos"][1]; x = rep[s]
            print(u, s, "CAGR", round((1 + r).prod() ** (247 / len(r)) - 1, 6), "published", round(x["oos"]["cagr"], 6),
                  "same picks", [x["grid"][k]["params"] for k in d["picks"]] == [f["params"] for f in x["folds"]])

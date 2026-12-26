"""Works the main numbers of audit/evidence_run.py out again by other means, from the saved daily returns alone. Imports no
statistics from quantx/evidence.py; only the twins' pairing is taken from it, to check the pairing itself.
    python audit/evidence_check.py
"""
import json
import pickle
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import statsmodels.api as sm  # noqa: E402
from statsmodels.stats.multitest import multipletests  # noqa: E402

from quantx import DATA, universe  # noqa: E402
from quantx.data import load  # noqa: E402
from quantx.strategies import SPECS  # noqa: E402

OUT = DATA / "evidence"
RUNS = [(u, s) for u in universe.UNIVERSES for s in SPECS]


def slope(r, m):
    c = np.cov(r, m, ddof=1)
    b = c[0, 1] / c[1, 1]
    return r.mean() - b * m.mean(), b


def blocks(r, m, length, reps, g):
    """Fixed-length circular blocks drawn as plain row numbers: another bootstrap than the one being checked."""
    n, out = len(r), np.empty(reps)
    for k in range(reps):
        at = (g.integers(0, n, n // length + 1)[:, None] + np.arange(length)).ravel()[:n] % n
        out[k] = slope(r[at], m[at])[0]
    return out


def main():
    S = json.loads((OUT / "summary.json").read_text())
    worst = {"alpha": 0.0, "beta": 0.0, "twin p": 0.0, "corrected": 0.0}
    rows, g = [], np.random.default_rng(99)
    for k, x in zip(RUNS, S["strategies"]):
        assert (x["universe"], x["strategy"]) == k
        d = pickle.load(open(OUT / f"run_{k[0]}_{k[1]}.pkl", "rb"))
        r, m = d["realistic"] - d["cash"], d["basket"] - d["cash"]
        a, b = slope(r, m)
        worst["alpha"], worst["beta"] = max(worst["alpha"], abs(a * 247 - x["alpha"])), max(worst["beta"], abs(b - x["beta"]))
        hac = [sm.OLS(r, sm.add_constant(m)).fit(cov_type="HAC", cov_kwds={"maxlags": L}).tvalues[0] for L in (5, 21, 63)]
        se = {L: blocks(r, m, L, 1500, g).std(ddof=1) for L in (5, 21, 63)}
        T = np.vstack([np.load(f) for f in sorted((OUT / "twins").glob(f"{k[0]}_{k[1]}_[0-9][0-9][0-9].npy"))]) - d["cash"]
        def ratio(y):
            i, c = slope(y, m)
            return i / np.sqrt(((y - i - c * m) ** 2).sum() / (len(y) - 2))
        mine = ratio(d["standard"] - d["cash"])
        better = sum(ratio(y) >= mine for y in T)
        worst["twin p"] = max(worst["twin p"], abs((1 + better) / (1 + len(T)) - x["p_twins_alone"]))
        plain = (1 + (T.mean(axis=1) >= (d["standard"] - d["cash"]).mean()).sum()) / (1 + len(T))
        rows.append({"run": " ".join(k), "t here": x["t"], **{f"t HAC {L}": t for L, t in zip((5, 21, 63), hac)}, **{f"t blocks {L}": a / se[L] for L in se},
                     "p twins": x["p_twins_alone"], "p twins, plain return": plain})
    ps = [x["p"] for x in S["strategies"]] + [x["p"] for x in S["setups"]]
    q = multipletests(ps, method="holm")[1]
    worst["corrected"] = float(np.abs(q - [x["p_market"] for x in S["strategies"]] - 0).max()) if len(q) == len(S["strategies"]) else \
        float(np.abs(q - np.r_[[x["p_market"] for x in S["strategies"]], [x["p_corrected"] for x in S["setups"]]]).max())
    print("largest differences:", worst)
    print(pd.DataFrame(rows).set_index("run").round(3).to_string())

    # The pairing on real data, followed one holding at a time
    from quantx.evidence import Twin
    for slug, name in (("nifty200", "momentum"), ("nifty200", "breakout"), ("nifty200", "pairs"), ("nifty50", "pairs")):
        p, spec = load(slug), SPECS[name]
        w = spec.fn(p, **spec.configs(p.breadth)[0])
        t = Twin(p, [0, 7], within_sector=not spec.long_only)
        v = t.apply(w)
        A, B = w.fillna(0).to_numpy(), v.fillna(0).to_numpy()
        M = p.member.to_numpy(bool)
        away = (A != 0) & ~M                         # pairs may keep a share that has left the index
        full = ~away.any(axis=1)
        moved = np.abs(np.diff(A, axis=0)).sum(), np.abs(np.diff(B, axis=0)).sum()
        same = np.mean([(np.flatnonzero(A[i]).tolist() == np.flatnonzero(B[i]).tolist()) for i in range(len(A)) if A[i].any()])
        print(f"{slug} {name}: sizes equal on all {full.sum()} days without departed shares {np.allclose(np.sort(A[full], 1), np.sort(B[full], 1))}; "
              f"twin holds non-members on {int(((B != 0) & ~M)[full].any(axis=1).sum())} of them; changes in target weights {moved[0]:.1f} real, {moved[1]:.1f} twin; same names as the real one on {same:.0%} of days")


if __name__ == "__main__":
    main()

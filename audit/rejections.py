"""Why were the strategies rejected? Separates market exposure, costs, selection noise and lack of power."""
import sys
from pathlib import Path
import numpy as np, pandas as pd, statsmodels.api as sm
F = sys.argv[1]; S = ["momentum", "reversal", "low_volatility", "breakout", "pairs"]; cash = .06 / 252
for u in ("nifty200", "nifty50"):
    print(f"\n{u}: alpha is after removing exposure to the basket; years = data needed to detect the measured edge at t>=2 with 80% power")
    B = pd.read_pickle(f"{F}/{u}_bench.pkl")
    for s in S:
        d = pd.read_pickle(f"{F}/{u}_{s}.pkl"); r = d["oos"][1]; b = B.reindex(r.index); a = r - d["base"].reindex(r.index); f = sm.OLS(r - cash, sm.add_constant((b - cash).rename("b"))).fit(cov_type="HAC", cov_kwds={"maxlags": 21})
        g = d["oos"][0] - d["base"].reindex(r.index); grid = d["A"].reindex(r.index).mean(axis=1); y = a.groupby(a.index.year).sum(); T = len(a) / 247; ir = a.mean() / a.std() * 252 ** .5; tt = lambda x: x.mean() / x.std() * len(x) ** .5
        print(f"  {s:14s} beta {f.params['b']:.2f} alpha {f.params['const']*252:+.1%} (t {f.tvalues['const']:.2f}) | active before costs {g.mean()*252:+.1%} (t {tt(g):.2f}) after {a.mean()*252:+.1%} (t {tt(a):.2f}) | average of all settings {grid.mean()*252:+.1%} (t {tt(grid):.2f}) | years {'-' if ir <= 0 else round((2.84/ir)**2, 1)} of {T:.1f} | halves {tt(a[:len(a)//2]):.2f}/{tt(a[len(a)//2:]):.2f} | " + " ".join(f"{k%100}:{v:+.0%}" for k, v in y.items()) + f" | switches {sum(x != z for x, z in zip(d['picks'], d['picks'][1:]))}/{len(d['picks'])-1}")
print("\nchance of passing t>=2 with the present sample if the true information ratio were: ", {k: f"{1 - __import__('scipy.stats', fromlist=['norm']).norm.cdf(2 - k * 5.9 ** .5):.0%}" for k in (.3, .5, .8, 1, 1.5)})

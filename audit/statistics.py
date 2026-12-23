"""Independent statistics on the rebuilt daily series. Argument: folder written by rebuild.py."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd, statsmodels.api as sm
from scipy import stats as ss
from statsmodels.stats.diagnostic import acorr_ljungbox, het_arch
ROOT = Path(__file__).resolve().parents[1]; F = sys.argv[1]
S = ["momentum", "reversal", "low_volatility", "breakout", "pairs"]; U = ["nifty200", "nifty50"]
hac = lambda x, L: sm.OLS(np.asarray(x), np.ones(len(x))).fit(cov_type="HAC", cov_kwds={"maxlags": L}).tvalues[0]
D = {(u, s): pd.read_pickle(f"{F}/{u}_{s}.pkl") for u in U for s in S}
act = {k: (d["oos"][1] - d["base"].reindex(d["oos"][1].index)) for k, d in D.items()}
pub = {(u, s["name"]): s for u in U for s in json.loads((ROOT / f"data/research_{u}.json").read_text())["strategies"]}
trials = np.concatenate([(d["A"].mean() / d["A"].std()).to_numpy() for d in D.values()])
def dsr(x, N, sd):
    x = np.asarray(x); sr = x.mean() / x.std(ddof=1); z = ss.norm.ppf; g = np.euler_gamma
    s0 = sd * ((1 - g) * z(1 - 1 / N) + g * z(1 - 1 / N / np.e)) if N > 1 else 0
    return ss.norm.cdf((sr - s0) * np.sqrt(len(x) - 1) / np.sqrt(1 - ss.skew(x) * sr + (ss.kurtosis(x, fisher=False) - 1) / 4 * sr * sr))
print("trials", len(trials), "sd of daily trial Sharpe", trials.std(ddof=1).round(4))
print("\nseries               acf1  LB10p  ARCHp |  iid   HC0  NW(auto) pub   NW21  NW63 monthly-t | DSR66 pub  DSR10  DSR1")
for k, x in act.items():
    n = len(x); L = int(4 * (n / 100) ** (2 / 9)); v = x.to_numpy(); e = v - v.mean(); m = x.groupby(x.index.to_period("M")).sum()
    hc = v.mean() / np.sqrt((e ** 2).sum()) * n; p = pub[k]["validation"]
    fam = np.std([a.mean() / a.std() for a in act.values()], ddof=1)
    print(f"{k[0]:8s} {k[1]:14s} {x.autocorr(1):5.2f}  {acorr_ljungbox(v, [10]).lb_pvalue.iloc[0]:.3f}  {het_arch(v, 5)[1]:.3f} | {v.mean()/v.std(ddof=1)*np.sqrt(n):5.2f} {hc:5.2f} {hac(v, L):6.2f} {p['t_stat']:6.2f} {hac(v, 21):6.2f} {hac(v, 63):5.2f} {m.mean()/m.std()*np.sqrt(len(m)):6.2f}     | {dsr(v, len(trials), trials.std(ddof=1)):.2f} {p['dsr']:.2f}  {dsr(v, 10, fam):.2f}  {dsr(v, 1, 0):.3f}")
print("\nannual active return, 95% HAC(21) interval, smallest true edge found 80% of the time at t>=2, verdict")
for k, x in act.items():
    se = x.mean() / hac(x, 21) * 252; a = x.mean() * 252; lo, hi = a - 1.96 * se, a + 1.96 * se
    print(f"{k[0]:8s} {k[1]:14s} {a:+.1%} [{lo:+.1%}, {hi:+.1%}]  {2.84*se:.1%}  tracking {x.std()*252**.5:.1%}", "NEGATIVE" if hi < 0 else "POSITIVE" if lo > 0 else "INCONCLUSIVE")
# Reality check by joint stationary bootstrap: do the best results beat zero, allowing for the search?
def boot(M, reps, seed=1, block=21):
    g = np.random.default_rng(seed); n = len(M); C = M - M.mean(0); sd = M.std(0); out = np.empty((reps, M.shape[1]))
    for r in range(reps):
        new = g.random(n) < 1 / block; new[0] = True; st = g.integers(0, n, n); at = np.maximum.accumulate(np.where(new, np.arange(n), 0))
        out[r] = C[(st[at] + np.arange(n) - at) % n].mean(0) / sd * np.sqrt(n)
    return M.mean(0) / sd * np.sqrt(n), out
M = pd.DataFrame(act).dropna().to_numpy(); t, b = boot(M, 3000)
print("\n10 walk-forward series: best t %.2f, search-adjusted p %.3f; momentum N200 alone p %.3f" % (t.max(), (b.max(1) >= t.max()).mean(), (b[:, 0] >= t[0]).mean()))
A = pd.concat({k: d["A"] for k, d in D.items()}, axis=1).dropna(); t, b = boot(A.to_numpy(), 1500)
print("66 configs, full sample: best t %.2f (%s), search-adjusted p %.3f" % (t.max(), A.columns[t.argmax()], (b.max(1) >= t.max()).mean()))
ev = np.linalg.eigvalsh(np.corrcoef(A.to_numpy().T)); print("effective independent trials (participation ratio) %.1f" % (ev.sum() ** 2 / (ev ** 2).sum()))
# size of the scanner's t-test: 20-session overlapping outcomes with Bartlett lag 20
g = np.random.default_rng(2); H = 20
for n in (500, 2000):
    z = g.normal(size=(1500, n + H)); c = np.cumsum(z, 1); y = (c[:, H:] - c[:, :-H]) / H; e = y - y.mean(1, keepdims=True); r = {}
    for L in (20, 40, 60):
        s = (e ** 2).mean(1) + 2 * sum((1 - k / (L + 1)) * (e[:, k:] * e[:, :-k]).sum(1) / n for k in range(1, L + 1)); r[L] = ((y.mean(1) / np.sqrt(s / n)) >= 2).mean()
    print(f"null overlapping outcomes n={n}: chance t>=2 (nominal 2.3%)", {k: f"{v:.1%}" for k, v in r.items()})

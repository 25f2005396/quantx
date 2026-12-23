"""Chooses the paper desk's significance threshold by simulation, from noise only. No market data is used.

A worthless setup has overlapping outcomes and is re-tested for years. The threshold is set so that the chance of
ANY of four setups EVER passing in 20 years of re-testing is 5%: each setup may pass 1.25% of the time.
Argument: 'normal' or 'heavy' (Student-t shocks with 4 degrees of freedom and volatility that clusters)."""
import sys
from pathlib import Path
import numpy as np
from scipy.stats import norm, t as student
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
H, B, T, reps = 21, 63, 5000, 8000
g = np.random.default_rng(5); heavy = sys.argv[1] == "heavy"
def path(k):
    z = g.normal(size=(k, T + H))
    if heavy:
        z = g.standard_t(4, size=(k, T + H)); v = np.zeros((k, T + H))
        e = g.normal(size=(k, T + H)) * .1
        for i in range(1, T + H): v[:, i] = .97 * v[:, i - 1] + e[:, i]
        z *= np.exp(v)
    c = np.cumsum(z, 1, dtype=float); return (c[:, H:] - c[:, :-H])[:, :T]
top, single = [], []
for _ in range(reps // 1000):
    y = path(1000); b = y[:, :T // B * B].reshape(1000, -1, B).mean(2); n = np.arange(1, b.shape[1] + 1)
    m = np.cumsum(b, 1) / n; s2 = (np.cumsum(b ** 2, 1) - n * m ** 2) / np.maximum(n - 1, 1)
    k = slice(11, None); tt = m[:, k] / np.sqrt(s2[:, k] / n[k]); z = norm.ppf(np.clip(student.cdf(tt, n[k] - 1), 1e-12, 1 - 1e-12))
    top.append(z.max(1)); single.append(z[:, 27])   # 39 blocks, about the present history
top, single = np.concatenate(top), np.concatenate(single)
print(sys.argv[1], f"one look at present length: passes 2.0 {np.mean(single >= 2):.1%} (nominal 2.3%) | ever passes 2.0: {np.mean(top >= 2):.1%} | threshold for 1.25% ever:", np.quantile(top, 1 - .0125).round(2), "| ever passes 3.0:", f"{np.mean(top >= 3):.2%}, 3.25: {np.mean(top >= 3.25):.2%}")

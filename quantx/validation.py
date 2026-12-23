"""Guards against fooling ourselves: walk-forward, deflated Sharpe, PBO, HAC tests, bootstrap."""
from __future__ import annotations

from itertools import combinations

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy.stats import kurtosis, norm, skew
from scipy.stats import t as student

from .risk import ANN


def nw_tstat(x, lags: int | None = None) -> float:
    """t-statistic of the mean with Newey-West (Bartlett) standard errors."""
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    n = len(x)
    if n < 10:
        return float("nan")
    L = min(int(4 * (n / 100) ** (2 / 9)) if lags is None else lags, n - 1)
    e = x - x.mean()
    s = e @ e / n + 2 * sum((1 - k / (L + 1)) * (e[k:] @ e[:-k]) / n for k in range(1, L + 1))
    return float(x.mean() / np.sqrt(s / n)) if s > 0 else 0.0


def block_score(x, block: int, fewest: int = 12) -> float:
    """Evidence that the mean of x is above zero, on the scale of a normal z-score.
    x has one value per session (NaN where nothing happened) and neighbouring values may overlap, so it is
    averaged over fixed blocks three outcomes long, which are close to independent. Newey-West with as many
    lags as the overlap passes noise about three times too often; tests check that this does not."""
    x = np.asarray(x, dtype=float)
    b = x[:len(x) // block * block].reshape(-1, block)
    seen = np.isfinite(b)
    k = seen.sum(1)
    m = np.where(seen, b, 0.0).sum(1)[k > 0] / k[k > 0]
    if len(m) < fewest or m.std() < 1e-15:
        return float("nan")
    t = m.mean() / m.std(ddof=1) * np.sqrt(len(m))
    # Work in the lower tail so a large score keeps its precision.
    return float(-np.sign(t) * norm.ppf(student.cdf(-abs(t), len(m) - 1)))


def market_adjusted(over_cash, basket_over_cash, lags=21) -> dict:
    """Exposure to the basket and the annual return left after removing it, with HAC errors."""
    f = sm.OLS(np.asarray(over_cash), sm.add_constant(np.asarray(basket_over_cash))).fit(cov_type="HAC", cov_kwds={"maxlags": lags})
    return {"beta": float(f.params[1]), "alpha": float(f.params[0] * ANN), "alpha_t": float(f.tvalues[0])}


def mean_interval(x) -> tuple[float, float]:
    """95% interval for an annual mean return, with Newey-West errors."""
    m, t = float(np.mean(x)), nw_tstat(x)
    half = 1.96 * abs(m / t) if t else float("inf")
    return (m - half) * ANN, (m + half) * ANN


def deflated_sharpe(r, trial_sharpes) -> dict:
    """Bailey & Lopez de Prado (2014): probability that the true Sharpe exceeds what the best of
    N skill-less trials would show by luck, adjusted for skew, kurtosis and sample length.
    Sharpes are per period and r is an excess-return series."""
    r = np.asarray(r, dtype=float)
    sr, n = r.mean() / r.std(ddof=1), len(r)
    N, sd = len(trial_sharpes), np.std(trial_sharpes, ddof=1)
    g = 0.5772156649
    sr0 = sd * ((1 - g) * norm.ppf(1 - 1 / N) + g * norm.ppf(1 - 1 / (N * np.e)))
    den = np.sqrt(1 - skew(r) * sr + (kurtosis(r, fisher=False) - 1) / 4 * sr ** 2)
    return {"dsr": float(norm.cdf((sr - sr0) * np.sqrt(n - 1) / den)), "trials": N,
            "luck_threshold_annual": float(sr0 * np.sqrt(ANN))}


def pbo(R: np.ndarray, blocks=12) -> float:
    """Probability of backtest overfitting by combinatorially symmetric cross-validation:
    how often the in-sample winner lands in the bottom half out of sample. R: time x config."""
    parts = np.array_split(R, blocks)
    n = np.array([len(b) for b in parts], float)
    s1 = np.array([b.sum(0) for b in parts])
    s2 = np.array([(b ** 2).sum(0) for b in parts])

    def sr(ix):
        m = s1[ix].sum(0) / n[ix].sum()
        return m / np.sqrt(np.maximum(s2[ix].sum(0) / n[ix].sum() - m ** 2, 1e-18))

    bad = []
    for c in combinations(range(blocks), blocks // 2):
        ins = list(c)
        oos = sr([k for k in range(blocks) if k not in c])
        best = int(np.argmax(sr(ins)))
        below = (oos < oos[best]).sum() + 0.5 * ((oos == oos[best]).sum() - 1)
        bad.append((below + 1) / (R.shape[1] + 1) <= 0.5)
    return float(np.mean(bad))


def bootstrap_sharpe(r, reps=2000, block=21, seed=0) -> tuple[float, float]:
    """95% interval for the annual Sharpe by stationary bootstrap (Politis & Romano 1994)."""
    r = np.asarray(r, dtype=float)
    n, g = len(r), np.random.default_rng(seed)
    out = np.empty(reps)
    for k in range(reps):
        new = g.random(n) < 1 / block
        new[0] = True
        starts = g.integers(0, n, n)
        at = np.maximum.accumulate(np.where(new, np.arange(n), 0))
        x = r[(starts[at] + np.arange(n) - at) % n]
        out[k] = x.mean() / x.std()
    lo, hi = np.quantile(out, [0.025, 0.975]) * np.sqrt(ANN)
    return float(lo), float(hi)


def walk_forward(active: pd.DataFrame, first: int, train=756, test=126) -> list[tuple[int, int, int]]:
    """Choose the best config on the trailing window, use it on the next block, roll on.
    active: date x config returns over benchmark. Returns (from_row, to_row, config)."""
    folds = []
    for s in range(first + train, len(active), test):
        w = active.iloc[s - train:s]
        sr = (w.mean() / w.std().replace(0, np.nan)).fillna(-np.inf)
        folds.append((s, min(s + test, len(active)), int(np.argmax(sr.to_numpy()))))
    return folds

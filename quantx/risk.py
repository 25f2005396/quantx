"""Performance statistics, tail risk, covariance shrinkage and long-only allocation."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import chi2, kurtosis, norm, skew

ANN = 247     # NSE sessions a year: 246.9 on average since 2016
CASH = 0.06   # annual rate used only where no dated one is given; real panels carry Treasury-bill yields

STRESS = {"Covid crash": ("2020-02-19", "2020-03-23"), "2022 rate shock": ("2022-04-04", "2022-06-17"),
          "Adani short report": ("2023-01-24", "2023-02-03"), "2024 election result": ("2024-06-03", "2024-06-04")}


def drawdown(equity: pd.Series) -> pd.Series:
    return equity / equity.cummax() - 1


def excess(r, rf=CASH):
    """Return over cash. rf is an annual rate, or a series of what cash earned in each session."""
    return r - rf.reindex(r.index) if isinstance(rf, pd.Series) else np.asarray(r, dtype=float) - rf / ANN


def sharpe(r, rf=CASH) -> float:
    x = np.asarray(excess(r, rf), dtype=float)
    s = x.std(ddof=1)
    return float(x.mean() / s * np.sqrt(ANN)) if s > 1e-12 else 0.0


def stats(r: pd.Series, rf=CASH) -> dict:
    r = r.dropna()
    x = np.asarray(excess(r, rf), dtype=float)
    eq = (1 + r).cumprod()
    dd = pd.concat([pd.Series([1.0]), eq], ignore_index=True)
    mdd = float(drawdown(dd).min())
    cagr = float(eq.iloc[-1] ** (ANN / len(r)) - 1)
    down = np.sqrt((np.minimum(x, 0) ** 2).mean())
    return {"cagr": cagr, "vol": float(r.std() * np.sqrt(ANN)), "sharpe": sharpe(r, rf),
            "sortino": float(x.mean() / down * np.sqrt(ANN)) if down > 0 else 0.0,
            "max_drawdown": mdd, "calmar": cagr / -mdd if mdd < 0 else 0.0,
            "var95": var_es(r)["hist_var"], "es95": var_es(r)["hist_es"],
            "skew": float(skew(r)), "kurtosis": float(kurtosis(r, fisher=False)), "days": len(r)}


def var_es(r, alpha=0.95) -> dict:
    """One-day losses as positive fractions: historical, normal and Cornish-Fisher."""
    r = np.asarray(r, dtype=float)
    q = np.quantile(r, 1 - alpha)
    m, s, z = r.mean(), r.std(ddof=1), norm.ppf(1 - alpha)
    S, K = skew(r), kurtosis(r)
    zcf = z + (z ** 2 - 1) * S / 6 + (z ** 3 - 3 * z) * K / 24 - (2 * z ** 3 - 5 * z) * S ** 2 / 36
    return {"hist_var": float(-q), "hist_es": float(-r[r <= q].mean()),
            "normal_var": float(-(m + z * s)), "normal_es": float(-(m - s * norm.pdf(z) / (1 - alpha))),
            "cornish_fisher_var": float(-(m + zcf * s))}


def kupiec(r: pd.Series, window=250, alpha=0.95) -> dict:
    """Backtest rolling historical VaR: does the breach rate match 1 - alpha?"""
    var = r.rolling(window).quantile(1 - alpha).shift(1)
    ok = var.notna()
    n, x, p = int(ok.sum()), int((r[ok] < var[ok]).sum()), 1 - alpha
    ll = lambda a: (n - x) * np.log(max(1 - a, 1e-300)) + (x * np.log(a) if x else 0)
    lr = -2 * (ll(p) - ll(x / n))
    return {"observations": n, "breaches": x, "expected": n * p, "p_value": float(chi2.sf(lr, 1))}


def shrunk_cov(r: pd.DataFrame) -> np.ndarray:
    """Ledoit-Wolf (2004) shrinkage of the daily covariance towards a scaled identity."""
    X = (r - r.mean()).to_numpy()
    n, p = X.shape
    S = X.T @ X / n
    mu = np.trace(S) / p
    d2 = ((S - mu * np.eye(p)) ** 2).sum()
    b2 = min((((X ** 2).T @ (X ** 2)) / n - S ** 2).sum() / n, d2)
    k = b2 / d2 if d2 > 0 else 0.0
    return k * mu * np.eye(p) + (1 - k) * S


def allocate(cov: np.ndarray, method="erc", cap=0.10) -> np.ndarray:
    """Fully invested, long-only weights: equal, minvar, or erc (equal risk contribution)."""
    n = len(cov)
    cap = max(cap, 1 / n)
    w0 = np.full(n, 1 / n)
    if method == "equal":
        return w0
    C = cov / np.trace(cov) * n
    if method == "minvar":
        f, g = (lambda w: w @ C @ w), (lambda w: 2 * C @ w)
    elif method == "erc":
        def f(w):
            rc = w * (C @ w)
            return ((rc - rc.mean()) ** 2).sum() * 1e4

        def g(w):
            Cw = C @ w
            e = w * Cw - (w * Cw).mean()
            return 2e4 * (e * Cw + C @ (e * w))
    else:
        raise ValueError(f"unknown method {method}")
    res = minimize(f, w0, jac=g, bounds=[(0, cap)] * n, method="SLSQP",
                   constraints={"type": "eq", "fun": lambda w: w.sum() - 1, "jac": lambda w: np.ones(n)},
                   options={"maxiter": 500, "ftol": 1e-12})
    if not res.success:
        raise RuntimeError(f"allocation failed: {res.message}")
    return res.x


def risk_contributions(w: np.ndarray, cov: np.ndarray) -> np.ndarray:
    v = w @ cov @ w
    return w * (cov @ w) / v if v > 0 else np.zeros_like(w)


def stress(weights: pd.Series, close: pd.DataFrame) -> list[dict]:
    """Replay named episodes on today's weights (buy and hold over the window).
    Names not listed then are left out and `coverage` says how much weight was replayed."""
    out = []
    for name, (a, b) in STRESS.items():
        px = close.loc[a:b, weights.index]
        if len(px) < 2:
            continue
        move = px.iloc[-1] / px.iloc[0] - 1
        gross = weights.abs().sum()
        out.append({"episode": name, "from": a, "to": b, "return": float((weights * move.fillna(0)).sum()),
                    "coverage": float(weights.abs()[move.notna()].sum() / gross) if gross else 0.0})
    return out


def max_correlation(X: np.ndarray, y: np.ndarray) -> float:
    """Highest pairwise correlation of y with the columns of X, ignoring days either is missing."""
    ok = np.isfinite(X) & np.isfinite(y)[:, None]
    n = ok.sum(axis=0)
    X, Y = np.where(ok, X, 0.0), np.where(ok, y[:, None], 0.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        mx, my = X.sum(axis=0) / n, Y.sum(axis=0) / n
        c = ((X * Y).sum(axis=0) / n - mx * my) / np.sqrt(((X ** 2).sum(axis=0) / n - mx ** 2) * ((Y ** 2).sum(axis=0) / n - my ** 2))
    c = c[np.isfinite(c)]
    return float(c.max()) if len(c) else float("nan")

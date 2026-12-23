"""European and American option pricing with independent methods that cross-check each other."""
from __future__ import annotations

import numpy as np
from scipy.integrate import quad_vec
from scipy.optimize import brentq
from scipy.stats import norm


def _d(S, K, T, r, sigma, q):
    v = sigma * np.sqrt(T)
    d1 = (np.log(S / K) + (r - q + sigma ** 2 / 2) * T) / v
    return d1, d1 - v


def black_scholes(S, K, T, r, sigma, q=0.0, call=True):
    d1, d2 = _d(S, K, T, r, sigma, q)
    w = np.where(call, 1.0, -1.0)
    return w * (S * np.exp(-q * T) * norm.cdf(w * d1) - K * np.exp(-r * T) * norm.cdf(w * d2))


def greeks(S, K, T, r, sigma, q=0.0, call=True) -> dict:
    """Theta is per calendar day; vega and rho are per one percentage point."""
    d1, d2 = _d(S, K, T, r, sigma, q)
    w = np.where(call, 1.0, -1.0)
    dq, dr, pdf = np.exp(-q * T), np.exp(-r * T), norm.pdf(d1)
    theta = (-S * dq * pdf * sigma / (2 * np.sqrt(T))
             - w * r * K * dr * norm.cdf(w * d2) + w * q * S * dq * norm.cdf(w * d1))
    return {"delta": w * dq * norm.cdf(w * d1), "gamma": dq * pdf / (S * sigma * np.sqrt(T)),
            "theta": theta / 365, "vega": S * dq * pdf * np.sqrt(T) / 100,
            "rho": w * K * T * dr * norm.cdf(w * d2) / 100}


def implied_vol(price, S, K, T, r, q=0.0, call=True) -> float:
    """NaN when the price violates no-arbitrage bounds or carries no volatility information."""
    f = lambda s: float(black_scholes(S, K, T, r, s, q, call)) - price
    lo, hi = 1e-4, 5.0
    if not f(lo) < 0 < f(hi):
        return float("nan")
    return brentq(f, lo, hi, xtol=1e-10)


def binomial(S, K, T, r, sigma, q=0.0, call=True, american=False, steps=500) -> float:
    """Cox-Ross-Rubinstein tree."""
    dt = T / steps
    u = np.exp(sigma * np.sqrt(dt))
    p = (np.exp((r - q) * dt) - 1 / u) / (u - 1 / u)
    if not 0 < p < 1:
        raise ValueError("tree is not arbitrage-free at this step size; increase steps")
    disc, w = np.exp(-r * dt), 1 if call else -1
    ST = S * u ** (2.0 * np.arange(steps + 1) - steps)
    V = np.maximum(w * (ST - K), 0)
    for n in range(steps - 1, -1, -1):
        V = disc * (p * V[1:] + (1 - p) * V[:-1])
        if american:
            V = np.maximum(V, w * (S * u ** (2.0 * np.arange(n + 1) - n) - K))
    return float(V[0])


def monte_carlo(S, K, T, r, sigma, q=0.0, call=True, paths=100_000, seed=0) -> tuple[float, float]:
    """Antithetic pairs with the terminal price as control variate. Returns (price, std error)."""
    z = np.random.default_rng(seed).standard_normal(paths // 2)
    ST = S * np.exp((r - q - sigma ** 2 / 2) * T + sigma * np.sqrt(T) * np.stack([z, -z]))
    w = 1 if call else -1
    pay = (np.exp(-r * T) * np.maximum(w * (ST - K), 0)).mean(0)
    ctl = np.exp(-r * T) * ST.mean(0)
    beta = np.cov(pay, ctl)[0, 1] / ctl.var(ddof=1)
    x = pay - beta * (ctl - S * np.exp(-q * T))
    return float(x.mean()), float(x.std(ddof=1) / np.sqrt(len(x)))


# --- Heston: dv = kappa (theta - v) dt + xi sqrt(v) dW2, corr(dW1, dW2) = rho -----------------
def heston(S, K, T, r, v0, kappa, theta, xi, rho, q=0.0, call=True):
    """Semi-analytic price via Lewis (2001), with the branch-stable characteristic function of
    Albrecher et al. (2007). K may be an array."""
    K = np.atleast_1d(np.asarray(K, dtype=float))
    F = S * np.exp((r - q) * T)
    k = np.log(F / K)

    def cf(u):
        b = kappa - 1j * rho * xi * u
        d = np.sqrt(b * b + xi ** 2 * (u * u + 1j * u))
        g = (b - d) / (b + d)
        e = np.exp(-d * T)
        C = kappa * theta / xi ** 2 * ((b - d) * T - 2 * np.log((1 - g * e) / (1 - g)))
        D = (b - d) / xi ** 2 * (1 - e) / (1 - g * e)
        return np.exp(C + D * v0)

    f = lambda u: (np.exp(1j * u * k) * cf(u - 0.5j)).real / (u * u + 0.25)
    integral, _ = quad_vec(f, 0, np.inf, epsabs=1e-9, epsrel=1e-9)
    c = np.exp(-r * T) * (F - np.sqrt(F * K) / np.pi * integral)
    return c if call else c - np.exp(-r * T) * (F - K)


def heston_mc(S, K, T, r, v0, kappa, theta, xi, rho, q=0.0, call=True, paths=40_000, steps=200, seed=0):
    """Full-truncation Euler. Returns (price, std error); exists to check `heston`."""
    g = np.random.default_rng(seed)
    dt = T / steps
    x, v = np.zeros(paths), np.full(paths, float(v0))
    for _ in range(steps):
        z1 = g.standard_normal(paths)
        z2 = rho * z1 + np.sqrt(1 - rho ** 2) * g.standard_normal(paths)
        vp = np.maximum(v, 0)
        x += (r - q - vp / 2) * dt + np.sqrt(vp * dt) * z1
        v += kappa * (theta - vp) * dt + xi * np.sqrt(vp * dt) * z2
    pay = np.exp(-r * T) * np.maximum((1 if call else -1) * (S * np.exp(x) - K), 0)
    return float(pay.mean()), float(pay.std(ddof=1) / np.sqrt(paths))


def strategy(legs: list[dict], S, T, r, sigma, q=0.0, points=161) -> dict:
    """Value a multi-leg position. Leg: {kind: call|put, strike, qty}; qty < 0 is short."""
    grid = np.linspace(S * 0.8, S * 1.2, points)
    premium, payoff, now = 0.0, np.zeros(points), np.zeros(points)
    total = dict.fromkeys(("delta", "gamma", "theta", "vega", "rho"), 0.0)
    slope_up = 0.0
    for leg in legs:
        c, K, n = leg["kind"] == "call", float(leg["strike"]), float(leg["qty"])
        premium += n * float(black_scholes(S, K, T, r, sigma, q, c))
        payoff += n * np.maximum((grid - K) if c else (K - grid), 0)
        now += n * black_scholes(grid, K, T, r, sigma, q, c)
        slope_up += n if c else 0
        for g, x in greeks(S, K, T, r, sigma, q, c).items():
            total[g] += n * float(x)
    pnl = payoff - premium
    # Terminal P&L is piecewise linear, so its extremes sit at strikes, at zero, or at infinity.
    knots = np.array([0.0] + [float(l["strike"]) for l in legs])
    at = sum(float(l["qty"]) * np.maximum((knots - l["strike"]) if l["kind"] == "call" else (l["strike"] - knots), 0)
             for l in legs) - premium
    z = (np.arange(20_000) + 0.5) / 20_000
    ST = S * np.exp((r - q - sigma ** 2 / 2) * T + sigma * np.sqrt(T) * norm.ppf(z))
    end = sum(float(l["qty"]) * np.maximum((ST - l["strike"]) if l["kind"] == "call" else (l["strike"] - ST), 0) for l in legs)
    cross = np.where(np.diff(np.sign(pnl)) != 0)[0]
    be = [float(grid[i] - pnl[i] * (grid[i + 1] - grid[i]) / (pnl[i + 1] - pnl[i])) for i in cross]
    return {"premium": premium, "greeks": total, "grid": grid.tolist(), "expiry_pnl": pnl.tolist(),
            "today_pnl": (now - premium).tolist(), "breakevens": be,
            "max_profit": None if slope_up > 0 else float(at.max()),
            "max_loss": None if slope_up < 0 else float(at.min()),
            "risk_neutral_prob_profit": float((end > premium).mean())}

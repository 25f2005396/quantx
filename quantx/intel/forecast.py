"""Probability forecasts, each judged against simply quoting the historical rate.

Two questions: will the NIFTY 50 rise from the next open to the close 1, 5 or 20 sessions later; and will a NIFTY 200
share beat the middle share over the next 20 sessions. Two models answer: a regularised logistic regression, and
"similar days", which looks up the past days most like today. The combined forecast listens to a model only once its
score on days it had not seen has reached the evidence bar (MIN_T). Until then it equals the historical rate. A lower
score earns nothing: luck alone gives models without skill a score above zero much of the time (docs/FORECASTS.md).

Everything is walk-forward: a model used on day t was fitted only on forecasts whose outcomes were known before t.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd

from ..costs import DELIVERY, FUTURES
from ..scanner import MIN_T, TICKET
from ..validation import block_score
from .ledger import calibration

HORIZONS = (1, 5, 20)
START = 756          # sessions before the first forecast
REFIT = 21
NEIGHBOURS = 100
VERSION = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:10]     # any change to this file is a new model
MODELS = ("Logistic", "Similar days")


# --- models

def logistic(X: np.ndarray, y: np.ndarray, ridge: float) -> np.ndarray:
    """Newton steps on the penalised likelihood; the intercept is not penalised. ridge is in observations."""
    A = np.column_stack([np.ones(len(X)), X])
    P = np.diag([0.0] + [ridge] * X.shape[1])
    w = np.zeros(A.shape[1])
    for _ in range(25):
        p = 1 / (1 + np.exp(-A @ w))
        step = np.linalg.solve((A * (p * (1 - p))[:, None]).T @ A + P + 1e-9 * np.eye(len(w)), A.T @ (y - p) - P @ w)
        w += step
        if np.abs(step).max() < 1e-8:
            break
    return w


def similar(train: np.ndarray, y: np.ndarray, now: np.ndarray, k: int = NEIGHBOURS) -> tuple[np.ndarray, np.ndarray]:
    """Share of the k most similar past days on which it happened, pulled halfway to the overall rate, and which days."""
    d = ((now[:, None, :] - train[None]) ** 2).sum(axis=2)
    k = min(k, len(train))
    near = np.argpartition(d, k - 1, axis=1)[:, :k]
    return (y[near].mean(axis=1) + y.mean()) / 2, near


def weight(gain: np.ndarray, block: int) -> float:
    """Influence earned from past unseen days: none below the evidence bar, full from there."""
    s = block_score(gain, block) if len(gain) >= 12 * block else float("nan")
    return float(s >= MIN_T)                    # a score that cannot be worked out is NaN and earns nothing


# --- the index

def index_features(nifty: pd.Series, vix: pd.Series, us: pd.Series) -> pd.DataFrame:
    """What is known before the open that follows day t. The US session of day t closes about seven hours before it."""
    r = np.log(nifty).diff()
    v = np.log(vix)
    sp = np.log(us).reindex(nifty.index.union(us.index)).ffill().reindex(nifty.index)
    return pd.DataFrame({
        "1-day return": r, "5-day return": r.rolling(5).sum(), "20-day return": r.rolling(20).sum(), "60-day return": r.rolling(60).sum(),
        "against 200-day average": nifty / nifty.rolling(200).mean() - 1, "20-day volatility": r.rolling(20).std(),
        "volatility change": np.log(r.rolling(5).std() / r.rolling(60).std()), "below 60-day high": nifty / nifty.rolling(60).max() - 1,
        "India VIX": v, "VIX 5-day change": v.diff(5), "US return since last session": sp.diff(), "US 20-day return": sp.diff(20)})


def index_target(open_: pd.Series, close: pd.Series, h: int) -> pd.Series:
    """Return from the next open to the close h sessions after t: the first price anyone could act on."""
    return close.shift(-h) / open_.shift(-1) - 1


def walk(F: pd.DataFrame, ret: pd.Series, h: int) -> pd.DataFrame:
    """One row per day from START on, with each model's forecast. Includes the latest day, whose outcome is unknown."""
    X, y = F.to_numpy(float), (ret > 0).to_numpy(float)
    known, full = ret.notna().to_numpy(), np.isfinite(X).all(axis=1)
    n, block = len(X), max(5, 3 * h)
    out = np.full((n, 4), np.nan)                    # base, logistic, similar, combined
    W = np.full((n, 2), np.nan)
    first = int(np.argmax(full)) + START
    for s in range(first, n, REFIT):
        e = min(s + REFIT, n)
        tr = np.flatnonzero(full[:s] & known[:s] & (np.arange(s) + h < s))       # outcome known at the close of day s - 1
        te = np.arange(s, e)[full[s:e]]
        if len(te) == 0:
            continue
        m, sd = X[tr].mean(0), X[tr].std(0) + 1e-12
        Z, Q = np.clip((X[tr] - m) / sd, -4, 4), np.clip((X[te] - m) / sd, -4, 4)
        w = logistic(Z, y[tr], ridge=len(tr) / 10)
        base = y[tr].mean()
        P = np.column_stack([np.full(len(te), base), 1 / (1 + np.exp(-(w[0] + Q @ w[1:]))), similar(Z, y[tr], Q)[0]])
        past = np.flatnonzero(np.isfinite(out[:s, 0]) & known[:s] & (np.arange(s) + h < s))
        gains = [(out[past, 0] - y[past]) ** 2 - (out[past, j] - y[past]) ** 2 for j in (1, 2)]
        a = np.array([weight(g, block) for g in gains])
        if a.sum() > 1:
            a /= a.sum()
        out[te, :3], out[te, 3], W[te] = P, base * (1 - a.sum()) + P[:, 1:] @ a, a
    d = pd.DataFrame(out, F.index, ["Historical rate", *MODELS, "Combined"])
    d[["w1", "w2"]] = W
    return d.assign(ret=ret, y=np.where(known, y, np.nan))


def grade(d: pd.DataFrame, h: int, regime: pd.Series | None = None) -> list[dict]:
    """How each model did on days it had not seen."""
    x = d.dropna(subset=["Combined", "y"])
    block, out = max(5, 3 * h), []
    cost = float(FUTURES.fees(1e6, True) + FUTURES.fees(1e6, False)) / 1e6 + 2 * FUTURES.half_spread
    for name in (*MODELS, "Combined"):
        gain = (x["Historical rate"] - x["y"]) ** 2 - (x[name] - x["y"]) ** 2
        score = block_score(gain, block)
        active = x[(x[name] - x["Historical rate"]).abs() > 1e-9]
        by = {} if regime is None else {k: float(g.mean()) for k, g in gain.groupby(regime.reindex(x.index)) if len(g) >= 50}
        side = np.sign(x[name] - x["Historical rate"]).where((x[name] - x["Historical rate"]).abs() > 0.03, 0)       # act only on a clear difference
        acted = (side * x["ret"] - cost)[side != 0]
        out.append({"model": name, "days": len(x), "hit_rate": float(((x[name] > 0.5) == (x["y"] == 1)).mean()), "base_hit_rate": float(((x["Historical rate"] > 0.5) == (x["y"] == 1)).mean()),
                    "brier": float(((x[name] - x["y"]) ** 2).mean()), "base_brier": float(((x["Historical rate"] - x["y"]) ** 2).mean()), "score": score,
                    "trusted": bool(np.isfinite(score) and score >= MIN_T and gain.mean() > 0), "differs_on": len(active), "calibration": calibration(x[name], x["y"]),
                    "by_regime": by, "acted": len(acted), "acted_net": float(acted.mean()) if len(acted) else None})
    return out


def index_study(nifty_open: pd.Series, nifty: pd.Series, vix: pd.Series, us: pd.Series, regime: pd.Series | None = None) -> list[dict]:
    F = index_features(nifty, vix, us)
    out = []
    for h in HORIZONS:
        d = walk(F, index_target(nifty_open, nifty, h), h)
        now, x = d.iloc[-1], F.to_numpy(float)
        ok = np.isfinite(x).all(axis=1) & d["ret"].notna().to_numpy() & (np.arange(len(x)) + h < len(x))
        Z = np.clip((x - x[ok].mean(0)) / x[ok].std(0), -4, 4)
        near = np.flatnonzero(ok)[similar(Z[ok], (d["ret"][ok] > 0).to_numpy(float), Z[-1:])[1][0]]
        past = d["ret"].iloc[near]
        dist = ((Z[near] - Z[-1]) ** 2).sum(1)
        out.append({"horizon": h, "origin": str(F.index[-1].date()), "probability": float(now["Combined"]), "base_rate": float(now["Historical rate"]),
                    "models": {m: float(now[m]) for m in MODELS}, "weights": {m: float(now[w]) for m, w in zip(MODELS, ("w1", "w2"))}, "grades": grade(d, h, regime),
                    "similar": {"n": len(past), "rose": float((past > 0).mean()), "median": float(past.median()), "worst_tenth": float(past.quantile(0.1)), "best_tenth": float(past.quantile(0.9)),
                                "closest": [{"date": str(F.index[i].date()), "after": float(d["ret"].iloc[i])} for i in near[np.argsort(dist)][:5]]},
                    "inputs": {k: float(v) for k, v in F.iloc[-1].items()}})
    return out


# --- shares

def share_features(p) -> dict[str, pd.DataFrame]:
    """Ranks from -0.5 to 0.5 among that day's members, so a broad market move carries no information here."""
    c, r, inside = p.close, p.returns, p.member
    raw = {"12-month return, skipping one": c.shift(21) / c.shift(252) - 1, "1-month return": c / c.shift(21) - 1, "1-week return": c / c.shift(5) - 1,
           "volatility": r.rolling(60).std(), "below 1-year high": c / c.rolling(252).max() - 1, "volume trend": p.turnover.rolling(20).mean() / p.turnover.rolling(120).mean(),
           "size of trading": p.turnover.rolling(60).mean()}
    sector = r.where(inside).T.groupby(p.sector).mean().T.rolling(21).sum()
    raw["sector 1-month return"] = pd.DataFrame({s: sector[p.sector[s]] if p.sector[s] in sector else np.nan for s in p.symbols}, p.dates)
    return {k: v.where(inside).rank(axis=1, pct=True) - 0.5 for k, v in raw.items()}


def share_study(p, h: int = 20, step: int = 5, refit: int = 60) -> dict:
    """Fit and test on every fifth session. Refit about four times a year."""
    F = share_features(p)
    names = list(F)
    X = np.stack([F[k].to_numpy(float) for k in names], axis=2)
    # A share that stops trading is valued at its last price, so failures count.
    ret = p.close.ffill().shift(-h) / p.open.shift(-1) - 1
    ret = ret.where(p.member).to_numpy(float, copy=True)
    ret[len(ret) - h:] = np.nan
    with np.errstate(all="ignore"):
        mid = np.array([np.nanmedian(x) if np.isfinite(x).sum() > 20 else np.nan for x in ret])
    y = np.where(np.isfinite(ret) & np.isfinite(mid)[:, None], ret > mid[:, None], np.nan)
    full = np.isfinite(X).all(axis=2)
    adv, vol = p.turnover.rolling(20).mean().to_numpy(float), p.returns.rolling(20).std().to_numpy(float)
    n = len(X)
    days = np.arange(n - 1, 251, -step)[::-1]        # always includes the latest session
    P, cut, w, past, use = np.full(ret.shape, np.nan), -1, None, [], 0.0
    for t in days[days >= 252 + START]:
        if w is None or t - cut >= refit:
            tr = days[days + h < t]
            m = full[tr] & np.isfinite(y[tr])
            w, cut = logistic(X[tr][m], y[tr][m], ridge=m.sum() / 100), t
            seen = [g for d, g in past if d + h < t]
            use = weight(np.array(seen), max(1, 3 * h // step)) if seen else 0.0
        P[t, full[t]] = 1 / (1 + np.exp(-(w[0] + X[t, full[t]] @ w[1:])))
        k = np.isfinite(P[t]) & np.isfinite(y[t])
        if k.any():
            past.append((t, float((0.25 - (P[t, k] - y[t, k]) ** 2).mean())))
    gains = np.array([g for _, g in past])
    block = max(1, 3 * h // step)
    top, ic = [], []
    for t, _ in past:
        k = np.flatnonzero(np.isfinite(P[t]) & np.isfinite(ret[t]))
        best = k[np.argsort(-P[t, k])[:max(5, len(k) // 10)]]
        cost = np.mean([DELIVERY.round_trip(TICKET, adv[t, j], vol[t, j]) for j in best])
        top.append(ret[t, best].mean() - ret[t, k].mean() - cost)
        ic.append(pd.Series(P[t, k]).corr(pd.Series(ret[t, k]), method="spearman"))
    d = [t for t, _ in past]
    a, b = P[d].ravel(), y[d].ravel()
    k = np.isfinite(a) & np.isfinite(b)
    score, tops = block_score(gains, block), block_score(np.array(top), block)
    t = n - 1
    now = [{"symbol": s, "model": float(P[t, j]), "probability": 0.5 + use * (float(P[t, j]) - 0.5)} for j, s in enumerate(p.symbols) if np.isfinite(P[t, j])]
    return {"horizon": h, "origin": str(p.dates[-1].date()), "tests": len(past), "forecasts": int(k.sum()), "hit_rate": float(((a[k] > 0.5) == (b[k] == 1)).mean()),
            "brier": float(((a[k] - b[k]) ** 2).mean()), "base_brier": 0.25, "score": score, "rank_correlation": float(np.nanmean(ic)), "top_tenth": float(np.mean(top)), "top_score": tops,
            "trusted": bool(min(score, tops) >= MIN_T and np.mean(top) > 0), "weight": use, "calibration": calibration(a[k], b[k]),
            "drivers": sorted(({"name": x, "effect": float(v)} for x, v in zip(names, w[1:])), key=lambda x: -abs(x["effect"])), "now": sorted(now, key=lambda x: -x["model"])}

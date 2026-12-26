"""Do the forecasts know anything, and is it worth money? Two questions, answered separately.

forecast.py makes the forecasts and grades them by Brier score. This adds what that lacks: log loss, corrections for
testing many forecasts, complete reruns trained on the wrong outcomes, tests of the ranges shown beside each forecast,
and a check on how the combined forecast hands out influence. It changes no model and no stored forecast.

Every loss is compared with quoting the historical rate on the same day. "Gain" is how much smaller the loss was.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import norm
from scipy.stats import t as student

from .. import evidence
from ..costs import DELIVERY, FUTURES
from ..scanner import MIN_T, TICKET
from ..validation import block_score
from . import forecast as F

PROTOCOL = {
    "version": 1, "fixed_on": "2026-12-26",
    "forecasts": 14,            # 9 of the index, 2 of shares, 3 ranges; every p-value is corrected for all of them
    "loss": "log loss; pinball loss at 10%, 50% and 90% for ranges",
    "level": 0.05, "placebos": 999, "block": "three horizons, at least 5 sessions",
    "act": 0.03,                # distance from the usual rate that forecast.grade already requires before acting
    "live_looks": evidence.PROTOCOL["looks"],
}
Q = (0.1, 0.5, 0.9)
SHARE_BLOCK = 12                # decisions, five sessions apart


def block_of(h: int) -> int:
    return max(5, 3 * h)


# --- losses

def log_loss(p, y):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def brier(p, y):
    return (p - y) ** 2


def pinball(q, r):
    """q: rows x quantiles. Mean over the quantiles; lowest in expectation for the true quantiles."""
    e = np.asarray(r)[:, None] - q
    return np.maximum(np.array(Q) * e, (np.array(Q) - 1) * e).mean(axis=1)


def average(x, block: int) -> dict:
    """Mean of a daily series with a 95% interval, from the same blocks that block_score uses."""
    x = np.asarray(x, float)
    b = x[:len(x) // block * block].reshape(-1, block)
    seen = np.isfinite(b)
    m = np.where(seen, b, 0).sum(1)[seen.any(1)] / seen.sum(1)[seen.any(1)]
    n = len(m)
    if n < 12 or m.std() < 1e-15:
        return {"mean": float(np.nanmean(x)) if np.isfinite(x).any() else float("nan"), "low": float("nan"), "high": float("nan"), "se": float("nan"), "blocks": n, "score": float("nan"), "p": 1.0}
    se, s = m.std(ddof=1) / np.sqrt(n), block_score(x, block)
    half = student.ppf(0.975, n - 1) * se
    return {"mean": float(m.mean()), "low": float(m.mean() - half), "high": float(m.mean() + half), "se": float(se), "blocks": n, "score": s, "p": float(norm.sf(s))}


def slope(xy: np.ndarray, xx: np.ndarray, block: int, reps: int = 1999) -> dict:
    """How much of a forecast's distance from the usual rate comes true: 1 is well judged, 0 says nothing, below 1 is
    overconfident. xy, xx: sums per day of distance x outcome and distance squared."""
    if xx.sum() < 1e-12:
        return {"slope": None, "low": None, "high": None}
    C = evidence.resamples(len(xx), reps, block, 3)
    b = (C @ xy) / np.maximum(C @ xx, 1e-12)
    return {"slope": float(xy.sum() / xx.sum()), "low": float(np.quantile(b, .025)), "high": float(np.quantile(b, .975))}


# --- the index forecasts, as forecast.walk makes them

def combine(d: pd.DataFrame, h: int, gradual: bool = False) -> np.ndarray:
    """The combined forecast worked out again from the models' own. gradual: the rule used until 26 December 2026, which
    gave a share of influence for every bit of score above zero, kept to show why it was replaced."""
    base, y = d["Historical rate"].to_numpy(), d["y"].to_numpy()
    P = d[list(F.MODELS)].to_numpy()
    rows = np.flatnonzero(np.isfinite(base))
    out = np.full(len(d), np.nan)
    for s in range(rows[0], len(d), F.REFIT):
        e = min(s + F.REFIT, len(d))
        past = rows[(rows + h < s)]
        past = past[np.isfinite(y[past])]
        a = np.zeros(2)
        for j in (0, 1):
            g = brier(base[past], y[past]) - brier(P[past, j], y[past])
            v = block_score(g, block_of(h)) if len(g) >= 12 * block_of(h) else np.nan
            a[j] = 0 if not np.isfinite(v) else np.clip(v / MIN_T, 0, 1) if gradual else float(v >= MIN_T)
        a /= max(a.sum(), 1)
        out[s:e] = base[s:e] * (1 - a.sum()) + P[s:e] @ a
    return out


def ranges(X: np.ndarray, ret: np.ndarray, rows, h: int) -> np.ndarray:
    """The bad, middle and good case shown with each forecast (rows x 6): first from the most similar past days, as the
    page works them out, then from all past days. Only outcomes known at that close are used."""
    full, known = np.isfinite(X).all(axis=1), np.isfinite(ret)
    out = np.full((len(rows), 6), np.nan)
    for i, t in enumerate(rows):
        ok = np.flatnonzero(full[:t] & known[:t] & (np.arange(t) + h <= t))
        m, sd = X[ok].mean(0), X[ok].std(0)
        Z, now = np.clip((X[ok] - m) / sd, -4, 4), np.clip((X[t] - m) / sd, -4, 4)
        d = ((now - Z) ** 2).sum(axis=1)
        k = min(F.NEIGHBOURS, len(ok))
        near = ok[np.argpartition(d, k - 1)[:k]]
        out[i] = np.r_[np.quantile(ret[near], Q), np.quantile(ret[ok], Q)]
    return out


def index_forecasts(X: pd.DataFrame, ret: pd.Series, h: int) -> dict:
    """Everything said about one horizon on days whose outcome is known: base, outcomes, probabilities, ranges."""
    d = F.walk(X, ret, h)
    x = d.dropna(subset=["Combined", "y"])
    rows = np.flatnonzero(d.index.isin(x.index))
    r = ranges(X.to_numpy(float), ret.to_numpy(float), rows, h)
    return {"walk": d, "rows": rows, "dates": x.index, "y": x["y"].to_numpy(), "ret": x["ret"].to_numpy(), "base": x["Historical rate"].to_numpy(),
            "p": {m: x[m].to_numpy() for m in (*F.MODELS, "Combined")}, "gradual": combine(d, h, True)[rows], "range": r[:, :3], "past_range": r[:, 3:]}


# --- the share ranking, written again so that every single forecast can be examined

def share_inputs(p) -> dict:
    X = np.stack([v.to_numpy(float) for v in F.share_features(p).values()], axis=2)
    ret = (p.close.ffill().shift(-20) / p.open.shift(-1) - 1).where(p.member).to_numpy(float, copy=True)
    ret[len(ret) - 20:] = np.nan
    return {"X": X, "ret": ret, "full": np.isfinite(X).all(axis=2), "adv": p.turnover.rolling(20).mean().to_numpy(float), "vol": p.returns.rolling(20).std().to_numpy(float), "dates": p.dates}


def share_forecasts(s: dict, ret: np.ndarray | None = None, h: int = 20, step: int = 5, refit: int = 60) -> dict:
    """Probabilities that each share beats the middle one: the model's own, and as shown after earned influence."""
    X, full, ret = s["X"], s["full"], s["ret"] if ret is None else ret
    n = len(X)
    fine = np.isfinite(ret)
    y = np.full(ret.shape, np.nan)
    for t in np.flatnonzero(fine.sum(axis=1) > 20):
        y[t, fine[t]] = ret[t, fine[t]] > np.median(ret[t, fine[t]])
    P, shown, days, w, last = np.full(ret.shape, np.nan), np.full(ret.shape, np.nan), np.arange(n - 1, 251, -step)[::-1], None, 0
    gain, use = {}, 0.0
    for t in days[days >= 252 + F.START]:
        if w is None or t - last >= refit:
            tr = days[days + h < t]
            ok = full[tr] & np.isfinite(y[tr])
            w, last = F.logistic(X[tr][ok], y[tr][ok], ok.sum() / 100), t
            past = np.array([g for d, g in gain.items() if d + h < t])
            use = F.weight(past, SHARE_BLOCK) if len(past) else 0.0
        q = 1 / (1 + np.exp(-(w[0] + X[t, full[t]] @ w[1:])))
        P[t, full[t]], shown[t, full[t]] = q, 0.5 + use * (q - 0.5)
        k = np.isfinite(P[t]) & np.isfinite(y[t])
        if k.any():
            gain[int(t)] = float((0.25 - brier(P[t, k], y[t, k])).mean())
    rows = np.array(list(gain))
    return {"rows": rows, "dates": s["dates"][rows], "P": P[rows], "shown": shown[rows], "y": y[rows], "ret": ret[rows], "latest": P[n - 1]}


def top_tenth(s: dict, f: dict) -> np.ndarray:
    """What buying the ten percent ranked highest earned over the average share, after delivery costs, per decision."""
    out = []
    for i, t in enumerate(f["rows"]):
        k = np.flatnonzero(np.isfinite(f["P"][i]) & np.isfinite(f["ret"][i]))
        best = k[np.argsort(-f["P"][i, k])[:max(5, len(k) // 10)]]
        out.append(f["ret"][i, best].mean() - f["ret"][i, k].mean() - np.mean([DELIVERY.round_trip(TICKET, s["adv"][t, j], s["vol"][t, j]) for j in best]))
    return np.array(out)


# --- the wrong outcomes

def wrong_dates(ret: pd.Series, k: int) -> pd.Series:
    """The outcomes moved k sessions along, end joined to start. Their own pattern stays; the link with the inputs goes."""
    v = ret.to_numpy(float, copy=True)
    end = int(np.flatnonzero(np.isfinite(v))[-1]) + 1
    v[:end] = np.roll(v[:end], k)
    return pd.Series(v, ret.index)


def wrong_shares(ret: np.ndarray, twin: evidence.Twin) -> np.ndarray:
    """Each share is given the outcomes of another member. A partner lasts until one of the two leaves the index."""
    out = np.full(ret.shape, np.nan)
    for a, b, to in zip(twin.first, twin.first[1:] + [len(ret)], twin.maps):
        out[a:b] = ret[a:b, to]
    return out


# --- grading

def per_day(P, y, base, loss) -> np.ndarray:
    """Average gain over all forecasts of a day: 200 shares on one day are one test."""
    g = loss(np.broadcast_to(base, P.shape), y) - loss(P, y)
    return np.nanmean(g, axis=1) if g.ndim == 2 else g


def gains(ix: dict[int, dict], sh: dict) -> dict[tuple, dict]:
    """(target, horizon, model) -> daily gains and what is needed to grade them."""
    out = {}
    for h, x in ix.items():
        for m, p in x["p"].items():
            out["NIFTY 50", h, m] = {"gain": per_day(p, x["y"], x["base"], log_loss), "brier": per_day(p, x["y"], x["base"], brier), "loss": log_loss(x["base"], x["y"]).mean(), "block": block_of(h), "dates": x["dates"]}
        a, b = pinball(x["range"], x["ret"]), pinball(x["past_range"], x["ret"])
        out["NIFTY 50", h, "Range"] = {"gain": b - a, "brier": None, "loss": b.mean(), "block": block_of(h), "dates": x["dates"]}
    half = np.full(sh["P"].shape, 0.5)
    for m, k in (("Share ranking", "P"), ("Share ranking, as shown", "shown")):
        out["shares", 20, m] = {"gain": per_day(sh[k], sh["y"], half, log_loss), "brier": per_day(sh[k], sh["y"], half, brier), "loss": np.log(2), "block": SHARE_BLOCK, "dates": sh["dates"]}
    return out


def steady(gain, dates, block: int, cond: pd.DataFrame) -> dict:
    """Without its best year, and by market condition as known when the forecast was made."""
    years = np.asarray(dates.year)
    c = cond.reindex(dates).to_numpy(bool)
    return {"without_best_year": float(min(gain[years != y].mean() for y in np.unique(years))),
            "conditions": {k: average(np.where(c[:, i], gain, np.nan), block) for i, k in enumerate(cond)}}


def judge(x: dict) -> dict:
    """x: gain (from `average`), differs (share of days it said something else than the usual rate), brier_gain (None for
    ranges), p_loss and p_placebo (both corrected), without_best_year, conditions, leaks."""
    lv = PROTOCOL["level"]
    if x["differs"] == 0:
        return {"verdict": "says nothing", "failed": []}
    tests = {"beats the usual rate": x["gain"]["mean"] > 0 and x["p_loss"] < lv,
             "beats training on the wrong outcomes": x["p_placebo"] < lv,
             "better Brier score too": x["brier_gain"] is None or x["brier_gain"] > 0,
             "does not rest on one year or fail in a market condition": x["without_best_year"] > 0 and not any(c["high"] < 0 for c in x["conditions"].values()),
             "uses no later information": not x["leaks"]}
    verdict = "candidate" if all(tests.values()) else "worse than the usual rate" if x["gain"]["high"] < 0 else "no skill shown"
    return {"verdict": verdict, "failed": [k for k, ok in tests.items() if not ok]}


# --- is it worth money? asked separately

def trade(p, x: dict, model: str, h: int, open_: pd.Series) -> dict:
    """Go long or short NIFTY futures when the forecast is clearly away from the usual rate, a 1/h part per decision,
    from the next open to the close h sessions later. Futures prices of 2020 to 2026 are not joined here, so: longs pay
    the full cash rate, shorts receive none, dividends are left out, and every part pays both sides at today's charges."""
    n = len(p.dates)
    side = np.zeros(n)
    lean = x["p"][model] - x["base"]
    side[x["rows"]] = np.where(np.abs(lean) > PROTOCOL["act"], np.sign(lean), 0)
    c, o, cash = p.index["^NSEI"].to_numpy(float), open_.to_numpy(float), p.cash.to_numpy(float)
    day, first = np.r_[0, c[1:] / c[:-1] - 1], c / o - 1
    buy, sell = (float(FUTURES.fees(1e6, b)) / 1e6 + FUTURES.half_spread for b in (True, False))
    r = np.zeros(n)
    for k in range(1, h + 1):                       # the part decided k sessions earlier
        s = np.r_[np.zeros(k), side[:-k]]
        r += s * np.nan_to_num(first if k == 1 else day) - np.maximum(s, 0) * cash
        if k == 1:
            r -= np.where(s > 0, buy, np.where(s < 0, sell, 0))
        if k == h:
            r -= np.where(s > 0, sell, np.where(s < 0, buy, 0))
    a = x["rows"][0] + 1
    r, m = r[a:] / h, (day - cash)[a:]
    acted = int((side != 0).sum())
    out = {"decisions": acted, "yearly": float(r.mean() * evidence.ANN), "hold": float(m.mean() * evidence.ANN)}
    if not acted:
        return out | {"alpha": 0.0, "se": 0.0, "beta": 0.0, "p": 1.0, "sharpe": None, "hold_sharpe": None, "worst_fall": 0.0, "hold_worst_fall": None}
    f = evidence.adjusted(r[:, None], m[:, None], evidence.resamples(len(r), 4999, 21, 4))
    fall = lambda z: float((np.cumprod(1 + z) / np.maximum.accumulate(np.r_[1, np.cumprod(1 + z)])[1:] - 1).min())
    sharpe = lambda z: float(z.mean() / z.std(ddof=1) * np.sqrt(evidence.ANN))
    return out | {"alpha": float(f["alpha"][0]), "se": float(f["se"][0]), "beta": float(f["beta"][0]), "p": float(f["p"][0]), "sharpe": sharpe(r), "hold_sharpe": sharpe(m), "worst_fall": fall(r), "hold_worst_fall": fall(m)}


# --- the live record

def live(rows: pd.DataFrame) -> list[dict]:
    """Grades stored forecasts (columns model, version, target, horizon, origin, p, b, y; y missing while unknown).
    There is no verdict before a planned look: a run of early successes says nothing and must not earn trust."""
    looks = {int(k): v for k, v in PROTOCOL["live_looks"].items()}
    out = []
    for (m, v, t, h), g in rows.groupby(["model", "version", "target", "horizon"]):
        d = g.dropna(subset=["y"])
        days = d.assign(gain=log_loss(d["b"], d["y"]) - log_loss(d["p"], d["y"])).groupby("origin")["gain"].mean().sort_index()
        due = [n for n in sorted(looks) if len(days) >= n]
        x = {"model": m, "version": v, "target": t, "horizon": int(h), "stored": len(g), "waiting": len(g) - len(d), "days": len(days)}
        if due:
            a = average(days.iloc[:due[-1]], block_of(int(h)))
            level = looks[due[-1]] / PROTOCOL["forecasts"]
            x |= {"status": "judged", "gain": a, "level": level, "confirmed": bool(a["mean"] > 0 and a["p"] < level)}
        else:
            x |= {"status": "too early", "next_look": min(looks)}
        out.append(x)
    return out

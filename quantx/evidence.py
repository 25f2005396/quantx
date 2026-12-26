"""Is a result skill, or what luck and searching would have produced anyway?

This sits on top of the research protocol in research.py and validation.py and changes neither. It adds what they lack:
  twins       the same trades in randomly chosen members, put through the same choice of settings and the same costs
  adjustment  the return left after market exposure, with errors from resampling blocks of sessions
  search      corrections for everything that was tried, not only for the settings of one strategy
  regimes     results by market condition, as known the evening before
  leaks       the whole procedure repeated with a scrambled future; decisions made before must not change
  judge       one rule, fixed in PROTOCOL before any result was computed
  Record      an append-only file of every run, the failures included

A strategy that passes is a candidate for more testing. Nothing here can enable trading.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import replace
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from scipy.stats import norm

from .backtest import Config, simulate
from .data import Panel
from .risk import ANN
from .strategies import Spec, equal_weight

PROTOCOL = {
    "version": 1, "fixed_on": "2026-12-26",
    "tradable": 18,                 # 10 strategy runs and 8 setups of the paper desk; every p-value is corrected for all of them
    "level": 0.05,
    "twins": 499, "resamples": 9999, "block": 21,
    "warmup": 252, "train": 756, "test": 126,
    "seen_until": "2026-12-24",     # everything up to here has been looked at
    "looks": {"494": 0.01, "988": 0.04},      # sessions after that date: share of the 5% spent on that look
}


def digest(x) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True, default=str).encode()).hexdigest()[:16]


# --- the walk-forward, written again on its own so that it also checks the published one

def grid(p: Panel, spec: Spec, weights: list[pd.DataFrame]) -> np.ndarray:
    cfg = Config(costs=spec.costs, long_only=spec.long_only)
    return np.column_stack([simulate(p, w, cfg, PROTOCOL["warmup"]).returns.to_numpy() for w in weights])


def choose(active: np.ndarray, train: int, test: int) -> list[tuple[int, int, int]]:
    """(first row, last row + 1, setting) of each period, chosen on the `train` rows before it."""
    out = []
    for a in range(train, len(active), test):
        past = active[a - train:a]
        sd = past.std(axis=0, ddof=1)
        score = np.where(sd > 0, past.mean(axis=0) / np.where(sd > 0, sd, 1), -np.inf)
        out.append((a, min(a + test, len(active)), int(score.argmax())))
    return out


def stitch(p: Panel, weights: list[pd.DataFrame], folds) -> tuple[pd.DataFrame, int]:
    """One table of decisions from the chosen settings, and the row it starts on."""
    off = PROTOCOL["warmup"] + 1
    V = [w.to_numpy(float) for w in weights]
    out = np.full(V[0].shape, np.nan)
    for a, b, k in folds:
        first, end = a + off - 1, b + off - 1            # decided at the close before the row traded
        out[first:end] = V[k][first:end]
        if np.isnan(out[first]).all():                    # take over what the new setting is holding
            last = np.flatnonzero(~np.isnan(V[k][:first + 1]).all(axis=1))
            out[first] = V[k][last[-1]] if len(last) else 0.0
    return pd.DataFrame(out, p.dates, p.symbols), folds[0][0] + off - 1


def walk(p: Panel, spec: Spec, weights: list[pd.DataFrame], bench: np.ndarray) -> dict:
    """The whole procedure from weights to one stitched run. bench: the basket's return on each row after the warm-up."""
    cash = p.cash.to_numpy(float)[PROTOCOL["warmup"] + 1:]
    R = grid(p, spec, weights)
    folds = choose(R - (bench if spec.long_only else cash)[:, None], PROTOCOL["train"], PROTOCOL["test"])
    w, start = stitch(p, weights, folds)
    r = simulate(p, w, Config(costs=spec.costs, long_only=spec.long_only), start).returns
    return {"returns": r, "weights": w, "start": start, "folds": folds, "grid": R}


def basket(p: Panel) -> np.ndarray:
    return simulate(p, equal_weight(p), Config(), PROTOCOL["warmup"]).returns.to_numpy()


# --- random twins

class Twin:
    """The same trades in other names. Members are paired one to one at random, and a pairing lasts until one of the two
    leaves the index, so holding periods, number of names, sizes, dates and turnover stay as they were. One Twin serves all
    settings of a strategy: they then stay as alike as the real ones, and choosing among them is as easy or as hard."""

    def __init__(self, p: Panel, seed, within_sector: bool = False):
        g = np.random.default_rng(seed)
        inside = p.member.to_numpy(bool)
        groups = pd.factorize(p.sector.reindex(p.symbols))[0] if within_sector else np.zeros(len(p.symbols), int)
        to = np.arange(len(p.symbols))
        self.first, self.maps = [], []
        before = np.zeros(len(p.symbols), bool)
        for t in np.flatnonzero(np.r_[True, (inside[1:] != inside[:-1]).any(axis=1)]):
            now = inside[t]
            to = to.copy()
            for k in np.unique(groups[now]):
                here = now & (groups == k)
                keep = here & before & here[to]                      # still a member, and so is its partner
                need, free = np.flatnonzero(here & ~keep), np.setdiff1d(np.flatnonzero(here), to[keep])
                to[need] = g.permutation(free)
            self.first.append(int(t))
            self.maps.append(to)
            before = now

    def apply(self, w: pd.DataFrame) -> pd.DataFrame:
        V = w.to_numpy(float)
        hold = np.isnan(V).all(axis=1)
        V, out = np.nan_to_num(V), np.zeros(V.shape)
        for a, b, to in zip(self.first, self.first[1:] + [len(V)], self.maps):
            for s in np.flatnonzero(V[a:b].any(axis=0)):
                out[a:b, to[s]] += V[a:b, s]
        out[hold] = np.nan
        return pd.DataFrame(out, w.index, w.columns)


def twin_p(real: float, twins: np.ndarray) -> float:
    """How often a twin does at least as well. The real run counts as one of them, so this is never zero."""
    return float((1 + (np.asarray(twins) >= real).sum()) / (1 + len(twins)))


# --- return left after market exposure

def resamples(n: int, reps: int, block: int, seed: int = 0) -> np.ndarray:
    """Stationary bootstrap (Politis and Romano 1994) as counts: reps x n, how often each session is drawn."""
    g = np.random.default_rng(seed)
    out = np.empty((reps, n), np.float32)
    row = np.arange(n)
    for k in range(reps):
        new = g.random(n) < 1 / block
        new[0] = True
        at = np.maximum.accumulate(np.where(new, row, 0))
        out[k] = np.bincount((g.integers(0, n, n)[at] + row - at) % n, minlength=n)
    return out


def fit(R: np.ndarray, M: np.ndarray, w: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Least squares r = a + b m for every column of R on the same column of M, once per row of weights w. Returns a, b."""
    N = w.sum(axis=1, keepdims=True)
    r, m, mm, rm = (w @ x / N for x in (R, M, M * M, R * M))
    b = (rm - r * m) / np.maximum(mm - m * m, 1e-18)
    return r - b * m, b


def adjusted(R: np.ndarray, M: np.ndarray, C: np.ndarray, use: np.ndarray | None = None) -> dict:
    """Yearly return after market exposure, per column, with resampled errors. R and M are over cash, rows x columns.
    `use` limits it to some sessions. t uses the resampled error; p is one-sided, from the resampled t themselves."""
    keep = np.ones(len(R)) if use is None else use.astype(float)
    a, b = fit(R, M, keep[None, :])
    A, _ = fit(R, M, C * keep.astype(np.float32))
    se = A.std(axis=0, ddof=1)
    T = (A - a) / se
    t = a[0] / se
    return {"alpha": a[0] * ANN, "beta": b[0], "se": se * ANN, "t": t, "p": (1 + (T >= t).sum(axis=0)) / (1 + len(T)), "T": T}


def appraisal(R: np.ndarray, M: np.ndarray) -> np.ndarray:
    """Yearly return after market exposure per unit of its own risk: what real runs and twins are compared on."""
    a, b = fit(R, M, np.ones((1, len(R))))
    return a[0] / (R - b * M).std(axis=0, ddof=2) * np.sqrt(ANN)


# --- everything that was tried

def holm(p, of: int | None = None) -> np.ndarray:
    """Holm's correction: valid however the tests depend on each other. `of` counts tests that are not in the list."""
    p = np.asarray(p, float)
    n, order = max(of or 0, len(p)), np.argsort(p)
    out = np.empty(len(p))
    out[order] = np.minimum(np.maximum.accumulate(p[order] * (n - np.arange(len(p)))), 1)
    return out


def romano_wolf(t: np.ndarray, T: np.ndarray) -> np.ndarray:
    """Step-down p-values that use how the series move together (Romano and Wolf 2005). T: resampled, centred, reps x series."""
    order = np.argsort(-t)
    out, worst = np.empty(len(t)), 0.0
    for i, k in enumerate(order):
        worst = max(worst, (1 + (T[:, order[i:]].max(axis=1) >= t[k]).sum()) / (1 + len(T)))
        out[k] = worst
    return out


def spa(D: np.ndarray, C: np.ndarray) -> float:
    """Hansen's (2005) test that nothing among the columns of D has a positive mean. Hopeless columns are not counted
    against the good ones."""
    n, d = len(D), D.mean(axis=0)
    S = C @ D / n
    w = (S - d).std(axis=0, ddof=1) * np.sqrt(n)
    ok = w > 1e-12
    d, S, w = d[ok], S[:, ok], w[ok]
    shift = np.where(d >= -w * np.sqrt(2 * np.log(np.log(n)) / n), d, 0.0)
    best = max(float((np.sqrt(n) * d / w).max()), 0.0)
    return float((1 + (np.maximum((np.sqrt(n) * (S - shift) / w).max(axis=1), 0) >= best).sum()) / (1 + len(S)))


# --- market conditions

def conditions(p: Panel) -> pd.DataFrame:
    """Four overlapping sets of sessions. Each session is labelled with what was known at the close before it."""
    nifty, vix = p.index["^NSEI"], p.index["^INDIAVIX"]
    up = nifty > nifty.rolling(200).mean()
    wild = vix > vix.expanding(252).median()
    known = nifty.rolling(200).mean().notna() & vix.expanding(252).median().notna()
    x = pd.DataFrame({"rising market": up & known, "falling market": ~up & known, "high volatility": wild & known, "low volatility": ~wild & known})
    return x.shift(1, fill_value=False)


def timing(w: pd.DataFrame, start: int, market: np.ndarray, reps: int = 1999, seed: int = 0) -> dict:
    """Did being more invested go with better sessions? Yearly gain from changing the amount invested, against the same
    changes moved to other dates. Twins cannot show this, as they are invested on the same days."""
    held = w.ffill().fillna(0).abs().sum(axis=1).to_numpy()[start:-1]
    g = held - held.mean()
    n = len(g)
    lags = np.random.default_rng(seed).integers(PROTOCOL["block"], n - PROTOCOL["block"], reps)
    got = float(g @ market / n * ANN)
    other = np.array([np.roll(g, k) @ market for k in lags]) / n * ANN
    return {"gain": got, "p": twin_p(got, other)}


# --- leaks

def scramble(p: Panel, last: int, seed: int = 0) -> Panel:
    """The same data up to row `last` and nonsense after it: other prices, volumes, members and interest."""
    g = np.random.default_rng(seed)
    after = np.arange(len(p.dates)) > last
    n = int(after.sum())

    def change(x, k):
        x = x.copy().astype(float)
        V = x.to_numpy(copy=True)
        V[after] = V[after] * k
        return pd.DataFrame(V, x.index, x.columns)
    walk_ = np.exp(np.cumsum(g.normal(0, 0.03, (n, len(p.symbols))), axis=0))
    amount = np.exp(g.normal(0, 1, (n, len(p.symbols))))
    M = p.member.to_numpy(bool).copy()
    M[after] = M[after][:, g.permutation(len(p.symbols))] & p.close.notna().to_numpy()[after]
    cash = p.cash.to_numpy(float).copy()
    cash[after] = g.uniform(0, 5e-4, n)
    return replace(p, open=change(p.open, walk_), high=change(p.high, walk_), low=change(p.low, walk_), close=change(p.close, walk_),
                   volume=change(p.volume, amount), turnover=change(p.turnover, amount * walk_), member=pd.DataFrame(M, p.dates, p.symbols),
                   index=change(p.index, np.exp(np.cumsum(g.normal(0, 0.02, (n, p.index.shape[1])), axis=0))), cash=pd.Series(cash, p.dates))


def leaks(p: Panel, spec: Spec, rows, seed: int = 0) -> list[str]:
    """Repeat everything, the choice of settings included, on data scrambled after each row. Returns the first decision
    that changed although it was made before the data did, for each row where there is one."""
    def decisions(q):
        return walk(q, spec, [spec.fn(q, **c) for c in spec.configs(q.breadth)], basket(q))["weights"].to_numpy()
    real, bad = decisions(p), []
    for i in rows:
        same = np.isclose(decisions(scramble(p, i, seed))[:i + 1], real[:i + 1], rtol=1e-9, atol=1e-12, equal_nan=True).all(axis=1)
        if not same.all():
            bad.append(f"{p.dates[int(np.argmin(same))].date()}, with data changed after {p.dates[i].date()}")
    return bad


# --- the rule

def detectable(se: float, level: float, power: float = 0.8) -> float:
    """The smallest true yearly edge that would be found this often."""
    return float(se * (norm.ppf(1 - level) + norm.ppf(power)))


def judge(x: dict) -> dict:
    """x: p_market and p_twins (already corrected), alpha and se, stress {name: alpha}, without_best_year, regimes
    {name: (alpha, se)}, leaks, published (whether the existing gates pass)."""
    lv = PROTOCOL["level"]
    against = [k for k, (a, s) in x["regimes"].items() if a + 1.96 * s < 0]
    tests = {
        "beats the market after adjusting for exposure": x["alpha"] > 0 and x["p_market"] < lv,
        "beats its random twins": x["p_twins"] < lv,
        "survives double costs, a day's delay and risk limits": all(a > 0 for a in x["stress"].values()),
        "does not rest on one year or fail in a regime": x["without_best_year"] > 0 and not against,
        "uses no later information": not x["leaks"],
        "passes the existing gates": bool(x["published"]),
    }
    if all(tests.values()):
        verdict = "candidate"
    elif x["alpha"] + 1.96 * x["se"] < 0:
        verdict = "harmful"
    else:
        verdict = "unproven"
    return {"verdict": verdict, "tests": tests, "failed": [k for k, ok in tests.items() if not ok]}


# --- data nobody has looked at yet

def later(returns: pd.Series, market: pd.Series) -> dict:
    """The one confirmation that counts: sessions after `seen_until`, both series over cash. Locked until a planned look
    is due, because looking whenever one likes finds something sooner or later."""
    r = returns[returns.index > PROTOCOL["seen_until"]]
    looks = {int(k): v for k, v in PROTOCOL["looks"].items()}
    due = [n for n in sorted(looks) if len(r) >= n]
    if not due:
        return {"status": "locked", "sessions": len(r), "next_look": min(looks)}
    n = due[-1]
    r, m = r.iloc[:n], market.reindex(r.index).iloc[:n]
    a = adjusted(r.to_numpy()[:, None], m.to_numpy()[:, None], resamples(n, PROTOCOL["resamples"], PROTOCOL["block"]))
    return {"status": "open", "sessions": n, "alpha": float(a["alpha"][0]), "p": float(a["p"][0]), "level": looks[n], "confirmed": bool(a["p"][0] < looks[n])}


# --- the record

class Record:
    """Every run, kept for good. Rows are chained by hash, and the database itself refuses changes and deletions."""

    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            create table if not exists runs(id integer primary key, time text not null, kind text not null, name text not null,
              protocol text not null, code text not null, data text not null, body text not null, prev text not null, hash text not null);
            create trigger if not exists keep_rows before delete on runs begin select raise(abort, 'the record is append-only'); end;
            create trigger if not exists keep_values before update on runs begin select raise(abort, 'the record is append-only'); end;""")

    def add(self, kind: str, name: str, body: dict, code: str, data: str) -> None:
        last = self.db.execute("select hash from runs order by id desc limit 1").fetchone()
        row = (datetime.now(timezone.utc).isoformat(timespec="seconds"), kind, name, digest(PROTOCOL), code, data,
               json.dumps(body, sort_keys=True, default=float), last[0] if last else "")
        with self.db:
            self.db.execute("insert into runs(time, kind, name, protocol, code, data, body, prev, hash) values(?,?,?,?,?,?,?,?,?)",
                            (*row, hashlib.sha256("\x1f".join(row).encode()).hexdigest()))

    def intact(self) -> bool:
        prev = ""
        for *row, h in self.db.execute("select time, kind, name, protocol, code, data, body, prev, hash from runs order by id"):
            if row[-1] != prev or hashlib.sha256("\x1f".join(row).encode()).hexdigest() != h:
                return False
            prev = h
        return True

"""Independent simulator, real-data look-ahead tests, execution and dividend sensitivity. Argument: rebuild.py folder."""
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from math import floor, sqrt, trunc
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT)); F = sys.argv[1] if len(sys.argv) > 1 else ""
from quantx import data
from quantx.backtest import Config, simulate
from quantx.scanner import Scanner
from quantx.strategies import SPECS, equal_weight

def my_sim(p, T, start, long_only, fut):
    """Written from the documented rules, one order at a time, without reading arrays from backtest.py."""
    O, C, raw = p.open.to_numpy(), p.close.ffill().to_numpy(), p.close.to_numpy()
    tv = p.turnover.rolling(20, min_periods=5).mean().to_numpy(); sd = p.returns.rolling(20, min_periods=5).std().to_numpy()
    last = [np.flatnonzero(np.isfinite(raw[:, j]))[-1] for j in range(raw.shape[1])]
    T = T.to_numpy(); cash, h, want, age, eq = 1e7, {}, None, 0, [1e7]
    def fee(v, buy):
        if v == 0: return 0.0
        br = min(v * .0003, 20) if fut else 0; ex = v * (.0000183 if fut else .0000307); se = v * 1e-6
        tax = v * (.00002 if fut else .00115) if buy else v * (.0005 if fut else .001)
        return br + ex + se + tax + .18 * (br + ex + se) + (0 if buy or fut else 15.34)
    def slip(v, a, s): a = max(a, 1.0); return .0002 * min(max(sqrt(1e9 / a), 1), 10) + .5 * (s if np.isfinite(s) else .02) * sqrt(v / a)
    for i in range(start + 1, len(C)):
        cash += max(min(cash, eq[-1]), 0) * p.cash.iloc[i]
        for j in [j for j in h if last[j] <= i - 5]:
            v = h.pop(j) * C[i, j]; cash += v - fee(abs(v), v > 0 and False or v < 0)
        t = T[i - 1]
        if not np.isnan(t).all():
            px = lambda j: O[i, j] if np.isfinite(O[i, j]) else C[i - 1, j]
            e = cash + sum(q * px(j) for j, q in h.items()); want, age = {}, 0
            for j in set(np.flatnonzero(np.nan_to_num(t))) | set(h):
                w = t[j] if np.isfinite(t[j]) else 0.0; q = trunc(w * e / px(j)) if np.isfinite(px(j)) else 0
                want[j] = h.get(j, 0) if w and abs(q - h.get(j, 0)) * px(j) < .001 * e else q
        if want is not None:
            od = {}
            for j in want:
                if np.isfinite(O[i, j]) and tv[i - 1, j] > 0:
                    d = want[j] - h.get(j, 0); m = floor(.05 * tv[i - 1, j] / O[i, j]); d = max(-m, min(m, d))
                    if d: od[j] = [d, O[i, j] * (1 + np.sign(d) * slip(abs(d) * O[i, j], tv[i - 1, j], sd[i - 1, j]))]
            if long_only:
                have = cash + sum(-q * f - fee(-q * f, False) for q, f in od.values() if q < 0); cost = sum(q * f + fee(q * f, True) for q, f in od.values() if q > 0)
                if cost > have:
                    for j, x in od.items():
                        if x[0] > 0: x[0] = floor(x[0] * max(have, 0) / cost); want[j] = h.get(j, 0) + x[0]
            for j, (q, f) in od.items():
                if q: cash -= q * f + fee(abs(q) * f, q > 0); h[j] = h.get(j, 0) + q
            h = {j: q for j, q in h.items() if q}; age += 1
            if all(want[j] == h.get(j, 0) for j in want) or age >= 5: want = None
        eq.append(cash + sum(q * C[i, j] for j, q in h.items()))
    return np.array(eq)

def sim_job(k):
    u, s = k; p = data.load(u); d = pd.read_pickle(f"{F}/{u}_{s}.pkl"); r = d["oos"][1]; st = p.dates.get_loc(r.index[0]) - 1
    e = my_sim(p, d["targets"], st, SPECS[s].long_only, s == "pairs"); q = np.concatenate([[1.0], (1 + r).cumprod()]) * 1e7
    return f"{u:8s} {s:14s} final Rs {e[-1]:,.0f} vs {q[-1]:,.0f}; largest daily gap {np.abs(e / q - 1).max():.1e}"

def cut_job(u):
    p = data.load(u); out = []; ns = (900, 1700, 2300)
    for n in ns:
        cut = p.until(n)
        for s, sp in SPECS.items():
            c = sp.configs(p.breadth)[-1]; a, b = sp.fn(cut, **c), sp.fn(p, **c).iloc[:n]
            out.append((s, n, float(np.nanmax(np.abs((a - b).to_numpy()), initial=0)), bool((a.isna() == b.isna()).all().all())))
    full = Scanner(p); mism = 0
    for n in ns:
        x, y = Scanner(p.until(n)).scan(-1), full.scan(n - 1)
        mism += [(i["symbol"], i["setup"], round(i["score"], 9), i["evidence"]["t"]) for i in x] != [(i["symbol"], i["setup"], round(i["score"], 9), i["evidence"]["t"]) for i in y]
    return f"{u}: strategies changed by hiding the future {sum(a[2] > 1e-12 or not a[3] for a in out)} of {len(out)}; scanner {mism} of {len(ns)}"

def sens_job(u):
    p = data.load(u); st = p.dates.get_loc(pd.read_pickle(f"{F}/{u}_momentum.pkl")["oos"][1].index[0]) - 1; c = lambda r: (1 + r).prod() ** (247 / len(r)) - 1; o = []
    late = replace(p, open=p.close.copy()); raw = p.turnover / p.volume; noDiv = raw.where(p.close.notna()); r0 = noDiv.pct_change(fill_method=None)
    dv = (p.returns - r0).where(p.member); yrs = (p.dates[-1] - p.dates[0]).days / 365.25
    o.append(f"{u}: mean member dividend yield captured {dv.mean(axis=1).sum()/yrs:.2%} a year")
    b, bl = (simulate(x, equal_weight(x), Config(), st).returns for x in (p, late)); o.append(f"  equal-weight: open fill {c(b):.1%}, next-close fill {c(bl):.1%}")
    for s, sp in SPECS.items():
        T = pd.read_pickle(f"{F}/{u}_{s}.pkl")["targets"]; g = Config(costs=sp.costs, long_only=sp.long_only); a, z = simulate(p, T, g, st), simulate(late, T, g, st)
        T2 = T.shift(1); T2.iloc[:st] = np.nan
        o.append(f"  {s:14s} open fill {c(a.returns):.1%}, next-close fill {c(z.returns):.1%}, a day later {c(simulate(p, T2, g, st).returns):.1%}; mean invested {a.weights.abs().sum(axis=1).mean():.0%}; statutory fees {a.fees/a.equity.mean()/len(a.returns)*252:.2%}/yr, slippage {a.slippage/a.equity.mean()/len(a.returns)*252:.2%}/yr")
    return "\n".join(o)

if __name__ == "__main__":
    ks = [(u, s) for u in ("nifty200", "nifty50") for s in SPECS]
    with ProcessPoolExecutor(6) as ex:
        a = [ex.submit(cut_job, u) for u in ("nifty200", "nifty50")]; b = [ex.submit(sens_job, u) for u in ("nifty200", "nifty50")]; c = [ex.submit(sim_job, k) for k in ks]
        for f in c + a + b: print(f.result(), flush=True)
    p = data.load("nifty200"); n = len(p.dates); print("sessions per calendar year", round((n - 1) / ((p.dates[-1] - p.dates[0]).days / 365.25), 1), "(code annualises with 247)")

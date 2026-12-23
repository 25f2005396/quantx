"""What the significance filter turns away, whether its evidence matches the trade, and its false-alarm rate."""
import sys
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from quantx import data; from quantx.scanner import Scanner, SETUPS; from quantx.costs import DELIVERY
from quantx.validation import nw_tstat
slug = sys.argv[1]; p = data.load(slug); sc = Scanner(p); n, H = len(p.dates), 20; cash = .06 / 252
O, C, L, M = p.open.to_numpy(), p.close.ffill().to_numpy(), p.low.to_numpy(), p.close.to_numpy(); atr = sc.atr.to_numpy()
part = 5e5 / sc.adv.clip(lower=1); hs = .0002 * np.sqrt(1e9 / sc.adv.clip(lower=1)).clip(1, 10)
cost = (2 * (hs + .5 * sc.vol.fillna(.02) * np.sqrt(part)) + (.00115 + .001 + 2 * .0000317 * 1.18) + 15.34 / 5e5).to_numpy()
# the trade the desk would really make: buy next open, 2.5 ATR stop, else sell at the open 21 sessions after the signal
tr = np.full(O.shape, np.nan); stop = p.close.to_numpy() - 2.5 * atr; live = np.isfinite(stop[:n-H-1]) & np.isfinite(O[1:n-H]) & (O[1:n-H] > stop[:n-H-1]); done = ~live; ex = np.full((n-H-1, O.shape[1]), np.nan); days = np.full(ex.shape, H, float); ent = O[1:n-H]
for k in range(1, H + 1):
    lo, op = L[k:n-H-1+k], O[k:n-H-1+k]; hit = ~done & (lo <= stop[:n-H-1]); ex[hit] = np.fmin(op, stop[:n-H-1])[hit]; days[hit] = k; done |= hit
last = np.where(np.isfinite(O[H+1:n]), O[H+1:n], C[H+1:n]); ex[~done] = last[~done]; tr[:n-H-1] = np.where(live, ex / ent - 1 - days * cash, np.nan); tr -= cost
fwd = pd.DataFrame(C).shift(-H).to_numpy() / pd.DataFrame(O).shift(-1).to_numpy() - 1; inside = p.member.to_numpy(); u = np.where(inside, fwd, np.nan); exc = u - np.nanmean(np.where(np.isfinite(u).any(1, keepdims=True), u, 0), 1, keepdims=True) - cost
def blk(x):  # non-overlapping 20-session block averages
    x = pd.Series(x).iloc[:n-H-1]; b = x.groupby(np.arange(len(x)) // H).mean().dropna(); return b.mean() / b.std() * np.sqrt(len(b)), len(b)
print(f"\n== {slug}: net of costs; 'evidence' = excess over universe, 'trade' = actual long with stop, over cash")
for s, fr in sc.fired.items():
    f = fr.to_numpy() & np.isfinite(exc) & np.isfinite(tr); e, t = (np.array([x[i].mean() if i.any() else np.nan for x, i in zip(A, f)]) for A in (exc, tr)); med = float(np.nanmedian(cost[f])); ev = sc.events[s].iloc[:n-H].dropna() - med
    print(f"{s:14s} events {f.sum():6d} | evidence {np.nanmean(e):+.2%} code t(20 lags) {nw_tstat(ev, 20):5.2f}, 60 lags {nw_tstat(ev, 60):5.2f}, non-overlap {blk(e)[0]:5.2f} (n={blk(e)[1]}) | trade {np.nanmean(t):+.2%} t {blk(t)[0]:5.2f} | stopped out {np.mean(days[f[:n-H-1]] < H):.0%}")
# signals that were blocked only by weak significance: net edge > 0 and t < 2 on that day, at that day's cost
rows = []
for s, fr in sc.fired.items():
    f = fr.to_numpy()
    for i in range(300, n - H - 1):
        js = np.flatnonzero(f[i] & np.isfinite(exc[i]) & np.isfinite(tr[i]))
        if len(js): v = sc.evidence(s, i, float(np.median(cost[i, js]))); rows.append((i, s, len(js), v["net_edge"] or 0, v["t"] if v["t"] is not None else np.nan, exc[i, js].mean(), tr[i, js].mean()))
R = pd.DataFrame(rows, columns="i setup n edge t exc trade".split()); R["yr"] = p.dates[R.i].year
for lab, g in (("edge<=0 (refused before and after)", R[~(R.edge > 0)]), ("edge>0, t<2 (refused only by the new rule)", R[(R.edge > 0) & ~(R.t >= 2)]), ("t>=2 (allowed)", R[R.t >= 2])):
    if len(g) < 30: print(f"  {lab}: {len(g)} signal-days"); continue
    x = g.groupby("i")[["exc", "trade"]].mean().reindex(range(n)); print(f"  {lab}: {int(g.n.sum())} signals on {g.i.nunique()} days; later excess {x.exc.mean():+.2%} (t {blk(x.exc)[0]:.2f}), later trade result over cash {x.trade.mean():+.2%} (t {blk(x.trade)[0]:.2f}); by setup {g.groupby('setup').size().to_dict()}")
if slug == "nifty200":  # chance that a worthless setup passes at least once when it is re-tested every week
    g = np.random.default_rng(3); T = 2200; reps = 600; z = g.normal(size=(reps, T + H)).cumsum(1); y = (z[:, H:] - z[:, :-H]) / H; grid = range(300, T, 20)
    for Lg in (20, 60):
        ever = np.zeros(reps, bool)
        for m in grid:
            e = y[:, :m] - y[:, :m].mean(1, keepdims=True); v = (e**2).mean(1) + 2 * sum((1 - k/(Lg+1)) * (e[:, k:] * e[:, :-k]).sum(1) / m for k in range(1, Lg+1)); ever |= y[:, :m].mean(1) / np.sqrt(v / m) >= 2
        print(f"no-skill setup passes t>=2 at least once over about 8 years, {Lg} lags: {ever.mean():.0%} for one setup, {1-(1-ever.mean())**4:.0%} for any of four independent")

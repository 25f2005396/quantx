"""Rebuild each paper account from its fills alone. Databases are opened read-only."""
import sqlite3, sys, json
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from quantx import data; from quantx.backtest import simulate; from quantx.strategies import equal_weight
for name in ("paper_nifty200", "paper_nifty50"):
    p = data.load("nifty50" if "50" in name else "nifty200"); db = sqlite3.connect(f"file:{(ROOT/'data'/(name+'.db')).as_posix()}?mode=ro", uri=True)
    f = pd.read_sql("select * from fills order by id", db); q = pd.read_sql("select * from equity order by date", db); st = json.loads(db.execute("select json from state").fetchone()[0])
    cash, pos, basis, interest, worst, pnl, feegap, badpx = 1e7, {}, {}, 0.0, 0.0, 0.0, 0.0, 0; C = p.close.ffill()
    for k, r in q.iterrows():
        d = pd.Timestamp(r["date"])
        if k:
            i = cash * p.cash.loc[d]; cash += i; interest += i
            for x in f[f["date"] == r["date"]].itertuples():
                v = x.qty * x.price; fee = v * (.0000307 + 1e-6) * 1.18 + (v * .00115 if x.side == "BUY" else v * .001 + 15.34); feegap = max(feegap, abs(fee - x.fees))
                lo, hi = p.low[x.symbol].get(d), p.high[x.symbol].get(d); badpx += not (lo * .98 <= x.reference <= hi * 1.02)
                if x.side == "BUY": cash -= v + fee; pos[x.symbol] = pos.get(x.symbol, 0) + x.qty; basis[x.symbol] = basis.get(x.symbol, 0) + v + fee
                else:
                    s = x.qty / pos[x.symbol]; pnl += v - fee - basis[x.symbol] * s; cash += v - fee; basis[x.symbol] *= 1 - s; pos[x.symbol] -= x.qty
        val = sum(n * C[s].loc[d] for s, n in pos.items() if n); worst = max(worst, abs(cash + val - r["equity"]))
    un = val - sum(b for s, b in basis.items() if pos[s]); n = len(q) - 1; a, z = pd.Timestamp(q["date"].iloc[0]), pd.Timestamp(q["date"].iloc[-1]); i0 = p.dates.get_loc(a)
    print(f"\n{name}: {len(f)} fills, {n} sessions {a.date()} to {z.date()}\n  largest daily equity difference Rs {worst:.4f}; largest fee difference Rs {feegap:.4f}; fills outside the day's range {badpx}")
    print(f"  gain Rs {q.equity.iloc[-1]-1e7:,.0f} = interest {interest:,.0f} + realised {pnl:,.0f} (desk {f.pnl.dropna().astype(float).sum():,.0f}) + unrealised {un:,.0f}; residual {q.equity.iloc[-1]-1e7-interest-pnl-un:.4f}; interest-only {1e7*((1+p.cash.loc[a:z].iloc[1:]).prod()-1):,.0f}")
    extra = [x for x in q["date"] if pd.Timestamp(x) not in p.dates]; print("  account sessions missing from the trading calendar:", extra)
    b = simulate(p, equal_weight(p), start=i0).returns; m = p.returns.where(p.member).mean(axis=1).iloc[i0+1:]; ix = p.index["^NSEI" if "50" in name else "^CNX200"].iloc[i0:]
    e = q.set_index(pd.to_datetime(q["date"]))["equity"].pct_change().dropna(); e = e.reindex(m.index).fillna(0)
    print(f"  benchmarks: desk page basket (daily rebalanced, free) {(1+m).prod()-1:+.2%}; monthly basket after costs {(1+b).prod()-1:+.2%}; index price {ix.iloc[-1]/ix.iloc[0]-1:+.2%}, plus ~1.2% dividends; cash {(1+p.cash.loc[a:z].iloc[1:]).prod()-1:+.2%}; account {q.equity.iloc[-1]/1e7-1:+.2%}, beta {np.cov(e, m)[0,1]/m.var():.2f}, average invested {(q.invested/q.equity).mean():.0%}")

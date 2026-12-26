"""The pairs strategy on real futures contracts, against the share prices it has been tested on so far.

The published walk-forward run, unchanged, first as published and then with one thing made real at a time. The settings of
each period were chosen earlier, on share prices; nothing is chosen here. Reads data/, writes only caches.
    python audit/futures_pairs.py [nifty200|nifty50 ...]
"""
import os
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from match_engines import walk_forward  # noqa: E402
from quantx import research, universe  # noqa: E402
from quantx.backtest import ANN, stats  # noqa: E402
from quantx.data import load  # noqa: E402
from quantx.sim import futures, traded  # noqa: E402
from quantx.sim.account import Margin  # noqa: E402
from quantx.sim.charges import DELIVERY_THEN, FUTURES_THEN  # noqa: E402
from quantx.sim.compare import Weights, realistic_steps, standard_rules  # noqa: E402
from quantx.sim.engine import AtOpen, Config, Modelled, Realistic, simulate  # noqa: E402
from quantx.strategies import SPECS  # noqa: E402


def line(label, r, p, book=None, share=None):
    e = r.curve["equity"]
    years = len(r.returns) / ANN
    s = stats(r.returns, p.cash)
    row = {"run": label, "yearly": s["cagr"], "sharpe": s["sharpe"], "worst fall": float((e / e.cummax() - 1).min()), "fills": len(r.fills),
           "fees/yr": r.account.fees / years / e.mean(), "slippage/yr": sum(abs(f.qty) * abs(f.price - f.reference) for f in r.fills) / years / e.mean(),
           "margin calls": len(r.log.of("MARGIN_CALL")), "rejected": len(r.log.of("ORDER_REJECTED")), "end": e.iloc[-1]}
    if book:
        row |= {"rolls": len(book.rolled), "expired": len(r.log.of("EXPIRED")), "missed": Counter(m[2] for m in book.missed)}
    return row


def exposure(r, m, cash):
    """Net and gross holdings against equity at each close, and margin. Also works each day's result out again from nothing
    but the fills, settlement prices and cash rates, and returns the largest difference from the simulator, in rupees."""
    held, net, gross, used = {}, [], [], []
    fills = {}
    for f in r.fills:
        fills.setdefault(f.time[:10], []).append(f)
    paid, before, worst, prev = m["traded"].payout, None, 0.0, 1e7
    settle, split, rate = m["traded"].close.ffill(), m["traded"].split, m["margins"].ffill()
    for d in r.curve.index:
        earned = 0.0
        if before is not None:
            lodged = sum(abs(q * settle.at[before, s]) * rate.at[before, s] for s, q in held.items())
            earned = max(prev - lodged, 0) * cash[d]
        for s in list(held):
            old = settle.at[before, s] - paid.at[d, s]
            held[s] = round(held[s] * split.at[d, s])
            earned += held[s] * (settle.at[d, s] - old / split.at[d, s])
        for f in fills.get(str(d.date()), []):
            held[f.symbol] = held.get(f.symbol, 0) + f.qty
            earned += f.qty * (settle.at[d, f.symbol] - f.price) - f.fee
            if abs(held[f.symbol]) < 0.5:
                del held[f.symbol]
        v = {s: q * settle.at[d, s] for s, q in held.items()}
        eq = r.curve.at[d, "equity"]
        if before is not None:
            worst = max(worst, abs(eq - prev - earned))
        before, prev = d, eq
        net.append(sum(v.values()) / eq)
        gross.append(sum(map(abs, v.values())) / eq)
        used.append(sum(abs(x) * rate.at[d, s] for s, x in v.items()) / eq)
    return np.array(net), np.array(gross), np.array(used), worst


def signals(slug, bench, panel):
    """The walk-forward weights of the standard research code, on a panel with other members if given."""
    real = research.load
    research.load = lambda s: panel
    try:
        W, R = research._grid((slug, "pairs"))
        return walk_forward(slug, "pairs", W, R, bench)
    finally:
        research.load = real


def market_for(p, w, start, t):
    """The futures market these weights could have traded in, and the full set of realistic rules."""
    table = futures.load()
    con = futures.Contracts(table, p, list(p.symbols))
    paid = futures.adjusted_payouts(table, t)
    # Only contracts that could be picked while a share is wanted, or shortly after; the rest would never trade.
    near = (w.ffill().fillna(0) != 0).rolling(20, min_periods=1).max().iloc[start - 1:] > 0
    ids = sorted({got[0] for s in p.symbols for d in near.index[near[s]] if (got := con.pick(s, str(d.date())))})
    m = con.market(ids, paid)
    base = Config(capital=1e7, share_costs=DELIVERY_THEN, future_costs=FUTURES_THEN, margin=Margin(), keep=3, margin_earns=False, funding="in order", sized="close")
    common = dict(instruments=m["instruments"], traded=m["traded"], lots=m["lots"], margins=m["margins"], start=start)
    return con, m, paid, base, common


def job(x):
    slug, only_futures, bench = x
    p, spec = load(slug), SPECS["pairs"]
    t = traded.load(p)
    q = replace(p, member=p.member & futures.usable(futures.Contracts(futures.load(), p, list(p.symbols)), p)) if only_futures else p
    w, cfg, start = signals(slug, bench, q)
    r = simulate(p, Weights(w), start=start, **standard_rules(p, cfg))
    rows = [line("share prices, standard backtester's rules", r, p)]
    r = simulate(p, Weights(w), start=start, **realistic_steps(p, cfg, t)[-1][1])
    rows.append(line("share prices, realistic fills", r, p))

    con, m, paid, base, common = market_for(p, w, start, t)
    free = replace(base, share_costs=spec.costs.scaled(0), future_costs=spec.costs.scaled(0), margin_earns=True)
    fair = Realistic(m["panel"], m["traded"], spec.costs, lots=m["lots"])
    for label, conf, fills in [("futures: contracts, lots, rolls; no costs", free, AtOpen(0.0)), ("+ charges of the day", replace(base, margin_earns=True), AtOpen(0.0)),
                                     ("+ margin earns no interest", base, AtOpen(0.0)), ("+ spread, volume limit (all of it)", base, fair),
                                     ("(all of it, Rs 10 crore)", replace(base, capital=1e8), fair), ("(all of it, one session later)", replace(base, delay=2), fair)]:
        book = futures.Book(w, con)
        r = simulate(m["panel"], book, conf, fills=fills, **common)
        rows.append(line(label, r, p, book))
        if label.startswith("+ spread"):
            exp, main = exposure(r, m, p.cash), r
    meant = w.ffill().iloc[start:].fillna(0)
    ended = [(str(e.time)[:10], e.data["symbol"], int(e.data["qty"])) for e in main.log.of("EXPIRED")]
    return slug, only_futures, rows, exp, main.returns, p.cash, (meant.sum(axis=1).abs(), meant.abs().sum(axis=1)), ended, int((paid > 0).sum().sum())


if __name__ == "__main__":
    slugs = sys.argv[1:] or list(universe.UNIVERSES)
    futures.load()
    with ProcessPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
        bench = dict(zip(slugs, (b[0] for b in pool.map(research._benchmarks, slugs))))
        for slug, only, rows, (net, gross, used, gap), ret, cash, meant, ended, paid in pool.map(job, [(u, k, bench[u]) for u in slugs for k in (False, True)]):
            print(f"\n{slug} pairs, {'formed only from shares with a usable future at the time' if only else 'as published'}, {ret.index[0].date()} to {ret.index[-1].date()}")
            f = pd.DataFrame(rows).set_index("run")
            for c in ("yearly", "worst fall", "fees/yr", "slippage/yr"):
                f[c] = f[c].map("{:.2%}".format)
            print(f.drop(columns="missed").round(2).to_string())
            for x in rows[2:]:
                print("  not taken:", x["run"], dict(x["missed"]))
            print(f"  all of it: gross holdings {gross.mean():.0%} of equity on average, {gross.max():.0%} at most; long minus short {np.abs(net).mean():.0%} on average, {np.abs(net).max():.0%} at most; margin {used.mean():.0%}, {used.max():.0%} at most")
            print(f"  the strategy asked for {meant[1].mean():.0%} gross on average and {meant[0].mean():.0%} long minus short; ran to expiry: {ended}; large payouts adjusted for: {paid}")
            print(f"  worked out again from the fills alone, the largest difference in any day's result is Rs {gap:.4f}")
            print(f"  cash alone earned {stats(cash.reindex(ret.index))['cagr']:.2%} a year; excess over cash {(ret - cash.reindex(ret.index)).mean() * ANN:.2%}")

"""What one simulated run shows: performance, trades, exposure, costs, and where the profit came from.

Everything here reads a finished `Run` and changes nothing. Definitions:
  trade         one holding from its first purchase (or short sale) until nothing is left, topped up or trimmed in between.
                Its profit includes payouts and all fees. Slippage is already in the prices
  exposure      value of everything held, long and short added together, over equity
  utilisation   the part of equity that is tied up: 1 minus the cash that is free to spend
  turnover      value bought and sold a year, over average equity. Both sides count
"""
from __future__ import annotations

from collections import Counter, defaultdict

import numpy as np
import pandas as pd

from ..risk import ANN, stats
from ..validation import market_adjusted
from .engine import Run

FEW = 60              # sessions below which a yearly figure for a market condition is not given
MATERIAL = 0.01       # costs that take more than this a year are called material


def trades(run: Run) -> tuple[list[dict], list[dict]]:
    """Finished trades in the order they ended, and those still open when the run ended."""
    live, done, held = {}, [], defaultdict(int)

    def close(s, when, how):
        t = live.pop(s)
        t["profit"] = t["gain"] + t["payouts"] - t["fees"]
        done.append(t | {"closed": when, "ended": how, "return": t["profit"] / t["spent"]})
    for e in run.log.of("FILL", "PAYOUT", "SPLIT"):
        s, when = e.data["symbol"], e.time.isoformat()
        if e.kind == "PAYOUT":
            if s in live:
                live[s]["payouts"] += e.data["amount"]
            continue
        if e.kind == "SPLIT":
            held[s] = e.data["held"]
            if s in live and not held[s]:
                close(s, when, "split away")
            continue
        qty, before, d = e.data["qty"], held[s], e.data
        held[s] = after = before + qty
        turned = before * after < 0
        part = abs(before / qty) if turned else 1.0       # of the fee, when one fill both ends a trade and starts another
        if s in live:
            live[s]["fees"] += d["fee"] * part
            live[s]["gain"] += d["realised"]
            if before * qty > 0:
                live[s]["spent"] += abs(qty) * d["price"]
                live[s]["bought"] += abs(qty)
            if after == 0 or turned:
                o = d["order"]
                by = "" if o < 0 else run.orders[o].reason if run.orders[o].by != "strategy" else "strategy"
                close(s, when, by or "stopped trading or expired")
        if after and s not in live:
            live[s] = {"symbol": s, "side": "long" if after > 0 else "short", "opened": when, "bought": abs(after), "spent": abs(after) * d["price"],
                       "gain": 0.0, "fees": d["fee"] * (1 - part if turned else 1.0), "payouts": 0.0}
    for s, t in live.items():
        x = run.account.positions[s]
        t |= {"value": x.value, "profit": t["gain"] + t["payouts"] - t["fees"] + x.unrealised}
    return done, list(live.values())


def slippage(run: Run) -> float:
    """Rupees lost between the quoted price and the price got."""
    return float(sum(abs(f.qty) * abs(f.price - f.reference) for f in run.fills))


def metrics(run: Run, cash: pd.Series, done: list[dict] | None = None) -> dict:
    r, c = run.returns, run.curve
    done = trades(run)[0] if done is None else done
    e, years = c["equity"], len(r) / ANN
    traded = float(sum(abs(f.qty) * f.price for f in run.fills if f.order >= 0))
    slip, fees = slippage(run), run.account.fees
    won, lost = [t for t in done if t["profit"] > 0], [t for t in done if t["profit"] < 0]
    gained, dropped = sum(t["profit"] for t in won), -sum(t["profit"] for t in lost)
    share, free = c["gross"] / e, (c["available"] / e).clip(0, 1)
    mean = lambda x, k: float(np.mean([t[k] for t in x])) if x else None
    return stats(r, cash) | {
        "total": float(e.iloc[-1] / e.iloc[0] - 1), "end": float(e.iloc[-1]), "years": years,
        "trades": len(done), "win_rate": len(won) / len(done) if done else None, "profit_factor": gained / dropped if dropped else None,
        "average_win": mean(won, "profit"), "average_loss": mean(lost, "profit"), "average_win_return": mean(won, "return"), "average_loss_return": mean(lost, "return"),
        "fills": sum(f.order >= 0 for f in run.fills), "traded": traded, "turnover": traded / e.mean() / years,
        "fees": fees, "slippage": slip, "cost_a_year": (fees + slip) / e.mean() / years, "slippage_rate": slip / traded if traded else 0.0,
        "interest": run.account.interest, "exposure": float(share.mean()), "most_exposure": float(share.max()), "net_exposure": float((c["net"] / e).mean()),
        "utilisation": float(1 - free.mean()), "most_utilisation": float(1 - free.min()), "time_invested": float((c["gross"] > 0).mean())}


def calendar(r: pd.Series) -> list[dict]:
    """Return of each month and year. The first and last may be part of one."""
    months = (1 + r).groupby([r.index.year, r.index.month]).prod() - 1
    years = (1 + r).groupby(r.index.year).prod() - 1
    return [{"year": int(y), "months": [float(months[y, m]) if (y, m) in months.index else None for m in range(1, 13)], "total": float(x)} for y, x in years.items()]


def by_condition(r: pd.Series, market: pd.Series, when: pd.DataFrame) -> list[dict]:
    """Average yearly return in each market condition, as known at the close before. The conditions overlap."""
    out = []
    for name in when:
        on = when[name].reindex(r.index).to_numpy(bool)
        n = int(on.sum())
        yearly = lambda x: float(x[on].mean() * ANN) if n >= FEW else None
        out.append({"condition": name, "sessions": n, "strategy": yearly(r), "market": yearly(market)})
    return out


def sources(r: pd.Series, free: pd.Series, market: pd.Series, cash: pd.Series) -> dict:
    """The average yearly return in four parts that add up to it: what cash paid, what moving with the market added, what
    the choice of shares added before costs, and costs. `free` is the same run without any costs."""
    cash = cash.reindex(r.index)
    over, basket = r - cash, market.reindex(r.index) - cash
    if not over.std() > 0:
        return {"total": float(r.mean() * ANN), "cash": float(cash.mean() * ANN), "market": 0.0, "choice": 0.0, "costs": 0.0, "beta": 0.0, "alpha": 0.0, "alpha_t": None}
    fit = market_adjusted(over, basket)
    costs = float((free.reindex(r.index) - r).mean() * ANN)
    return {"total": float(r.mean() * ANN), "cash": float(cash.mean() * ANN), "market": fit["beta"] * float(basket.mean() * ANN),
            "choice": fit["alpha"] + costs, "costs": -costs, **fit}


def by_share(run: Run, share=lambda s: s) -> tuple[dict[str, float], dict[str, float]]:
    """Profit in rupees from each share, and from everything that belongs to none. Together: closing less opening equity."""
    out, a = defaultdict(float), run.account
    for f in run.fills:
        out[share(f.symbol)] += f.realised - f.fee
    for e in run.log.of("PAYOUT"):
        out[share(e.data["symbol"])] += e.data["amount"]
    for s, x in a.positions.items():
        out[share(s)] += x.unrealised
    return dict(out), {"interest on cash": a.interest, "borrowed shares": -a.borrowing, "fractions left by splits": a.realised - sum(f.realised for f in run.fills)}


def order_rows(run: Run, share=lambda s: s) -> list[dict]:
    """Every order with what happened to it, step by step."""
    steps, check = defaultdict(list), None
    for e in run.log.events:
        if e.kind == "RISK_CHECK":
            check = e
        elif "order" in e.data:
            n = e.data["order"]
            if e.kind == "ORDER_CREATED" and check:
                steps[n].append([check.time.isoformat(), "RISK_CHECK", {"passed": check.data["passed"], "reason": check.data["reason"]}])
            if n >= 0:
                steps[n].append([e.time.isoformat(), e.kind, {k: v for k, v in e.data.items() if k not in ("order", "symbol", "time") and v not in (None, "")}])
    out = []
    for o in run.orders:
        paid = sum(abs(f.qty) for f in o.fills)
        out.append({"id": o.id, "symbol": o.symbol, "share": share(o.symbol), "qty": o.qty, "filled": o.filled, "price": o.price,
                    "quoted": sum(abs(f.qty) * f.reference for f in o.fills) / paid if paid else None, "fees": sum(f.fee for f in o.fills),
                    "profit": sum(f.realised for f in o.fills), "status": o.status, "note": o.note, "by": o.by, "reason": o.reason, "decided": o.decided,
                    "traded": o.fills[0].time if o.fills else None, "limit": o.limit, "stop": o.stop, "steps": steps[o.id]})
    return out


def endings(run: Run) -> list[dict]:
    """Orders that did not complete, counted by what stopped them."""
    n = Counter((o.status, o.note, o.by) for o in run.orders if o.status != "filled")
    return [{"status": s, "reason": why, "by": by, "orders": k} for (s, why, by), k in sorted(n.items(), key=lambda x: (-x[1], x[0]))]

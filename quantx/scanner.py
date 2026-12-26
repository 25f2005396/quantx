"""Opportunity scanner: finds setups and scores each one on its own measured history.

A score is a research priority from 0 to 100, never a probability of profit:
  evidence  0-50  how surely the setup has made money after costs, as the desk trades it (MIN_T is full marks)
  strength  0-30  how extreme today's signal is
  liquidity 0-20  cost of trading the stock relative to its volatility
A setup without a positive edge over both cash and the universe is capped at 25, however strong it looks.

Evidence replays the trade the paper desk makes: buy at the next open, leave at the stop or at the open after
HORIZON sessions, and compare with cash. That alone would credit a setup for a rising market, so the setup must
also have beaten the average stock. The score reported is the weaker of the two tests.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .costs import DELIVERY
from .data import Panel
from .market import regime
from .risk import ANN
from .validation import block_score

HORIZON = 20
STOP_ATR = 2.5    # stop distance below the signal's close, in average true ranges
BLOCK = 63        # sessions per block: three times the longest trade
# Score needed to trade. Set from noise alone (audit/threshold.py): the chance that any of four worthless setups
# ever passes in 20 years of re-testing is 5%. A single look would need only 2.
MIN_T = 3.2
TICKET = 5e5  # rupees, for cost estimates
SETUPS = {
    "momentum": "12-month return excluding the latest month is in the top fifth, price above its 200-day average",
    "breakout": "close above the prior 55-day high",
    "reversal": "5-day return more than 2 sigma below the universe, price above its 200-day average",
    "volume_thrust": "volume over 2.5x its 20-day average with a gain above 2%",
}


class Scanner:
    def __init__(self, p: Panel):
        self.p = p
        self.regime = regime(p)
        c, r, inside = p.close, p.returns, p.member
        self.returns = r   # computed once: the committee needs it for every opportunity
        self.vol = r.rolling(20).std()
        self.vol60 = r.rolling(60).std()
        self.adv = p.turnover.rolling(20).mean()
        prev = c.shift(1)
        tr = np.maximum(p.high - p.low, np.maximum((p.high - prev).abs(), (p.low - prev).abs()))
        self.atr = tr.rolling(14).mean()
        self.sma50, self.sma200 = c.rolling(50).mean(), c.rolling(200).mean()
        gain, loss = r.clip(lower=0).ewm(alpha=1 / 14).mean(), (-r.clip(upper=0)).ewm(alpha=1 / 14).mean()
        self.rsi = 100 - 100 / (1 + gain / loss)
        up = c > self.sma200
        mom = (c.shift(21) / c.shift(252) - 1).where(inside).rank(axis=1, pct=True)
        r5 = (c / c.shift(5) - 1).where(inside)
        z5 = r5.sub(r5.mean(axis=1), axis=0) / (self.vol60 * np.sqrt(5))
        vr = p.volume / p.volume.rolling(20).mean().shift(1)
        high = p.high.rolling(55).max().shift(1)
        self.fired = {"momentum": (mom > 0.8) & up, "breakout": c > high,
                      "reversal": (z5 < -2) & up, "volume_thrust": (vr > 2.5) & (r > 0.02)}
        self.fired = {k: f & inside for k, f in self.fired.items()}
        self.strength = {"momentum": (mom - 0.8) / 0.2, "breakout": (c / high - 1) / (2 * self.vol),
                         "reversal": (-z5 - 2) / 2, "volume_thrust": (vr - 2.5) / 5}
        # Enter at the next open, leave at the close HORIZON sessions after the signal, versus the universe.
        # A stock that stops trading meanwhile is valued at its last price, so failures stay in the record.
        fwd = (c.ffill().shift(-HORIZON) / p.open.shift(-1) - 1).where(inside)
        excess = fwd.sub(fwd.mean(axis=1), axis=0)
        self.events = {k: excess.where(f).mean(axis=1) for k, f in self.fired.items()}  # one value per date
        self.stop = c - STOP_ATR * self.atr
        self.trades = self._trades()
        self.results = {k: self.trades.where(f).mean(axis=1) for k, f in self.fired.items()}
        self.counts = {k: (f & self.trades.notna()).sum(axis=1).cumsum() for k, f in self.fired.items()}

    def _trades(self) -> pd.DataFrame:
        """For every stock and signal day, the desk's return over cash before costs. NaN if it would not have
        bought: no trade next morning, or an open already below the stop."""
        p, n, H = self.p, len(self.p.dates), HORIZON
        out = np.full(p.close.shape, np.nan)
        m = n - H - 1   # the last signals whose exit is known
        if m <= 0:
            return pd.DataFrame(out, p.dates, p.symbols)
        O, L, C, stop = p.open.to_numpy(float), p.low.to_numpy(float), p.close.ffill().to_numpy(float), self.stop.to_numpy(float)[:m]
        paid = np.cumsum(p.cash.to_numpy(float))
        buy = O[1:m + 1]
        live = np.isfinite(buy) & np.isfinite(stop) & (buy > stop)
        sell, day, done = np.full(buy.shape, np.nan), np.full(buy.shape, H + 1), ~live
        for k in range(1, H + 1):
            hit = ~done & (L[k:k + m] <= stop)
            sell[hit] = np.fmin(O[k:k + m], stop)[hit]   # a gap through the stop fills at the open
            day[hit] = k
            done |= hit
        last = np.where(np.isfinite(O[H + 1:]), O[H + 1:], C[H + 1:])
        sell[~done] = last[~done]
        at = np.arange(m)[:, None]
        out[:m] = np.where(live, sell / buy - 1 - (paid[at + day] - paid[at + 1]), np.nan)
        return pd.DataFrame(out, p.dates, p.symbols)

    def evidence(self, setup: str, t: int, cost: float) -> dict:
        """Past performance knowable at the close of row t: outcomes completed by then only."""
        last = max(t - HORIZON - 1, -1)   # a trade signalled then was sold at this morning's open
        trade, versus = (x[setup].to_numpy()[:last + 1] - cost for x in (self.results, self.events))
        n = int(np.isfinite(trade).sum())
        scores = (block_score(trade, BLOCK), block_score(versus, BLOCK))
        if n < 60 or not np.isfinite(scores).all():
            return {"n": n, "events": 0, "edge": None, "net_edge": None, "vs_universe": None, "t": None, "hit_rate": None}
        net = float(np.nanmean(trade))
        return {"n": n, "events": int(self.counts[setup].iloc[last]), "edge": net + cost, "net_edge": net,
                "vs_universe": float(np.nanmean(versus)), "t": min(scores), "hit_rate": float((trade[np.isfinite(trade)] > 0).mean())}

    def cost(self, s: str, t: int) -> float:
        return DELIVERY.round_trip(TICKET, self.adv[s].iloc[t], self.vol[s].iloc[t])

    def typical_cost(self, t: int) -> float:
        """Median round-trip cost of the members. One without a price that day has no cost, and is left out."""
        return float(np.nanmedian([self.cost(s, t) for s in self.p.symbols if self.p.member[s].iloc[t]]))

    def scan(self, t: int = -1) -> list[dict]:
        t = range(len(self.p.dates))[t]
        out = []
        for setup, fired in self.fired.items():
            for s in fired.columns[fired.iloc[t]]:
                px, stop, cost = self.p.close[s].iloc[t], self.stop[s].iloc[t], self.cost(s, t)
                ev = self.evidence(setup, t, cost)
                strength = float(np.clip(self.strength[setup][s].iloc[t], 0, 1))
                parts = {"evidence": 50 * float(np.clip((ev["t"] or 0) / MIN_T, 0, 1)), "strength": 30 * strength,
                         "liquidity": 20 * float(np.clip(1 - cost / (self.vol[s].iloc[t] * np.sqrt(HORIZON)), 0, 1))}
                score = sum(parts.values())
                if not min(ev["net_edge"] or 0, ev["vs_universe"] or 0) > 0:
                    score = min(score, 25.0)
                out.append({"symbol": s, "setup": setup, "sector": self.p.sector[s], "score": score, "parts": parts,
                            "close": px, "stop": stop, "downside": stop / px - 1,
                            "one_sigma": float(self.vol[s].iloc[t] * np.sqrt(HORIZON)),
                            "cost": cost, "evidence": ev, "why": SETUPS[setup]})
        return sorted(out, key=lambda x: -x["score"])

    def avoid(self, t: int = -1) -> list[dict]:
        t = range(len(self.p.dates))[t]
        live = [s for s in self.p.symbols if self.p.member[s].iloc[t]]
        v = self.vol60[live].iloc[t]
        out = []
        for s in live:
            why = []
            if v[s] > v.quantile(0.9):
                why.append(f"volatility {v[s] * np.sqrt(ANN):.0%} a year, top tenth of the universe")
            if self.p.close[s].iloc[t] < 0.85 * self.sma200[s].iloc[t]:
                why.append(f"{self.p.close[s].iloc[t] / self.sma200[s].iloc[t] - 1:.0%} from its 200-day average")
            if self.p.close[s].iloc[:t + 1].count() < 252:
                why.append("under one year of history")
            if why:
                out.append({"symbol": s, "reasons": why})
        return out

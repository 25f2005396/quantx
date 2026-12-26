"""Market state: regime, breadth, sectors, anomalies. Every series here is causal."""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd

from .data import INDICES, Panel
from .risk import ANN


def regime(p: Panel) -> pd.DataFrame:
    """Rule-based label from index trend, realised volatility and breadth."""
    c = p.index["^NSEI"]
    sma = c.rolling(200).mean()
    vol = c.pct_change().rolling(20).std() * np.sqrt(ANN)
    vol_pct = vol.rolling(504, min_periods=252).rank(pct=True)
    seen = p.close.rolling(200).mean()
    breadth = ((p.close > seen) & p.member).sum(axis=1) / (seen.notna() & p.member).sum(axis=1).replace(0, np.nan)
    trend = c / sma - 1
    label = np.select([sma.isna() | vol_pct.isna(), vol_pct > 0.9, (trend > 0.02) & (breadth > 0.5),
                       (trend < -0.02) & (breadth < 0.5)], ["unknown", "volatile", "bull", "bear"], "sideways")
    return pd.DataFrame({"label": label, "trend": trend, "vol": vol, "vol_pct": vol_pct, "breadth": breadth}, p.dates)


def year_before(x: pd.Series | pd.DataFrame, when: pd.Timestamp):
    """The last close on or before the same date a year earlier, or nothing if there is none within a week of it.
    Every "year" shown on a page is measured from here, so two pages cannot disagree about one index."""
    day = when - pd.DateOffset(years=1)
    x = x.loc[day - pd.Timedelta(days=7):day].ffill()
    return x.iloc[-1] if len(x) else np.nan


def _index_row(name: str, s: pd.Series, t: int) -> dict:
    """Quote an index on its own last real bar: a carried-forward close is not a 0.00% day."""
    s = s.iloc[:t + 1]
    s = s[s != s.shift()]
    chg = lambda k: s.iloc[-1] / s.iloc[-1 - k] - 1 if len(s) > k else None
    return {"name": name, "date": str(s.index[-1].date()), "last": s.iloc[-1], "day": chg(1), "month": chg(21), "year": s.iloc[-1] / year_before(s, s.index[-1]) - 1}


def overview(p: Panel, reg: pd.DataFrame, index: str = "^NSEI", t: int = -1) -> dict:
    t = range(len(p.dates))[t]
    live = [s for s in p.symbols if p.member[s].iloc[t]]
    p = replace(p, **{f: getattr(p, f)[live] for f in ("open", "high", "low", "close", "volume", "turnover", "member")}, sector=p.sector[live])
    r = p.returns.iloc[t]
    z = r / p.returns.rolling(60).std().shift(1).iloc[t]
    vr = p.volume.iloc[t] / p.volume.rolling(20).mean().shift(1).iloc[t]
    chg = lambda s, k: (s.iloc[t] / s.iloc[t - k] - 1)
    ret = {k: chg(p.close, k) for k in (1, 5, 21)} | {"year": p.close.iloc[t] / year_before(p.close, p.dates[t]) - 1}
    sect = pd.DataFrame(ret).groupby(p.sector).mean()
    movers = [{"symbol": s, "sector": p.sector[s], "close": p.close[s].iloc[t], "ret": r[s], "z": z[s], "volume_ratio": vr[s],
               "month": ret[21][s], "year": ret["year"][s]} for s in r.sort_values(ascending=False).index]
    row = reg.iloc[t]
    span = slice(max(0, t - 503), t + 1)
    idx = p.index[index].iloc[span]
    return {
        "date": str(p.dates[t].date()), "regime": row.to_dict(),
        "indices": [_index_row(INDICES[k], s, t) for k, s in p.index.items()],
        "breadth": {"advancing": int((r > 0).sum()), "declining": int((r < 0).sum()),
                    "highs_52w": int((p.close.iloc[t] >= p.close.rolling(252).max().iloc[t]).sum()),
                    "lows_52w": int((p.close.iloc[t] <= p.close.rolling(252).min().iloc[t]).sum())},
        "sectors": [{"sector": s, "day": v[1], "week": v[5], "month": v[21], "year": v["year"]} for s, v in sect.iterrows()],
        "stocks": movers,
        "anomalies": [m for m in movers if abs(m["z"]) > 3 or m["volume_ratio"] > 2.5],
        "chart": {"dates": [str(d.date()) for d in idx.index], "index": idx.tolist(),
                  "sma200": p.index[index].rolling(200).mean().iloc[span].tolist(),
                  "breadth": reg["breadth"].iloc[span].tolist(), "regime": reg["label"].iloc[span].tolist()}}

"""When a day's range reached both a stop and a target, which came first? The simulator, which sees daily bars, says the
stop. Hourly bars can tell. Buys every NIFTY 50 share at every open of the last two years, with a stop and a target the
same distance away. Reads the hourly files the intraday page already downloaded; writes nothing.
    python audit/stop_first.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quantx import DATA  # noqa: E402
from quantx.data import load  # noqa: E402
from quantx.intel.intraday import parse  # noqa: E402

p = load("nifty50")
before = p.close.shift()
wide = np.maximum(p.high, before) - np.minimum(p.low, before)
atr = (wide / before).rolling(14).mean().shift()          # a fraction of price, known before the day
key = {s.replace("&", "_").replace("-", "_"): s for s in p.symbols}
days = []
for f in sorted((DATA / "intel").glob("bars_*_NS_*")):
    s = key.get(f.name[5:].rsplit("_NS_", 1)[0])
    if s:
        raw = json.loads(f.read_text())
        b = parse(type("Fetched", (), {"text": f.read_text(), "json": lambda self=None, raw=raw: raw, "content": f.read_bytes(), "body": f.read_text()})())
        for d, x in b.groupby(b.index.tz_localize(None).normalize() if b.index.tz else b.index.normalize()):
            if d in p.dates and len(x) >= 6 and np.isfinite(atr.at[d, s]):
                days.append((x["open"].iloc[0], x["high"].to_numpy(), x["low"].to_numpy(), atr.at[d, s]))
print(f"{len(days):,} share-days")
for k in (0.25, 0.5, 0.75, 1.0):
    n = {"stop": 0, "target": 0, "same hour": 0}
    given_up = 0.0
    for o, h, l, a in days:
        up, down = h > o * (1 + k * a), l <= o * (1 - k * a)
        if up.any() and down.any():
            i, j = up.argmax(), down.argmax()
            what = "same hour" if i == j else "target" if i < j else "stop"
            n[what] += 1
            given_up += (2 * k * a) if what == "target" else 0
    both = sum(n.values())
    known = max(n["stop"] + n["target"], 1)
    print(f"{k:4.2f} of a usual day's range: both reached on {both:6,} days ({both / len(days):5.1%}). Where the hour tells, stop first {n['stop'] / known:.0%}, "
          f"target first {n['target'] / known:.0%}; same hour {n['same hour'] / max(both, 1):.0%}. Understates the average trade by about {given_up / len(days):.3%}")

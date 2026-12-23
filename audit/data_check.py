"""Membership against NSE's files, and corporate-action adjustments against raw NSE closes."""
import json, sys, collections
from fractions import Fraction
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from quantx import data, universe, nse_archive as na
p = data.load("nifty200"); q = data.load("nifty50")
off = json.loads((ROOT / "tests/nifty200_official.json").read_text()); print("official file keys", list(off)[:3], len(off))
c = p.member.sum(axis=1); print("NIFTY 200 member count", c.value_counts().to_dict(), "| NIFTY 50", q.member.sum(axis=1).value_counts().to_dict())
print("NIFTY 50 always inside NIFTY 200:", bool((q.member <= p.member.reindex(columns=q.symbols, fill_value=False)).all().all()))
ch = p.member.astype(int).diff().iloc[1:]; print("joins", int((ch == 1).sum().sum()), "leaves", int((ch == -1).sum().sum()))
arch = na.series(p.symbols); raw = p.turnover / p.volume; bad = []; acts = collections.Counter(); hist = []
for s in p.symbols:
    o = arch.get(s)
    if o is None: bad.append((s, "no official series")); continue
    o = o["close"].reindex(p.dates); v = raw[s]; k = (o.pct_change(fill_method=None) + 1) / (v.pct_change(fill_method=None) + 1)
    for d, f in k[(k - 1).abs() > 0.03].items():
        x = Fraction(f).limit_denominator(12); clean = abs(f / float(x) - 1) < 0.012 if x else False
        acts["simple ratio (split or bonus)" if clean else "other"] += 1
        if not clean and p.member[s].loc[d]: hist.append((s, str(d.date()), round(f, 3), f"vendor {v.pct_change(fill_method=None).loc[d]:+.1%}", f"adjusted {p.returns[s].loc[d]:+.1%}"))
print("price-scale changes versus NSE:", dict(acts)); print("non-simple while a member:"); [print("  ", h) for h in hist]
# archive-only names: any raw jump the size of a split, still unadjusted?
r = p.returns.where(p.member); o = p.open / p.close.shift(1) - 1
big = [(s, str(d.date()), f"{x:+.0%}", f"open {o[s].loc[d]:+.0%}") for s in p.symbols for d, x in r[s][r[s].abs() > .25].items()]
print("member moves above 25%:", len(big)); [print("  ", b, "ARCHIVE" if b[0] in universe.ARCHIVE_ONLY else "") for b in big]
sh = p.member[[s for s in p.symbols if s in universe.ARCHIVE_ONLY]].sum(axis=1) / c; print(f"archive-only (no dividends) share of basket: mean {sh.mean():.1%}, out of sample {sh.loc['2021-01-22':].mean():.1%}")
print("unknown sector:", int(p.sector.isna().sum()), "| members with no price:", int((p.member & p.close.isna()).sum().sum()))

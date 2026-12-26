"""Checks the downloaded futures files against themselves, NSE's share prices and the exchange's own rules.

    python -m audit.futures_data              prints every check; nothing is changed
    python -m audit.futures_data --overlap    also fetches the two sessions NSE published in both formats, to compare them
"""
from __future__ import annotations

import hashlib
import json
import sys

import httpx
import numpy as np
import pandas as pd

from quantx import nse_futures
from quantx.data import load
from quantx.sim import futures, traded

pct = lambda x: f"{100 * float(np.mean(x)):.2f}%"


def show(title: str, x: pd.DataFrame | pd.Series, n: int = 12) -> None:
    if len(x):
        print(f"    {title} ({len(x)}):")
        print("      " + x.head(n).to_string().replace("\n", "\n      "))


def files(p) -> None:
    book = json.loads((nse_futures.DIR / "manifest.json").read_text())
    have = {f.name[:10]: f for f in (nse_futures.DIR / "daily").glob("*.csv.gz")}
    days = [str(d.date()) for d in p.dates]
    print("1. Files")
    print(f"  sessions {len(days)}, files {len(have)}, missing {[d for d in days if d not in have]}, not a session {[d for d in have if d not in set(days)]}")
    changed = [d for d, f in have.items() if book.get(d, {}).get("kept_sha256") != hashlib.sha256(f.read_bytes()).hexdigest()]
    print(f"  files that no longer match the record made at download: {changed}")
    print(f"  downloaded {sum(x.get('bytes', 0) for x in book.values()) / 1e9:.2f} GB, kept {sum(f.stat().st_size for f in have.values()) / 1e6:.0f} MB; "
          f"rows published {sum(x.get('rows', 0) for x in book.values()):,}, futures {sum(x.get('futures', 0) for x in book.values()):,}")


def main() -> None:
    p = load("nifty200")
    files(p)
    raw = futures.read()
    t = futures.load()
    assert len(t) == len(raw)
    s = t[t["kind"] == "stock"]
    print("\n2. Rows")
    print(f"  {len(t):,} rows: {len(s):,} stock futures on {s['share'].nunique()} shares, {len(t) - len(s):,} index futures; {t['id'].nunique():,} contracts")
    print(f"  duplicates {int(raw.duplicated(['symbol', 'expiry', 'date']).sum())}, twice in one contract {int(t.duplicated(['id', 'date']).sum())}, "
          f"empty cells {int(raw[['open', 'high', 'low', 'close', 'settle', 'contracts', 'value', 'oi', 'oi_change']].isna().sum().sum())}")
    q = s[s["quoted"]]
    print(f"  stock rows quoted {pct(s['quoted'])}, no trades at all {pct(s['contracts'] == 0)}, trades but no quoted price {pct((s['contracts'] > 0) & ~s['quoted'])}")
    show("open outside the day's range", q[(q["open"] > q["high"]) | (q["open"] < q["low"])][["date", "id", "open", "high", "low"]])
    outside = q[(q["close"] > q["high"] + 1e-9) | (q["close"] < q["low"] - 1e-9)]
    print(f"  close outside the day's range on {len(outside)} rows ({pct((q['close'] > q['high'] + 1e-9) | (q['close'] < q['low'] - 1e-9))}); the close is not used")
    show("no settlement price", s[~(s["settle"] > 0)][["date", "id", "close", "contracts"]])

    print("\n3. Expiry")
    c = s.groupby("id").agg(share=("share", "first"), last_day=("last_day", "first"), first=("date", "min"), end=("date", "max"), rows=("date", "size"))
    done = c[c["last_day"] <= str(p.dates[-1].date())]
    early = done[done["end"] < done["last_day"]]
    print(f"  {len(done):,} contracts have expired; the last row is on the last day for {pct(done['end'] == done['last_day'])}")
    show("withdrawn before their last day, by share", early.groupby("share")["end"].agg(["min", "count"]), 40)
    order = {d: i for i, d in enumerate(sorted(t["date"].unique()))}
    gaps = c[(c["end"].map(order) - c["first"].map(order) + 1) != c["rows"]]
    show("missing sessions inside a contract's life", gaps)
    e = pd.to_datetime(pd.Series(sorted(done["last_day"].unique())))
    e = e[e >= p.dates[0]]
    print("  weekday of expiry by year:", pd.crosstab(e.dt.year, e.dt.day_name()).to_dict("index"))
    odd = [f"{x.date()} {x:%a}" for x in e if x.day_name() not in ("Thursday", "Tuesday")]
    print(f"  on another day than Thursday or Tuesday: {odd}")
    for x in e:
        usual = "Tuesday" if x >= pd.Timestamp("2025-09-01") else "Thursday"
        month = pd.date_range(x.replace(day=1), x + pd.offsets.MonthEnd(0))
        last = [d for d in month if d.day_name() == usual][-1]
        want = p.dates[p.dates <= last][-1]                      # the session before, if that day is a holiday
        if x != want:
            print(f"    {x.date()}: the rule gives {want.date()}")
    print(f"  expiry days that were not sessions: {[str(x.date()) for x in e if x not in p.dates]}")
    relabelled = s[s["expiry"] != s["last_day"]]
    print(f"  contracts whose expiry day NSE changed while listed: {relabelled['id'].nunique()}")
    show("changes", relabelled.groupby(["expiry", "last_day"])["id"].nunique())
    n = s.groupby(["share", "date"]).size()
    print("  contracts listed per share and day:", n.value_counts(normalize=True).round(4).to_dict())

    print("\n4. Against NSE's share prices (NIFTY 200 members, past and present)")
    tr = traded.load(p)
    cash = tr.close.stack().rename("cash")
    cash.index = [cash.index.get_level_values(1), cash.index.get_level_values(0).strftime("%Y-%m-%d")]
    j = s[s["share"].isin(p.symbols)].join(cash, on=["share", "date"])
    print(f"  futures rows with a share price {pct(j['cash'].notna())}")
    f = j[(j["date"] == j["last_day"]) & j["cash"].notna()]
    gap = f["settle"] / f["cash"] - 1
    print(f"  settlement on the last day against the share's close: {len(f):,} compared, equal to a paisa {pct((f['settle'] - f['cash']).abs() < 0.011)}, within 0.5% {pct(gap.abs() < 0.005)}")
    show("more than 0.5% apart", f.assign(gap=gap)[gap.abs() >= 0.005][["date", "id", "settle", "cash", "gap"]], 20)
    b = j.dropna(subset=["cash"]).assign(gap=lambda x: x["settle"] / x["cash"] - 1)
    print("  futures over share price: 1st, 50th, 99th percentile", b["gap"].quantile([.01, .5, .99]).round(4).tolist())
    wide = b[b["gap"].abs() > 0.15]
    show("more than 15% apart, by share", wide.groupby("share").agg(rows=("gap", "size"), first=("date", "min"), last=("date", "max"), worst=("gap", lambda x: x.iloc[x.abs().argmax()])), 25)

    print("\n5. Lot sizes")
    print(f"  proven for {pct(q['proven'].notna())} of quoted stock rows, {pct(s['proven'].notna())} of all")
    print("  by year:", q.groupby(q["date"].str[:4])["proven"].apply(lambda x: round(float(x.notna().mean()), 4)).to_dict())
    show("unknown, by share", q[q["proven"].isna()].groupby("share").size().sort_values(ascending=False), 25)
    k = s[s["lot"].notna() & s["proven"].notna()]
    print(f"  where NSE states the lot ({len(k):,} rows), the one worked out from trades is the same on {pct(k['lot'] == k['proven'])}")
    show("different, by share", k[k["lot"] != k["proven"]].groupby("share").agg(rows=("date", "size"), first=("date", "min"), last=("date", "max"), stated=("lot", "first"), worked=("proven", "first")), 25)

    print("\n6. Splits, bonuses and rights")
    a = s[s["factor"] != 1].groupby(["share", "date"])["factor"].agg(lambda x: x.iloc[0])
    split = tr.split.stack()
    split = split[split != 1]
    live = set(zip(s["share"], s["date"]))
    both = same = 0
    for (d, share), r in split.items():
        key = (share, str(d.date()))
        before = str(p.dates[p.dates.get_loc(d) - 1].date())
        if key in live and (share, before) in live:
            both += 1
            got = a.get(key, 1.0)
            same += abs(got / r - 1) < 0.01
            if not abs(got / r - 1) < 0.01:
                print(f"    {share} {key[1]}: shares {r:g}, futures {got:g}")
    print(f"  splits and bonuses in the share data while futures were listed: {both}; the futures show the same for {same}")
    extra = a[[(pd.Timestamp(d), x) not in split.index for x, d in a.index]]
    show("adjusted in futures only (rights issues, shares outside the index)", extra, 60)

    print("\n7. Who has futures")
    listed = pd.DataFrame(False, p.dates, p.symbols)
    known = s[s["quoted"] & s["proven"].notna()].drop_duplicates(["share", "date"])
    known = known[known["share"].isin(p.symbols)]
    listed = listed | known.assign(d=pd.to_datetime(known["date"]), on=True).pivot(index="d", columns="share", values="on").reindex(index=p.dates, columns=p.symbols).notna()
    m = p.member.astype(bool)
    print("  share of NIFTY 200 members with a usable contract, by year:", (listed & m).sum(axis=1).div(m.sum(axis=1)).groupby(p.dates.year).mean().round(3).to_dict())
    print("  futures on shares outside our price data:", sorted(set(s["share"]) - set(p.symbols)))
    if "--overlap" in sys.argv:
        overlap()


def overlap() -> None:
    """NSE published 4 and 5 July 2024 in both formats. They should be the same rows."""
    import io
    import zipfile
    print("\n8. Old format against new")
    for day in pd.to_datetime(["2024-07-04", "2024-07-05"]):
        got = []
        for new in (False, True):
            r = httpx.get(nse_futures.url(day, new), headers={"User-Agent": "Mozilla/5.0"}, timeout=40)
            with zipfile.ZipFile(io.BytesIO(r.raise_for_status().content)) as z:
                rows, _ = nse_futures.parse(z.read(z.namelist()[0]).decode(), day)
            got.append(pd.DataFrame(rows).set_index(["symbol", "expiry"]).sort_index())
        a, b = got
        cols = ["open", "high", "low", "close", "settle", "contracts", "oi", "oi_change"]
        x, y = a[cols].astype(float), b[cols].astype(float)
        print(f"  {day.date()}: {len(a)} and {len(b)} contracts, same list {a.index.equals(b.index)}, differing cells {(x - y).abs().gt(1e-6).sum().to_dict()}, "
              f"largest difference in value {float((a['value'].astype(float) - b['value'].astype(float)).abs().max()):,.0f} rupees")


if __name__ == "__main__":
    main()

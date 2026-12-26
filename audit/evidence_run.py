"""Puts every strategy through quantx/evidence.py. The rule and the numbers it needs were fixed in PROTOCOL beforehand.

    python audit/evidence_run.py runs        real runs: standard, realistic, late, double costs, risk limits, leak checks
    python audit/evidence_run.py twins       499 random twins of each strategy; can be interrupted and run again
    python audit/evidence_run.py report      the verdicts; add --record to append them to data/evidence/record.db
Reads data/ and writes only to data/evidence/.
"""
import hashlib
import json
import os
import pickle
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy.stats import norm  # noqa: E402

from quantx import DATA, evidence as E, universe  # noqa: E402
from quantx.backtest import Config, simulate  # noqa: E402
from quantx.data import fingerprint, load  # noqa: E402
from quantx.risk import ANN, stats  # noqa: E402
from quantx.scanner import HORIZON, SETUPS, Scanner  # noqa: E402
from quantx.strategies import SPECS  # noqa: E402
from quantx.validation import deflated_sharpe, nw_tstat  # noqa: E402

OUT = DATA / "evidence"
RUNS = [(u, s) for u in universe.UNIVERSES for s in SPECS]
CHUNK = 10
CODE = ("evidence.py", "strategies.py", "backtest.py", "costs.py")


def code() -> str:
    root = Path(E.__file__).parent
    return hashlib.sha256(b"".join((root / f).read_bytes().replace(b"\r\n", b"\n") for f in CODE)).hexdigest()[:16]


# --- real runs

def run(key):
    import quantx.sim.engine as engine
    from futures_pairs import market_for
    from quantx.sim import futures, traded
    from quantx.sim.compare import Weights, limit_steps, realistic_steps
    slug, name = key
    p, spec = load(slug), SPECS[name]
    configs = spec.configs(p.breadth)
    W = [spec.fn(p, **c) for c in configs]
    bench = E.basket(p)
    x = E.walk(p, spec, W, bench)
    w, start = x["weights"], x["start"]
    cfg = Config(costs=spec.costs, long_only=spec.long_only)
    t = traded.load(p)
    real = realistic_steps(p, cfg, t)[-1][1]
    go = lambda rules: engine.simulate(p, Weights(w), start=start, **rules).returns
    limited = dict(limit_steps(real, not spec.long_only))[
        "no buying after a 2% daily loss" if not spec.long_only else "stops at 2.5 daily ranges, 0.5% at risk"]
    if spec.long_only:
        main, late = go(real), go(real | {"config": replace(real["config"], delay=2)})
    else:
        con, m, _, base, common = market_for(p, w, start, t)
        trade = lambda c: engine.simulate(m["panel"], futures.Book(w, con), c, fills=engine.Realistic(m["panel"], m["traded"], spec.costs, lots=m["lots"]), **common).returns
        main, late = trade(base), trade(replace(base, delay=2))
    # Cut the data just after two of the choices of settings, and once in the middle of a period.
    off = E.PROTOCOL["warmup"] + 1
    cuts = [x["folds"][2][0] + off, x["folds"][8][0] + off, x["folds"][5][0] + off + 60]
    n = len(x["returns"])
    out = {"dates": x["returns"].index, "standard": x["returns"].to_numpy(), "realistic": main.to_numpy(), "one session late": late.to_numpy(),
           "costs doubled": simulate(p, w, Config(costs=spec.costs.scaled(2), long_only=spec.long_only), start).returns.to_numpy(),
           "risk limits": go(limited).to_numpy(), "basket": bench[-n:], "cash": p.cash.to_numpy(float)[-n:],
           "conditions": E.conditions(p).iloc[-n:], "grid": x["grid"], "grid_basket": bench, "grid_cash": p.cash.to_numpy(float)[off:],
           "configs": configs, "picks": [k for *_, k in x["folds"]], "leaks": E.leaks(p, spec, cuts)}
    out["timing"] = E.timing(w, start, out["basket"] - out["cash"])
    assert all(len(out[k]) == n for k in ("realistic", "one session late", "costs doubled", "risk limits"))
    with open(OUT / f"run_{slug}_{name}.pkl", "wb") as f:
        pickle.dump(out, f)
    return key, stats(x["returns"], p.cash)["cagr"], out["leaks"]


# --- twins

_seen = {}


def twins(x):
    slug, name, first, folder = x
    if (slug, name) not in _seen:
        _seen.clear()
        p = load(slug)
        _seen[slug, name] = p, [pd.DataFrame(np.load(f), p.dates, p.symbols) for f in sorted(Path(folder).glob(f"{slug}_{name}_*.npy"))], E.basket(p)
    p, W, bench = _seen[slug, name]
    spec = SPECS[name]
    got = []
    for k in range(first, min(first + CHUNK, E.PROTOCOL["twins"])):
        # One pairing for all strategies of an index, so that twins of different strategies are as alike as the strategies.
        t = E.Twin(p, [list(universe.UNIVERSES).index(slug), k], within_sector=not spec.long_only)
        got.append(E.walk(p, spec, [t.apply(w) for w in W], bench)["returns"].to_numpy(np.float64))
    part = OUT / "twins" / f"{slug}_{name}_{first:03d}.npy"
    tmp = part.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        np.save(f, np.array(got))
    tmp.replace(part)
    return slug, name


def weights(x):
    slug, name, folder = x
    p, spec = load(slug), SPECS[name]
    for i, c in enumerate(spec.configs(p.breadth)):
        np.save(Path(folder) / f"{slug}_{name}_{i:02d}.npy", spec.fn(p, **c).to_numpy(float))


def all_twins(pool) -> None:
    (OUT / "twins").mkdir(parents=True, exist_ok=True)
    todo = [(u, s, k) for u, s in RUNS for k in range(0, E.PROTOCOL["twins"], CHUNK) if not (OUT / "twins" / f"{u}_{s}_{k:03d}.npy").exists()]
    with tempfile.TemporaryDirectory() as folder:
        list(pool.map(weights, [(u, s, folder) for u, s in dict.fromkeys((u, s) for u, s, _ in todo)]))
        for n, _ in enumerate(pool.map(twins, [(*x, folder) for x in todo]), 1):
            if n % 50 == 0 or n == len(todo):
                print(f"  {n} of {len(todo)} batches", flush=True)


# --- verdicts

def years_out(R, M, years):
    """The lowest yearly return after market exposure when any one calendar year is left out, per column."""
    keep = np.array([years != y for y in np.unique(years)], float)
    return E.fit(R, M, keep)[0].min(axis=0) * ANN


def setups() -> list[dict]:
    out = []
    for u in universe.UNIVERSES:
        sc = Scanner(load(u))
        cost = sc.typical_cost(-1)
        for s in SETUPS:
            e = sc.evidence(s, len(sc.p.dates) - 1, cost)
            out.append({"universe": u, "setup": s, "trades": e["events"], "per_trade": e["net_edge"], "over_average_share": e["vs_universe"],
                        "score": e["t"], "p": float(norm.sf(e["t"]))})
    return out


def report(record: bool) -> None:
    P = E.PROTOCOL
    D = {k: pickle.load(open(OUT / f"run_{k[0]}_{k[1]}.pkl", "rb")) for k in RUNS}
    dates = D[RUNS[0]]["dates"]
    assert all(d["dates"].equals(dates) for d in D.values())
    n, years = len(dates), dates.year.to_numpy()
    cash = np.column_stack([D[k]["cash"] for k in RUNS])
    M = np.column_stack([D[k]["basket"] for k in RUNS]) - cash
    col = lambda what: np.column_stack([D[k][what] for k in RUNS]) - cash
    C = E.resamples(n, P["resamples"], P["block"])
    main = E.adjusted(col("realistic"), M, C)
    std = E.adjusted(col("standard"), M, C)
    saved = {(u, s["name"]): s for u in universe.UNIVERSES for s in json.loads((DATA / f"research_{u}.json").read_text())["strategies"]}

    # Twins: rows x strategy x twin, over cash
    T = np.stack([np.vstack([np.load(f) for f in sorted((OUT / "twins").glob(f"{u}_{s}_[0-9][0-9][0-9].npy"))]).T for u, s in RUNS], axis=1) - cash[:, :, None]
    assert T.shape == (n, len(RUNS), P["twins"])
    skill = E.appraisal(col("standard"), M)
    S = np.array([E.appraisal(T[:, i], np.repeat(M[:, [i]], P["twins"], 1)) for i in range(len(RUNS))])
    p_twin = np.array([E.twin_p(skill[i], S[i]) for i in range(len(RUNS))])
    q_twin = E.holm(p_twin)

    su = setups()
    q_all = E.holm(np.r_[main["p"], [x["p"] for x in su]], of=P["tradable"])
    rw = E.romano_wolf(main["t"], main["T"])
    late = years_out(col("realistic"), M, years)
    cond = {c: E.adjusted(col("realistic"), M, C, D[RUNS[0]]["conditions"][c].to_numpy()) for c in D[RUNS[0]]["conditions"]}
    other = {k: E.fit(col(k), M, np.ones((1, n)))[0][0] * ANN for k in ("costs doubled", "one session late", "risk limits")}

    rows = []
    for i, k in enumerate(RUNS):
        d, x = D[k], saved[k]
        gap = abs(stats(pd.Series(d["standard"], dates), pd.Series(d["cash"], dates))["cagr"] - x["oos"]["cagr"])
        r = {"universe": k[0], "strategy": k[1], "yearly": float(np.prod(1 + d["realistic"]) ** (ANN / n) - 1), "beta": float(main["beta"][i]),
             "alpha": float(main["alpha"][i]), "se": float(main["se"][i]), "t": float(main["t"][i]), "p": float(main["p"][i]),
             "p_market": float(q_all[i]), "p_romano_wolf": float(rw[i]), "alpha_standard": float(std["alpha"][i]),
             "skill": float(skill[i]), "twins_median": float(np.median(S[i])), "twins_95": float(np.quantile(S[i], .95)), "p_twins_alone": float(p_twin[i]), "p_twins": float(q_twin[i]),
             "stress": {a: float(v[i]) for a, v in other.items()}, "without_best_year": float(late[i]),
             "regimes": {c: (float(v["alpha"][i]), float(v["se"][i])) for c, v in cond.items()},
             "timing": d["timing"], "leaks": d["leaks"], "published": x["accepted"], "published_verdict": x["verdict"], "differs_from_published": gap,
             "smallest_edge": E.detectable(main["se"][i], 0.05), "smallest_edge_corrected": E.detectable(main["se"][i], 0.05 / P["tradable"]),
             "years_needed": float(n / ANN * ((norm.ppf(.95) + norm.ppf(.8)) / main["t"][i]) ** 2) if main["t"][i] > 0 else None}
        rows.append(r | E.judge(r))

    # Every setting, against its own benchmark, over the whole period
    G, names = [], []
    for k in RUNS:
        d = D[k]
        gm = d["grid_basket"] - d["grid_cash"]
        for i, c in enumerate(d["configs"]):
            r = d["grid"][:, i] - d["grid_cash"]
            b = E.fit(r[:, None], gm[:, None], np.ones((1, len(r))))[1][0, 0]
            G.append((r - (gm if SPECS[k[1]].long_only else 0), r - b * gm))
            names.append((*k, c))
    CG = E.resamples(len(G[0][0]), 4999, P["block"], 1)
    search = {"settings": len(G), "over benchmark": E.spa(np.column_stack([a for a, _ in G]), CG), "after market exposure": E.spa(np.column_stack([a for _, a in G]), CG)}

    calib = calibrate(T, M, S, years, D[RUNS[0]]["conditions"], saved)
    out = {"protocol": P, "protocol_hash": E.digest(P), "code": code(), "data": fingerprint(), "period": [str(dates[0].date()), str(dates[-1].date())], "sessions": n,
           "strategies": rows, "setups": [x | {"p_corrected": float(q)} for x, q in zip(su, q_all[len(RUNS):])], "search": search, "calibration": calib}
    (OUT / "summary.json").write_text(json.dumps(out, indent=1, default=float))
    show(out)
    if record:
        rec = E.Record(OUT / "record.db")
        rec.add("protocol", f"version {P['version']}", P, code(), fingerprint())
        for (u, s, c), (a, b) in zip(names, G):
            rec.add("setting", f"{u} {s}", {"params": c, "over_benchmark": a.mean() * ANN, "after_market": b.mean() * ANN, "t": nw_tstat(a)}, code(), fingerprint())
        for r in rows:
            rec.add("strategy", f"{r['universe']} {r['strategy']}", r, code(), fingerprint())
        for x in out["setups"]:
            rec.add("setup", f"{x['universe']} {x['setup']}", x, code(), fingerprint())
        rec.add("search", "all settings", search, code(), fingerprint())
        rec.add("calibration", "rule on twins", calib, code(), fingerprint())
        print("\nrecorded; the record is", "intact" if rec.intact() else "DAMAGED")


def calibrate(T, M, S, years, cond, saved) -> dict:
    """The rule applied to the twins, which have no skill by construction, and to twins given a known edge before costs. Stress runs and
    the gates of the existing protocol are left out, so the true rate of false passes is lower still."""
    P, (n, k, m) = E.PROTOCOL, T.shape
    C = E.resamples(n, 1999, P["block"], 2)
    X = T.reshape(n, k * m)
    B = np.repeat(M, m, axis=1)
    a = E.adjusted(X, B, C)
    side = lambda v: np.asarray(v).reshape(k, m)
    t, se = side(a["t"]), side(a["se"])
    steady = side(years_out(X, B, years))
    tail = np.sort(a["T"].reshape(len(C), k, m), axis=0)
    regimes = [E.adjusted(X, B, C, cond[c].to_numpy()) for c in cond]
    resid = side((X - a["beta"] * B).std(axis=0, ddof=2) * np.sqrt(ANN))

    def passes(edge):                                # an edge moves means only, so nothing has to be resampled again
        t2 = t + edge / se
        p = np.array([[(1 + len(C) - np.searchsorted(tail[:, i, j], t2[i, j])) / (1 + len(C)) for j in range(m)] for i in range(k)])
        s2 = S + edge / resid
        q = np.array([[(1 + (np.delete(S[i], j) >= s2[i, j]).sum()) / m for j in range(m)] for i in range(k)])
        fine = steady + edge > 0
        for r in regimes:
            fine &= side(r["alpha"]) + edge + 1.96 * side(r["se"]) >= 0
        return p, q, fine
    p, q, fine = passes(0.0)
    hp, hq = np.column_stack([E.holm(p[:, j], P["tradable"]) for j in range(m)]), np.column_stack([E.holm(q[:, j]) for j in range(m)])
    one, two = hp < P["level"], hq < P["level"]
    active = np.array([[nw_tstat(T[:, i, j] - (M[:, i] if SPECS[RUNS[i][1]].long_only else 0)) for j in range(m)] for i in range(k)])
    out = {"single test, uncorrected": float((p < .05).mean()),
           "any of ten, uncorrected": float((p < .05).any(axis=0).mean()),
           "any of ten, corrected": float(one.any(axis=0).mean()),
           "any of ten, corrected, and beats twins": float((one & two & fine).any(axis=0).mean()),
           "existing t of 2 over the benchmark, any of ten": float((active >= 2).any(axis=0).mean()),
           "existing t of 2, by strategy": {" ".join(x): float((active[i] >= 2).mean()) for i, x in enumerate(RUNS)},
           "uncorrected, by strategy": {" ".join(x): float((p[i] < .05).mean()) for i, x in enumerate(RUNS)}}
    # Twins pay costs, so their true edge is below zero and they pass too rarely to test the rule. Hand each strategy's
    # average loss back, and the true edge is zero: the hardest case that must still be refused.
    drag = -side(a["alpha"]).mean(axis=1, keepdims=True)
    p0, q0, fine0 = passes(drag)
    one0 = np.column_stack([E.holm(p0[:, j], P["tradable"]) for j in range(m)]) < P["level"]
    two0 = np.column_stack([E.holm(q0[:, j]) for j in range(m)]) < P["level"]
    out["with the twins' average loss handed back"] = {
        "loss handed back, a year": {" ".join(x): float(drag[i, 0]) for i, x in enumerate(RUNS)},
        "single test, uncorrected": float((p0 < .05).mean()), "any of ten, uncorrected": float((p0 < .05).any(axis=0).mean()),
        "any of ten, corrected": float(one0.any(axis=0).mean()), "any of ten, corrected, and beats twins": float((one0 & two0 & fine0).any(axis=0).mean())}
    found = {}
    for edge in (0.02, 0.05, 0.10, 0.15, 0.20, 0.30):
        p1, q1, ok = passes(edge)
        # One strategy at a time has the edge; the other nine stay without. Holm for the best of a family is a Bonferroni step.
        found[f"{edge:.0%}"] = {" ".join(x): float(((p1[i] * P["tradable"] < .05) & (q1[i] * k < .05) & ok[i]).mean()) for i, x in enumerate(RUNS)}
    return out | {"found with a yearly edge before costs of": found}


def show(o) -> None:
    pd.set_option("display.width", 250, "display.max_columns", 40)
    print(f"{o['period'][0]} to {o['period'][1]}, {o['sessions']} sessions; protocol {o['protocol_hash']}, code {o['code']}, data {o['data']}\n")
    f = pd.DataFrame(o["strategies"])
    f.index = f["universe"] + " " + f["strategy"]
    f["interval"] = [f"{a - 1.96 * s:+.1%} to {a + 1.96 * s:+.1%}" for a, s in zip(f["alpha"], f["se"])]
    print(f[["yearly", "beta", "alpha", "interval", "t", "p", "p_market", "p_romano_wolf", "skill", "twins_median", "twins_95", "p_twins_alone", "p_twins", "verdict", "published_verdict"]].round(3).to_string())
    print("\nstress, alpha a year\n", pd.DataFrame({k: v | {"without best year": f.at[k, "without_best_year"]} for k, v in f["stress"].items()}).T.round(3).to_string())
    print("\nmarket conditions, alpha a year (error)\n", pd.DataFrame({k: {c: f"{a:+.1%} ({s:.1%})" for c, (a, s) in v.items()} for k, v in f["regimes"].items()}).T.to_string())
    print("\ntiming", {k: {a: round(b, 3) for a, b in v.items()} for k, v in f["timing"].items()})
    print("\nleaks", {k: v for k, v in f["leaks"].items() if v} or "none", " largest gap to published yearly return", f["differs_from_published"].max())
    print("\nsmallest yearly edge found 80% of the time\n", f[["smallest_edge", "smallest_edge_corrected", "years_needed"]].round(3).to_string())
    print("\nsetups\n", pd.DataFrame(o["setups"]).round(4).to_string())
    print("\nsearch", o["search"], "\n\ncalibration", json.dumps(o["calibration"], indent=1, default=float))
    for k, v in f["failed"].items():
        print(f"  {k}: {f.at[k, 'verdict']}; fails: {'; '.join(v)}")


if __name__ == "__main__":
    what = sys.argv[1]
    OUT.mkdir(exist_ok=True)
    if what == "report":
        report("--record" in sys.argv)
    else:
        with ProcessPoolExecutor(min(10, os.cpu_count() or 1)) as pool:
            if what == "twins":
                all_twins(pool)
            else:
                for key, cagr, leaks in pool.map(run, RUNS):
                    print(*key, f"{cagr:.4%}", "leaks:", leaks or "none", flush=True)

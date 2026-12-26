"""Puts every forecast of QuantX through quantx/intel/skill.py. The rule was fixed in PROTOCOL beforehand.

    python audit/forecast_run.py placebos    999 complete reruns on the wrong outcomes; can be interrupted and run again
    python audit/forecast_run.py power       the same with a known signal planted, to see what would be found
    python audit/forecast_run.py report      the verdicts; add --record to append them to data/evidence/record.db
Works offline from stored data. The first run keeps a copy of the index openings and the S&P 500 closes in
data/evidence/forecast_inputs.pkl, because the download folder is overwritten daily. The forecast record is only read.
"""
import hashlib
import json
import os
import pickle
import sqlite3
import sys
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy.stats import norm  # noqa: E402

from quantx import DATA, evidence as E  # noqa: E402
from quantx.data import fingerprint, load  # noqa: E402
from quantx.intel import forecast as F, outlook, skill as S  # noqa: E402
from quantx.intel.sources import Fetcher  # noqa: E402

OUT = DATA / "evidence"
INPUTS = OUT / "forecast_inputs.pkl"
CHUNK = 10
POWER = {"index": (0.1, 0.2, 0.3), "shares": (0.02, 0.05, 0.10)}      # correlation with the outcome
POWER_RUNS = 100


def code() -> str:
    root = Path(F.__file__).parent
    return hashlib.sha256(b"".join((root / f).read_bytes().replace(b"\r\n", b"\n") for f in ("skill.py", "forecast.py"))).hexdigest()[:16]


@cache
def inputs() -> dict:
    p = load("nifty200")
    if not INPUTS.exists():
        def offline(_):
            raise httpx.ConnectError("offline")
        f = Fetcher(transport=httpx.MockTransport(offline))
        kept = {"open": outlook.daily(f, "%5ENSEI")["open"].reindex(p.dates), "us": outlook.daily(f, "%5EGSPC")["close"]}
        with open(INPUTS, "xb") as h:
            pickle.dump(kept, h)
    kept = pickle.loads(INPUTS.read_bytes())
    X = F.index_features(p.index["^NSEI"], p.index["^INDIAVIX"], kept["us"])
    return {"p": p, **kept, "X": X, "ret": {h: F.index_target(kept["open"], p.index["^NSEI"], h) for h in F.HORIZONS}, "shares": S.share_inputs(p)}


def data_id() -> str:
    return fingerprint() + "+" + hashlib.sha256(INPUTS.read_bytes()).hexdigest()[:8]


def everything(ret: dict, share_ret=None) -> tuple[dict, dict]:
    d = inputs()
    return {h: S.index_forecasts(d["X"], r, h) for h, r in ret.items()}, S.share_forecasts(d["shares"], share_ret)


def short(ix, sh) -> dict:
    """What is kept of a rerun: for each forecast the numbers the rule needs, and how influence was handed out."""
    cond = conditions()
    out = {}
    for k, g in S.gains(ix, sh).items():
        a, s = S.average(g["gain"], g["block"]), S.steady(g["gain"], g["dates"], g["block"], cond)
        out[k] = {"gain": float(g["gain"].mean()), "p": a["p"], "high": a["high"], "brier": None if g["brier"] is None else float(g["brier"].mean()), "differs": bool(np.any(g["gain"] != 0)),
                  "steady": s["without_best_year"] > 0 and not any(c["high"] < 0 for c in s["conditions"].values())}
    for h, x in ix.items():
        w = x["walk"][["w1", "w2"]].to_numpy()[x["rows"]].sum(axis=1)
        old = S.log_loss(x["base"], x["y"]) - S.log_loss(x["gradual"], x["y"])
        out["influence", h] = {"days": float((w > 0).mean()), "average": float(w.mean()), "most": float(w.max()), "old_gain": float(old.mean()), "old_days": float((x["gradual"] != x["base"]).mean())}
    return out


@cache
def conditions() -> pd.DataFrame:
    """As known at the close when a forecast is made. evidence.conditions labels a session with the evening before."""
    return E.conditions(inputs()["p"]).shift(-1, fill_value=False)


def shifts(n: int) -> np.ndarray:
    return np.random.default_rng(7).permutation(np.arange(252, len(inputs()["p"].dates) - 252))[:n]


def wrong(k: int) -> tuple[dict, np.ndarray]:
    d = inputs()
    return {h: S.wrong_dates(r, int(shifts(S.PROTOCOL["placebos"])[k])) for h, r in d["ret"].items()}, S.wrong_shares(d["shares"]["ret"], E.Twin(d["p"], [70, k]))


def save(path: Path, x) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(pickle.dumps(x))
    tmp.replace(path)


def placebos(first: int) -> int:
    save(OUT / "placebos" / f"{first:03d}.pkl", [short(*everything(*wrong(k))) for k in range(first, min(first + CHUNK, S.PROTOCOL["placebos"]))])
    return first


def power(x) -> tuple:
    """Wrong outcomes with a true link to one input added: 5-day return for the index, 1-month return for shares."""
    level, first = x
    d, out = inputs(), []
    for k in range(first, min(first + CHUNK, POWER_RUNS)):
        ret, share = wrong(k)
        z = d["X"]["5-day return"]
        z, a = (z - z.mean()) / z.std(), POWER["index"][level]
        ret = {h: np.sqrt(1 - a * a) * r + a * r.std() * z.where(r.notna()) for h, r in ret.items()}
        f, a = d["shares"]["X"][:, :, 1], POWER["shares"][level]
        sd = np.nanstd(share, axis=1, keepdims=True)
        out.append(short(*everything(ret, np.sqrt(1 - a * a) * share + a * sd * f / np.sqrt(1 / 12))))
    save(OUT / "power" / f"{level}_{first:03d}.pkl", out)
    return x


def run_all(what) -> None:
    folder = OUT / what
    folder.mkdir(exist_ok=True)
    inputs()
    if what == "placebos":
        todo, fn = [k for k in range(0, S.PROTOCOL["placebos"], CHUNK) if not (folder / f"{k:03d}.pkl").exists()], placebos
    else:
        todo, fn = [(v, k) for v in range(3) for k in range(0, POWER_RUNS, CHUNK) if not (folder / f"{v}_{k:03d}.pkl").exists()], power
    with ProcessPoolExecutor(min(10, os.cpu_count() or 1)) as pool:
        for n, _ in enumerate(pool.map(fn, todo), 1):
            if n % 20 == 0 or n == len(todo):
                print(f"  {n} of {len(todo)} batches", flush=True)


# --- leaks: the inputs themselves are scrambled after a date, so features are tested as well as fitting

def leaks() -> dict[str, list[str]]:
    d, bad = inputs(), {"index": [], "shares": []}
    p = d["p"]
    def make(q, o, us):
        X = F.index_features(q.index["^NSEI"], q.index["^INDIAVIX"], us)
        W = [F.walk(X, F.index_target(o, q.index["^NSEI"], h), h) for h in F.HORIZONS]
        R = [S.ranges(X.to_numpy(float), F.index_target(o, q.index["^NSEI"], h).to_numpy(float), rows, h) for h in F.HORIZONS]
        s = S.share_forecasts(S.share_inputs(q))
        return np.column_stack([w[["Historical rate", *F.MODELS, "Combined"]].to_numpy() for w in W]), np.stack(R), s
    for i in (1400, 1903, 2204):
        rows = [i - 1, i]
        a = make(p, d["open"], d["us"])
        g = np.random.default_rng(i)
        o, us = d["open"].copy(), d["us"].copy()
        o.iloc[i + 1:] *= np.exp(g.normal(0, 0.1, len(o) - i - 1))
        us[us.index > p.dates[i]] *= np.exp(g.normal(0, 0.1, int((us.index > p.dates[i]).sum())))
        b = make(E.scramble(p, i), o, us)
        if not np.allclose(a[0][:i + 1], b[0][:i + 1], rtol=1e-9, equal_nan=True) or not np.allclose(a[1], b[1], rtol=1e-9):
            bad["index"].append(str(p.dates[i].date()))
        n = int((a[2]["rows"] <= i - 20).sum())             # days whose outcome was also known, so that both list them
        if not all(np.allclose(a[2][k][:n], b[2][k][:n], rtol=1e-9, equal_nan=True) for k in ("P", "shown")) or np.allclose(a[2]["P"][n + 5], b[2]["P"][n + 5], equal_nan=True):
            bad["shares"].append(str(p.dates[i].date()))
    return bad


# --- the live record

def live_record() -> dict:
    c = sqlite3.connect(f"file:{(DATA / 'forecasts.db').as_posix()}?mode=ro", uri=True)
    d = pd.read_sql("select f.id, f.model, f.version, f.target, f.instrument, f.horizon, f.origin, f.probability p, f.base_rate b, o.happened y, o.value from forecast f left join outcome o using(id)", c)
    x, p = inputs(), inputs()["p"]
    # Are the stored forecasts the ones tested here, and were the outcomes worked out rightly?
    walks = {h: F.walk(x["X"], r, h) for h, r in x["ret"].items()}
    last = S.share_forecasts(x["shares"])["latest"]
    gap, n = {}, 0
    for r in d.itertuples():
        t = p.dates.get_loc(pd.Timestamp(r.origin))
        if r.instrument == "NIFTY 50":
            gap[r.origin], n = max(gap.get(r.origin, 0), float(abs(walks[r.horizon][r.model].iloc[t] - r.p))), n + 1
        elif t == len(p.dates) - 1:
            gap[r.origin], n = max(gap.get(r.origin, 0), float(abs(last[p.symbols.index(r.instrument)] - r.p))), n + 1
    done = d.dropna(subset=["y"])
    wrong_ = sum(abs(x["ret"][r.horizon].iloc[p.dates.get_loc(pd.Timestamp(r.origin))] - r.value) > 1e-9 for r in done.itertuples() if r.instrument == "NIFTY 50")
    return {"table": S.live(d), "compared_with_stored": n, "largest_difference_by_origin": gap, "outcomes": len(done), "outcomes_wrong": int(wrong_), "current_version": F.VERSION, "stored_versions": sorted(d["version"].unique())}


# --- report

def passes(runs: list[dict], null: dict) -> dict:
    """How often each forecast of these runs meets the rule, and how often any of a run does."""
    n, hit = S.PROTOCOL["forecasts"], {}
    for k in null:
        ok = []
        for i, r in enumerate(runs):
            x = r[k]
            same = null[k] if runs is not NULL_RUNS else np.delete(null[k], i)
            ok.append(x["differs"] and x["p"] * n < .05 and E.twin_p(x["gain"], same) * n < .05 and (x["brier"] is None or x["brier"] > 0) and x["steady"])
        hit[k] = np.array(ok)
    return hit


NULL_RUNS: list = []


def name(k) -> str:
    return f"{k[0]} {k[1]}d {k[2]}"


def report(record: bool) -> None:
    global NULL_RUNS
    d, cond, P = inputs(), conditions(), S.PROTOCOL
    ix, sh = everything(d["ret"])
    G = S.gains(ix, sh)
    assert len(G) == P["forecasts"]
    NULL_RUNS = [x for f in sorted((OUT / "placebos").glob("*.pkl")) for x in pickle.loads(f.read_bytes())]
    assert len(NULL_RUNS) == P["placebos"]
    null = {k: np.array([r[k]["gain"] for r in NULL_RUNS]) for k in G}
    leak = leaks()
    A = {k: S.average(g["gain"], g["block"]) for k, g in G.items()}
    luck = {k: E.twin_p(g["gain"].mean(), null[k]) for k, g in G.items()}
    q1, q2 = E.holm([a["p"] for a in A.values()]), E.holm(list(luck.values()))
    rows = []
    for (k, g), p1, p2 in zip(G.items(), q1, q2):
        t, h, m = k
        r = {"target": t, "horizon": h, "model": m, "tests": len(g["gain"]), "loss_usual": float(g["loss"]), "gain": A[k], "p_loss": float(p1), "p_placebo_alone": luck[k], "p_placebo": float(p2),
             "placebo_median": float(np.median(null[k])), "brier_gain": None if g["brier"] is None else float(g["brier"].mean()), "differs": float(np.mean(g["gain"] != 0)), "leaks": leak["index" if t == "NIFTY 50" else "shares"],
             "smallest_gain": float(A[k]["se"] * (norm.ppf(1 - .05 / P["forecasts"]) + norm.ppf(.8)))} | S.steady(g["gain"], g["dates"], g["block"], cond)
        if m == "Range":
            x = ix[h]
            inside = (x["ret"] >= x["range"][:, 0]) & (x["ret"] <= x["range"][:, 2])
            old = (x["ret"] >= x["past_range"][:, 0]) & (x["ret"] <= x["past_range"][:, 2])
            miss = lambda q: np.abs(x["ret"] - q[:, 1])
            r |= {"covers": S.average(inside, g["block"]), "covers_usual": float(old.mean()), "error": float(miss(x["range"]).mean()), "error_usual": float(miss(x["past_range"]).mean()),
                  "above": float((x["ret"] > x["range"][:, 2]).mean()), "below": float((x["ret"] < x["range"][:, 0]).mean())}
        else:
            if t == "NIFTY 50":
                x = ix[h]
                pr, y, b = x["p"][m], x["y"], x["base"]
            else:
                pr, y = sh["P" if m == "Share ranking" else "shown"], sh["y"]
                b = np.full(pr.shape, 0.5)
            ok = np.isfinite(pr) & np.isfinite(y)
            hit = np.where(ok, ((pr > .5) == (y == 1)).astype(float) - (((b > .5) == (y == 1)) if t == "NIFTY 50" else .5), np.nan)
            z, e = np.where(ok, pr - b, 0), np.where(ok, y - b, 0)
            day = lambda v: v.sum(axis=1) if v.ndim == 2 else v
            r |= {"right": float(((pr > .5) == (y == 1))[ok].mean()), "right_usual": float(((b > .5) == (y == 1))[ok].mean()) if t == "NIFTY 50" else .5,
                  "right_more": S.average(np.nanmean(hit, axis=1) if hit.ndim == 2 else hit, g["block"]), "judgement": S.slope(day(z * e), day(z * z), g["block"]), "calibration": F.calibration(pr[ok], y[ok])}
        rows.append(r | S.judge(r))

    money = [{"what": f"NIFTY {h}d {m}"} | S.trade(d["p"], x, m, h, d["open"]) for h, x in ix.items() for m in x["p"]]
    a = S.average(S.top_tenth(d["shares"], sh), S.SHARE_BLOCK)
    money.append({"what": "Shares 20d, top tenth over the average share", "decisions": len(sh["rows"]), "alpha": a["mean"] * E.ANN / 20, "se": a["se"] * E.ANN / 20, "p": a["p"]})
    for x, q in zip(money, E.holm([x["p"] for x in money])):
        x["p_corrected"] = float(q)

    fp = passes(NULL_RUNS, null)
    found = {}
    for v in range(3):
        runs = [x for f in sorted((OUT / "power").glob(f"{v}_*.pkl")) for x in pickle.loads(f.read_bytes())]
        assert len(runs) == POWER_RUNS
        found[f"index {POWER['index'][v]}, shares {POWER['shares'][v]}"] = {name(k): float(x.mean()) for k, x in passes(runs, null).items()}
    trust = {}
    for h in F.HORIZONS:
        i = [r["influence", h] for r in NULL_RUNS]
        c = null["NIFTY 50", h, "Combined"]
        real = ix[h]["walk"][["w1", "w2"]].to_numpy()[ix[h]["rows"]].sum(axis=1)
        trust[h] = {"skill-less reruns given influence": float(np.mean([x["days"] > 0 for x in i])), "days with influence": float(np.mean([x["days"] for x in i])), "average influence": float(np.mean([x["average"] for x in i])),
                    "reruns made worse by it": float((c < 0).mean()), "reruns made better by it": float((c > 0).mean()), "average gain": float(c.mean()), "old rule: reruns given influence": float(np.mean([x["old_days"] > 0 for x in i])),
                    "old rule: average gain": float(np.mean([x["old_gain"] for x in i])), "real: days with influence": float((real > 0).mean()), "real: most influence": float(real.max())}
    calib = {"any of 14, uncorrected": float(np.mean([any(r[k]["differs"] and r[k]["p"] < .05 for k in G) for r in NULL_RUNS])), "one test, uncorrected": float(np.mean([r[k]["p"] < .05 for r in NULL_RUNS for k in G])),
             "whole rule, any of 14": float(np.column_stack(list(fp.values())).any(axis=1).mean()), "found": found}
    out = {"protocol": P, "protocol_hash": E.digest(P), "code": code(), "data": data_id(), "period": [str(ix[1]["dates"][0].date()), str(ix[1]["dates"][-1].date())], "forecasts": rows, "money": money, "influence": trust, "calibration": calib, "live": live_record()}
    (OUT / "forecasts.json").write_text(json.dumps(out, indent=1, default=float))
    with open(OUT / "forecast_series.pkl", "wb") as f:
        pickle.dump({"index": {h: {k: v for k, v in x.items() if k != "walk"} for h, x in ix.items()}, "shares": sh}, f)
    show(out)
    if record:
        rec = E.Record(OUT / "record.db")
        rec.add("forecast protocol", f"version {P['version']}", P, code(), data_id())
        for r in rows:
            rec.add("forecast", name((r["target"], r["horizon"], r["model"])), r, code(), data_id())
        for kind, body in (("forecast trades", {"trades": money}), ("forecast influence", trust), ("forecast calibration", calib), ("live record", out["live"])):
            rec.add(kind, "all", body, code(), data_id())
        print("\nrecorded; the record is", "intact" if rec.intact() else "DAMAGED")


def show(o) -> None:
    pd.set_option("display.width", 260, "display.max_columns", 40)
    print(f"{o['period'][0]} to {o['period'][1]}; protocol {o['protocol_hash']}, code {o['code']}, data {o['data']}\n")
    f = pd.DataFrame(o["forecasts"])
    f.index = [name((a, b, c)) for a, b, c in zip(f["target"], f["horizon"], f["model"])]
    pct = lambda g, u: f"{g['mean'] / u:+.2%} ({g['low'] / u:+.2%} to {g['high'] / u:+.2%})"
    f["gain in % of loss"] = [pct(g, u) for g, u in zip(f["gain"], f["loss_usual"])]
    f["p"] = [g["p"] for g in f["gain"]]
    f["min gain %"] = f["smallest_gain"] / f["loss_usual"]
    print(f[["tests", "loss_usual", "gain in % of loss", "min gain %", "p", "p_loss", "p_placebo_alone", "p_placebo", "brier_gain", "differs", "verdict"]].round(4).to_string())
    g = f[f["model"] != "Range"]
    print("\naccuracy and calibration\n", pd.DataFrame({k: {"right": r["right"], "usual": r["right_usual"], "difference": "{mean:+.3f} ({low:+.3f} to {high:+.3f})".format(**r["right_more"]), "judgement": r["judgement"]} for k, r in g.iterrows()}).T.to_string())
    for k, r in g.iterrows():
        print("  ", k, [f"{c['said']:.2f}->{c['happened']:.2f} n{c['n']}" for c in r["calibration"]])
    g = f[f["model"] == "Range"]
    print("\nranges (should hold 80%)\n", pd.DataFrame({k: {"holds": "{mean:.3f} ({low:.3f} to {high:.3f})".format(**r["covers"]), "usual range holds": r["covers_usual"], "above": r["above"], "below": r["below"], "error": r["error"], "usual error": r["error_usual"]} for k, r in g.iterrows()}).T.to_string())
    print("\nmarket conditions, gain in % of loss\n", pd.DataFrame({k: {c: pct(v, r["loss_usual"]) for c, v in r["conditions"].items()} | {"without best year": f"{r['without_best_year'] / r['loss_usual']:+.2%}"} for k, r in f.iterrows()}).T.to_string())
    print("\nmoney\n", pd.DataFrame(o["money"]).round(3).to_string())
    print("\ninfluence\n", pd.DataFrame(o["influence"]).round(5).to_string())
    print("\ncalibration", {k: v for k, v in o["calibration"].items() if k != "found"}, "\n", pd.DataFrame(o["calibration"]["found"]).round(2).to_string())
    print("\nleaks", {k: r for k, r in f["leaks"].items() if r} or "none")
    print("\nlive", {k: v for k, v in o["live"].items() if k != "table"}, "\n", pd.DataFrame(o["live"]["table"]).to_string())
    for k, v in f["failed"].items():
        print(f"  {k}: {f.at[k, 'verdict']}; fails: {'; '.join(v)}")


if __name__ == "__main__":
    if sys.argv[1] == "report":
        report("--record" in sys.argv)
    else:
        run_all(sys.argv[1])

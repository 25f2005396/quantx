"""Works the main numbers of audit/forecast_run.py out again by other means. Imports neither skill.py nor forecast.py:
the inputs, both models, the losses, the tests and the trades are written again here, mostly as plain loops.
    python audit/forecast_check.py
"""
import json
import pickle
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import statsmodels.api as sm  # noqa: E402
from scipy.optimize import minimize  # noqa: E402
from statsmodels.stats.multitest import multipletests  # noqa: E402

from quantx import DATA  # noqa: E402
from quantx.data import load  # noqa: E402

OUT = DATA / "evidence"


def features(c, vix, us):
    """The twelve inputs, one day at a time, from closes up to that day only."""
    out, uv = [], us.to_numpy()
    at = us.index.searchsorted(c.index, side="right") - 1
    C, V = c.to_numpy(), vix.to_numpy()
    r = np.r_[np.nan, np.log(C[1:] / C[:-1])]
    sd = lambda x: np.std(x, ddof=1)
    for t in range(len(C)):
        if t < 199:
            out.append([np.nan] * 12)
            continue
        w = lambda k: r[t - k + 1:t + 1]
        out.append([r[t], w(5).sum(), w(20).sum(), w(60).sum(), C[t] / C[t - 199:t + 1].mean() - 1, sd(w(20)), np.log(sd(w(5)) / sd(w(60))), C[t] / C[t - 59:t + 1].max() - 1,
                    np.log(V[t]), np.log(V[t] / V[t - 5]), np.log(uv[at[t]] / uv[at[t - 1]]), np.log(uv[at[t]] / uv[at[t - 20]])])
    return np.array(out)


def fit(Z, y, ridge):
    A = np.c_[np.ones(len(Z)), Z]
    def f(w):
        e = A @ w
        return np.logaddexp(0, e).sum() - y @ e + ridge / 2 * w[1:] @ w[1:], A.T @ (1 / (1 + np.exp(-e)) - y) + ridge * np.r_[0, w[1:]]
    return minimize(f, np.zeros(A.shape[1]), jac=True, method="BFGS", options={"gtol": 1e-7}).x


def main():
    J = json.loads((OUT / "forecasts.json").read_text())
    D = pickle.loads((OUT / "forecast_series.pkl").read_bytes())
    kept = pickle.loads((OUT / "forecast_inputs.pkl").read_bytes())
    p = load("nifty200")
    c, o = p.index["^NSEI"], kept["open"].to_numpy()
    C = c.to_numpy()
    X = features(c, p.index["^INDIAVIX"], kept["us"])
    F = {(x["target"], x["horizon"], x["model"]): x for x in J["forecasts"]}
    gap = {k: 0.0 for k in ("base", "logistic", "similar", "outcome", "log loss", "brier", "accuracy", "corrected", "trades", "ranges", "shares")}
    up = lambda k, a, b: gap.__setitem__(k, max(gap[k], float(np.max(np.abs(np.asarray(a) - np.asarray(b))))))
    first = int(np.argmax(np.isfinite(X).all(1))) + 756
    table = []
    for h, d in D["index"].items():
        ret = np.array([C[t + h] / o[t + 1] - 1 if t + h < len(C) else np.nan for t in range(len(C))])
        rows = d["rows"]
        up("outcome", ret[rows], d["ret"])
        for s in range(first, len(C), 21 * 9):                        # every ninth fitting
            tr = [i for i in range(s - h) if np.isfinite(X[i]).all() and np.isfinite(ret[i])]
            here = [i for i, t in enumerate(rows) if s <= t < s + 21]
            if not here:
                continue
            m, sd = X[tr].mean(0), X[tr].std(0)
            z = lambda a: np.clip((a - m) / sd, -4, 4)
            y = (ret[tr] > 0) * 1.0
            w = fit(z(X[tr]), y, len(tr) / 10)
            for i in here:
                q = z(X[rows[i]])
                up("base", y.mean(), d["base"][i])
                up("logistic", 1 / (1 + np.exp(-w[0] - q @ w[1:])), d["p"]["Logistic"][i])
                near = np.argsort(np.sqrt(((z(X[tr]) - q) ** 2).sum(1)), kind="stable")[:100]
                up("similar", y[near].mean() / 2 + y.mean() / 2, d["p"]["Similar days"][i])
        for t in range(0, len(rows), 97):                             # ranges: daily, all outcomes known at that close
            tr = [i for i in range(rows[t] - h + 1) if np.isfinite(X[i]).all() and np.isfinite(ret[i])]
            m, sd = X[tr].mean(0), X[tr].std(0)
            q = np.clip((X[rows[t]] - m) / sd, -4, 4)
            near = np.argsort(((np.clip((X[tr] - m) / sd, -4, 4) - q) ** 2).sum(1))[:100]
            up("ranges", np.percentile(ret[tr][near], [10, 50, 90]), d["range"][t])
        for name, pr in d["p"].items():
            x, y, b = F["NIFTY 50", h, name], d["y"], d["base"]
            ll = lambda q: np.array([-np.log(a if k else 1 - a) for a, k in zip(q, y)])
            g = ll(b) - ll(pr)
            up("log loss", g[:len(g) // (B := max(5, 3 * h)) * B].reshape(-1, B).mean(), x["gain"]["mean"])
            up("brier", np.mean((b - y) ** 2 - (pr - y) ** 2), x["brier_gain"])
            up("accuracy", np.mean([(a > .5) == bool(k) for a, k in zip(pr, y)]), x["right"])
            if np.any(g != 0):
                f = sm.OLS(g, np.ones(len(g))).fit(cov_type="HAC", cov_kwds={"maxlags": 3 * h})
                table.append({"forecast": f"{h}d {name}", "score here": x["gain"]["score"], "t, Newey-West": f.tvalues[0], "p luck": x["p_placebo_alone"]})
            # one part at a time, with its own entry, exit, charges and interest
            total, cash = np.zeros(len(C)), p.cash.to_numpy()
            buy, sell = (1.18 * (20 / 1e6 + 1.83e-5 + 1e-6) + k + 2e-4 for k in (2e-5, 5e-4))
            for t, e in zip(rows, pr - b):
                if abs(e) > 0.03:
                    side = 1 if e > 0 else -1
                    total[t + 1] += side * (C[t + 1] / o[t + 1] - 1)
                    for k in range(t + 2, t + h + 1):
                        total[k] += side * (C[k] / C[k - 1] - 1)
                    total[t + h] -= buy + sell - (buy if side > 0 else sell)
                    total[t + 1] -= buy if side > 0 else sell
                    if side > 0:
                        total[t + 1:t + h + 1] -= cash[t + 1:t + h + 1]
            got = next(v for v in J["money"] if v["what"] == f"NIFTY {h}d {name}")
            up("trades", total[rows[0] + 1:].mean() / h * 247, got["yearly"])
    s, x = D["shares"], F["shares", 20, "Share ranking"]
    g = []
    for q, y in zip(s["P"], s["y"]):
        k = np.isfinite(q) & np.isfinite(y)
        g.append(np.log(2) + np.mean(np.where(y[k] == 1, np.log(q[k]), np.log(1 - q[k]))))
    up("shares", np.mean(np.reshape(g[:len(g) // 12 * 12], (-1, 12))), x["gain"]["mean"])
    table.append({"forecast": "shares 20d", "score here": x["gain"]["score"], "t, Newey-West": sm.OLS(np.array(g), np.ones(len(g))).fit(cov_type="HAC", cov_kwds={"maxlags": 12}).tvalues[0], "p luck": x["p_placebo_alone"]})
    L = list(F.values())
    up("corrected", multipletests([v["gain"]["p"] for v in L], method="holm")[1], [v["p_loss"] for v in L])
    up("corrected", multipletests([v["p_placebo_alone"] for v in L], method="holm")[1], [v["p_placebo"] for v in L])
    runs = [r for f in sorted((OUT / "placebos").glob("*.pkl")) for r in pickle.loads(f.read_bytes())]
    worst = 0
    for k, v in F.items():
        real = np.mean(g) if k[2] == "Share ranking" else None
        if k[0] == "NIFTY 50" and k[2] in D["index"][k[1]]["p"]:
            d = D["index"][k[1]]
            pr = d["p"][k[2]]
            real = np.mean(np.where(d["y"] == 1, np.log(pr / d["base"]), np.log((1 - pr) / (1 - d["base"]))))
        if real is not None:
            worst = max(worst, abs((1 + sum(r[k]["gain"] >= real - 1e-15 for r in runs)) / (1 + len(runs)) - v["p_placebo_alone"]))
    print("largest differences:", {k: f"{v:.1e}" for k, v in gap.items()}, "luck p:", worst)
    print(pd.DataFrame(table).set_index("forecast").round(3).to_string())


if __name__ == "__main__":
    main()

"""python -m quantx {build,fetch,research,paper,serve}"""
import argparse
import json

from .universe import DEFAULT, UNIVERSES


def main() -> None:
    ap = argparse.ArgumentParser(prog="quantx")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build", help="compile the C++ engine, run its tests and benchmark")
    f = sub.add_parser("fetch", help="download daily data")
    f.add_argument("--years", type=int, default=10)
    sub.add_parser("research", help="run every strategy through walk-forward validation")
    p = sub.add_parser("paper", help="advance the paper account over real bars")
    p.add_argument("--reset", type=int, metavar="SESSIONS", help="restart, this many sessions before the latest bar")
    p.add_argument("--steps", type=int, default=0)
    p.add_argument("--universe", choices=UNIVERSES, default=DEFAULT)
    s = sub.add_parser("serve", help="run the API and dashboard")
    s.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()

    if a.cmd == "build":
        from .engine import build
        build()
    elif a.cmd == "fetch":
        from .data import fetch
        m = fetch(a.years)
        bad = {k: v["error"] for k, v in m["files"].items() if "error" in v}
        print(f"{len(m['files']) - len(bad)} series saved, {m['corrections']} bars corrected against NSE, {len(bad)} failed", bad or "")
    elif a.cmd == "research":
        from .research import run
        run()
    elif a.cmd == "paper":
        from .data import load
        from .paper import PaperDesk
        desk = PaperDesk(load(a.universe))
        if a.reset is not None:
            desk.reset(a.reset)
        for _ in range(a.steps):
            if not desk.step():
                break
        print(json.dumps(desk.summary(), indent=1))
    else:
        import uvicorn
        uvicorn.run("quantx.api:app", host="127.0.0.1", port=a.port)

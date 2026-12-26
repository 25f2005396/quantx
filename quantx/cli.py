"""python -m quantx {build,fetch,research,paper,report,provider,password,serve,open}"""
import argparse
import json

from .universe import DEFAULT, UNIVERSES


def serve(port: int) -> None:
    import uvicorn
    uvicorn.run("quantx.api:app", host="127.0.0.1", port=port, proxy_headers=False)


def launch(port: int = 8000) -> None:
    """What the desktop icon runs. A second click only opens another browser tab."""
    import time
    import webbrowser
    from threading import Thread

    import httpx
    url = f"http://localhost:{port}"

    def running() -> bool:
        try:
            return "live_trading" in httpx.get(url + "/api/status", timeout=20, trust_env=False).text
        except httpx.HTTPError:
            return False

    def show():
        for _ in range(120):
            if running():
                webbrowser.open(url)
                return
            time.sleep(0.5)
    if running():
        webbrowser.open(url)
        return
    print("QuantX is starting. Your browser will open in a few seconds.\nKeep this window open while you use QuantX. Close it to stop.\n")
    Thread(target=show, daemon=True).start()
    serve(port)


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
    sub.add_parser("report", help="research every asset class on free public data and write the daily report")
    q = sub.add_parser("provider", help="test the price source and compare it with NSE's closes; reads prices only")
    q.add_argument("symbols", nargs="*", default=["RELIANCE", "TCS", "HDFCBANK"])
    s = sub.add_parser("serve", help="run the API and dashboard")
    s.add_argument("--port", type=int, default=8000)
    sub.add_parser("password", help="choose the sign-in password for phones or a server")
    sub.add_parser("open", help="start QuantX if needed and show it in the browser")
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
    elif a.cmd == "report":
        from .intel import report
        r = report.build()
        print(f"Saved {report.save(r)}")
        print(", ".join(f"{v} {k}" for k, v in sorted(r["counts"].items())), *r["alerts"], sep="\n  ")
    elif a.cmd == "provider":
        from .intel import providers, sources
        from .intel.bonds import read_zip
        from .intel.report import CASH_FILE
        f = sources.Fetcher()
        p = providers.connect(f=f)
        day, d = sources.latest_session_file(f, "nse_cash", CASH_FILE)
        nse = read_zip(d.content)
        print(f"{p.name}, against NSE closes of {day:%d %b %Y}")
        for x in providers.compare(p.quotes(a.symbols), nse[nse["SctySrs"] == "EQ"].set_index("TckrSymb")["ClsPric"].astype(float)):
            gap = "no official close" if x["gap"] is None else f"{x['gap']:+.2%} from the close"
            print(f"  {x['symbol']}: {x['last']:,.2f}, bid {x['bid'] or 'none'}, ask {x['ask'] or 'none'}, {gap}, traded {x['traded_at'][:19]} ({x['status']}){' SUSPECT' if x['suspect'] else ''}")
    elif a.cmd == "password":
        from getpass import getpass
        from . import access
        first = getpass(f"New password, at least {access.MIN_LENGTH} characters: ")
        if len(first) < access.MIN_LENGTH or first != getpass("Type it again: "):
            raise SystemExit("Not saved: the password is too short, or the two are different.")
        access.set_password(first)
        print("Saved. Every device must sign in again.")
    elif a.cmd == "open":
        launch()
    else:
        serve(a.port)

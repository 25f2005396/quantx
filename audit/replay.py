"""Replay the NIFTY 200 desk in a temporary folder with and without the filter. Never touches data/."""
import sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from quantx import data; from quantx.agents import Limits; from quantx.paper import PaperDesk
n, mt = int(sys.argv[1]), float(sys.argv[2]); d = PaperDesk(data.load("nifty200"), path=Path(tempfile.mkdtemp()) / "x.db", limits=Limits(min_t=mt)); d.reset(n)
while d.step(): pass
s = d.summary(); a = d.analytics(); print(f"sessions {n}, min_t {mt}: return {s['return']:+.1%}, closed {s['trades_closed']}, realised {s['realised_pnl']:,.0f}, fees {s['fees']:,.0f}, killed {s['killed']}, maxDD {a['stats']['max_drawdown']:.1%}, free basket {a['curve']['benchmark'][-1]-1:+.1%}")

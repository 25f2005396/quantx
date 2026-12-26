import numpy as np

from conftest import make_panel
from quantx.intel import report
from quantx.scanner import Scanner


def test_a_share_without_todays_price_does_not_blank_the_pattern_tests():
    p = make_panel()
    whole = Scanner(p)
    t = len(p.dates) - 1
    costs = [whole.cost(s, t) for s in p.symbols if p.member[s].iloc[t]]
    assert np.isfinite(costs).all() and whole.typical_cost(t) == np.median(costs)   # complete days are as before

    for x in (p.open, p.high, p.low, p.close, p.volume, p.turnover):
        x.iloc[-1, x.columns.get_loc("S00")] = np.nan
    gap = Scanner(p)
    assert np.isnan(gap.cost("S00", t))
    assert np.isclose(gap.typical_cost(t), np.median([gap.cost(s, t) for s in p.symbols if p.member[s].iloc[t] and s != "S00"]))
    assert not any("nan" in a.costs for a in report.swing(p, gap, {"status": "current"})["assessments"])

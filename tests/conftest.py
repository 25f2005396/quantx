import numpy as np
import pandas as pd
import pytest

from quantx.data import INDICES, Panel


def make_panel(days=900, names=12, seed=3) -> Panel:
    """Synthetic market with one common factor. Tests never touch the network or data/."""
    g = np.random.default_rng(seed)
    d = pd.bdate_range("2019-01-01", periods=days, name="date")
    s = [f"S{i:02d}" for i in range(names)]
    f = g.normal(4e-4, 0.009, days)
    r = f[:, None] + g.normal(1e-4, 0.013, (days, names))
    # S03 and S06 track S00 with a mean-reverting gap, so the pairs strategy has something to find.
    for j in (3, 6):
        gap = np.zeros(days)
        for i in range(1, days):
            gap[i] = 0.85 * gap[i - 1] + g.normal(0, 0.008)
        r[:, j] = r[:, 0] + np.diff(gap, prepend=0)
    c = pd.DataFrame(100 * np.exp(np.cumsum(r, 0)), d, s)
    o = c.shift(1).fillna(100) * np.exp(g.normal(0, 0.003, c.shape))
    hi, lo = np.maximum(o, c) * (1 + abs(g.normal(0, 0.004, c.shape))), np.minimum(o, c) * (1 - abs(g.normal(0, 0.004, c.shape)))
    v = pd.DataFrame(g.lognormal(14, 0.5, c.shape), d, s)
    # Membership changes and one delisting: S09 leaves at 600 and stops trading at 620.
    inside = pd.DataFrame(True, d, s)
    inside.iloc[600:, 9] = inside.iloc[:400, 10] = inside.iloc[500:, 11] = False
    for x in (o, hi, lo, c, v):
        x.iloc[620:, 9] = np.nan
    ix = pd.DataFrame({k: 10_000 * np.exp(np.cumsum(f)) for k in INDICES}, d)
    return Panel(o, hi, lo, c, v, v * c, inside, pd.Series(["A", "B", "C"] * (names // 3), s), ix)


@pytest.fixture(scope="session")
def panel():
    return make_panel()

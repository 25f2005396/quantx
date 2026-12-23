import numpy as np
import pytest

from quantx import options as o

A = (100.0, 105.0, 0.75, 0.05, 0.25, 0.02)


def test_reference_value():
    # Hull, Options Futures and Other Derivatives: S=42 K=40 r=10% vol=20% T=0.5
    assert o.black_scholes(42, 40, 0.5, 0.1, 0.2) == pytest.approx(4.76, abs=0.005)
    assert o.black_scholes(42, 40, 0.5, 0.1, 0.2, call=False) == pytest.approx(0.81, abs=0.005)


def test_put_call_parity():
    S, K, T, r, s, q = A
    assert o.black_scholes(*A) - o.black_scholes(*A, call=False) == pytest.approx(S * np.exp(-q * T) - K * np.exp(-r * T))


@pytest.mark.parametrize("call", [True, False])
def test_methods_agree(call):
    bs = o.black_scholes(*A, call=call)
    assert o.binomial(*A, call=call, steps=1000) == pytest.approx(bs, abs=0.01)
    mc, se = o.monte_carlo(*A, call=call)
    assert abs(mc - bs) < 4 * se


def test_american_put_premium():
    a = (100, 110, 1, 0.08, 0.2)
    assert o.binomial(*a, call=False, american=True) > o.binomial(*a, call=False) + 0.1
    assert o.binomial(*a, american=True) == pytest.approx(o.binomial(*a))  # no dividends: never exercise a call early


@pytest.mark.parametrize("call", [True, False])
def test_greeks_match_finite_differences(call):
    S, K, T, r, s, q = A
    f = lambda **k: float(o.black_scholes(**({"S": S, "K": K, "T": T, "r": r, "sigma": s, "q": q, "call": call} | k)))
    g, h = o.greeks(*A, call=call), 1e-4
    assert g["delta"] == pytest.approx((f(S=S + h) - f(S=S - h)) / (2 * h), rel=1e-5)
    assert g["gamma"] == pytest.approx((f(S=S + .01) - 2 * f() + f(S=S - .01)) / 1e-4, rel=1e-4)
    assert g["vega"] == pytest.approx((f(sigma=s + h) - f(sigma=s - h)) / (2 * h) / 100, rel=1e-5)
    assert g["rho"] == pytest.approx((f(r=r + h) - f(r=r - h)) / (2 * h) / 100, rel=1e-5)
    assert g["theta"] == pytest.approx(-(f(T=T + h) - f(T=T - h)) / (2 * h) / 365, rel=1e-5)


def test_implied_vol():
    S, K, T, r, s, q = A
    assert o.implied_vol(float(o.black_scholes(*A)), S, K, T, r, q) == pytest.approx(s, abs=1e-7)
    assert np.isnan(o.implied_vol(S + 1, S, K, T, r, q))


H = dict(v0=0.05, kappa=1.5, theta=0.04, xi=0.6, rho=-0.7)


def test_heston_matches_simulation():
    for K in (85.0, 115.0):
        mc, se = o.heston_mc(100, K, 0.75, 0.05, **H)
        assert abs(o.heston(100, K, 0.75, 0.05, **H)[0] - mc) < 4 * se + 0.02


def test_heston_reduces_to_black_scholes():
    p = o.heston(100, 95, 1, 0.05, 0.04, 2, 0.04, 1e-3, 0)[0]
    assert p == pytest.approx(o.black_scholes(100, 95, 1, 0.05, 0.2), abs=1e-4)


def test_iron_condor_limits():
    legs = [dict(kind="put", strike=90, qty=1), dict(kind="put", strike=95, qty=-1), dict(kind="call", strike=105, qty=-1), dict(kind="call", strike=110, qty=1)]
    r = o.strategy(legs, 100, 0.1, 0.05, 0.2)
    assert r["premium"] < 0 and r["max_profit"] == pytest.approx(-r["premium"])
    assert r["max_loss"] == pytest.approx(-5 - r["premium"]) and len(r["breakevens"]) == 2
    assert o.strategy([dict(kind="call", strike=100, qty=-1)], 100, 0.1, 0.05, 0.2)["max_loss"] is None

import subprocess

import pytest

from quantx import BUILD, engine as e

pytestmark = pytest.mark.skipif(not e.LIB.exists(), reason="run `python -m quantx build` first")


def test_cpp_suite():
    exe = BUILD / ("test_book.exe" if e.WIN else "test_book")
    out = subprocess.run([exe], capture_output=True, text=True)
    assert out.returncode == 0, out.stdout


def test_bindings():
    b = e.OrderBook(100, 100)
    a = b.submit(e.SELL, e.LIMIT, 150, 10)
    b.submit(e.SELL, e.LIMIT, 151, 10)
    r = b.submit(e.BUY, e.LIMIT, 151, 12)
    assert r["status"] == "filled" and b.trades() == [(150, 10, 0), (151, 2, 0)] and b.trades() == []
    assert not b.cancel(a["id"]) and b.best(e.BUY) is None and b.best(e.SELL) == 151
    assert b.depth(e.SELL) == [{"price": 151, "qty": 8, "orders": 1}]
    assert b.submit(e.BUY, e.LIMIT, 1, 1)["status"] == "rejected"
    with pytest.raises(ValueError):
        b.submit(7, e.LIMIT, 150, 1)
    with pytest.raises(ValueError):
        e.OrderBook(0, 0)
    with pytest.raises(ValueError):
        e.OrderBook(-5, 100)
    p = b.submit(e.BUY, e.POST_ONLY, 140, 5)
    assert b.modify(p["id"], 151, 5)["status"] == "rejected" and b.trades() == [] and b.best(e.BUY) == 140
    assert b.submit(e.BUY, e.LIMIT, 140, 10**13)["status"] == "rejected"


def test_simulated_market_is_reproducible_and_uncrossed():
    a, b = e.snapshot(5, 1500), e.snapshot(5, 1500)
    assert a == b and a["stats"]["trades"] > 50 and a["bids"][0]["price"] < a["asks"][0]["price"]


def test_impact_grows_with_size():
    r = e.execution_study(sizes=(50, 800), slices=(1,), seeds=12)
    assert r[1]["cost"] > r[0]["cost"] > 0

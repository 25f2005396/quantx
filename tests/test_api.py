import pytest
from fastapi.testclient import TestClient

from quantx import api, universe
from quantx.paper import PaperDesk
from quantx.scanner import Scanner


@pytest.fixture
def client(panel, tmp_path, monkeypatch):
    sc = Scanner(panel)
    desks = {}
    for slug, u in universe.UNIVERSES.items():
        d = object.__new__(api.Desk)
        d.u, d.p, d.sc, d.lock = u, panel, sc, api.Lock()
        d.paper = PaperDesk(panel, sc, tmp_path / f"{slug}.db")
        desks[slug] = d
    monkeypatch.setattr(api, "_desks", desks)
    return TestClient(api.app, base_url="http://localhost", client=("127.0.0.1", 5000))   # no lifespan, so real data is never opened


def test_each_universe_has_its_own_account(client):
    head = {"X-QuantX": "1"}
    before = client.get("/api/paper?universe=nifty50").json()["date"]
    assert client.post("/api/paper/step?universe=nifty200", json={"n": 3}, headers=head).json() == {"advanced": 3}
    assert client.get("/api/paper?universe=nifty50").json()["date"] == before
    assert client.get("/api/paper").json()["date"] > before   # the default universe is the one that moved
    client.post("/api/paper/kill?universe=nifty50", headers=head)
    assert client.get("/api/paper?universe=nifty50").json()["killed"] and not client.get("/api/paper").json()["killed"]


def test_account_on_the_wrong_calendar_reports_a_conflict(client, monkeypatch):
    monkeypatch.setattr(PaperDesk, "calendar_problem", lambda self: "This account is broken.")
    r = client.post("/api/paper/step", json={"n": 1}, headers={"X-QuantX": "1"})
    assert r.status_code == 409 and r.json()["detail"] == "This account is broken."


def test_bad_requests_are_refused(client):
    assert client.get("/api/market?universe=../secrets").status_code == 422
    assert client.post("/api/paper/step", json={"n": 1}).status_code == 403


def test_market_names_its_universe(client):
    assert client.get("/api/market?universe=nifty50").json()["universe"] == "NIFTY 50"
    assert client.get("/api/market").json()["universe"] == "NIFTY 200"

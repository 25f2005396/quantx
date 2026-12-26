"""Who may use the dashboard, and the update button. No real password file, network listener or download is used."""
import time

import pytest
from fastapi.testclient import TestClient

from quantx import access, api, site

HEAD = {"X-QuantX": "1"}
GOOD = "only-for-this-test"


def device(ip="192.168.1.7", host="http://192.168.1.5:8000"):
    return TestClient(api.app, base_url=host, client=(ip, 5000), follow_redirects=False)


@pytest.fixture
def on(tmp_path, monkeypatch):
    monkeypatch.setattr(access, "FILE", tmp_path / "phone.json")
    monkeypatch.setattr(access, "_server", object())
    monkeypatch.setattr(access, "_address", "http://192.168.1.5:8000")
    monkeypatch.setattr(access, "_failed", [])
    access.set_password(GOOD)


def test_nothing_is_shown_while_phone_access_is_off(on, monkeypatch):
    monkeypatch.setattr(access, "_server", None)
    c = device()
    assert [c.get(u).status_code for u in ("/", "/app.js", "/api/update", "/docs")] == [403] * 4
    assert c.post("/login", data={"password": GOOD}).status_code == 403


def test_a_phone_must_sign_in(on):
    c = device()
    assert c.get("/api/update").status_code == 401 and "Password" in c.get("/").text
    assert c.post("/api/paper/kill", headers=HEAD).status_code == 401
    assert c.post("/login", data={"password": "wrong"}).status_code == 401
    r = c.post("/login", data={"password": GOOD})
    assert r.status_code == 303 and "HttpOnly" in r.headers["set-cookie"] and "SameSite=strict" in r.headers["set-cookie"]
    assert c.get("/api/update").status_code == 200
    assert c.post("/api/phone", json={"on": False}, headers=HEAD).status_code == 403     # only the computer may
    access.set_password("another-long-one")
    assert c.get("/api/update").status_code == 401                                       # signed out everywhere


def test_a_forged_or_expired_pass_is_refused(on):
    past, future = str(int(time.time()) - 5), str(int(time.time()) + 999)
    for pass_ in ("", "x", f"{future}.", f"{future}.{'0' * 64}", f"{future}.é", f"{past}.{access._sign(access._saved()['key'], past)}", "²."):
        assert not access._signed_in(pass_)
    assert access._signed_in(f"{future}.{access._sign(access._saved()['key'], future)}")


def test_guessing_is_slowed_even_for_the_right_password(on):
    c = device()
    assert [c.post("/login", data={"password": "no"}).status_code for _ in range(6)] == [401] * 5 + [429]
    assert device("192.168.1.8").post("/login", data={"password": GOOD}).status_code == 429
    assert c.post("/login", content=b"x" * 5000).status_code == 413


def test_the_password_is_not_stored(on):
    assert GOOD not in access.FILE.read_text()


def test_another_site_cannot_pose_as_this_computer(on):
    assert device("127.0.0.1", "http://localhost:8000").get("/api/update").status_code == 200
    assert device("127.0.0.1", "http://evil.example:8000").get("/api/update").status_code == 401
    assert device("192.168.1.7", "http://localhost:8000").get("/api/update").status_code == 401


def test_a_password_is_needed_before_turning_on(tmp_path, monkeypatch):
    monkeypatch.setattr(access, "FILE", tmp_path / "phone.json")
    monkeypatch.setattr(access, "turn_on", lambda *_: pytest.fail("must not listen"))
    c = device("127.0.0.1", "http://localhost:8000")
    assert c.post("/api/phone", json={"on": True}, headers=HEAD).status_code == 422
    assert c.post("/api/phone", json={"on": True, "password": "short"}, headers=HEAD).status_code == 422
    assert not access.FILE.exists()


def finish():
    assert api._building.acquire(timeout=5), "the update did not end"      # held until the very end
    api._building.release()
    assert not api._update["running"]


def test_update_runs_each_step_and_reopens_the_data(monkeypatch):
    ran, desks = [], {"nifty200": 1}
    monkeypatch.setattr(api, "_desks", desks)
    monkeypatch.setattr(api, "_run", ran.append)
    c = device("127.0.0.1", "http://localhost:8000")
    assert c.post("/api/update").status_code == 403
    assert c.post("/api/update", headers=HEAD).status_code == 202
    finish()
    assert ran == ["fetch", "research", "report"] and not desks and c.get("/api/update").json()["error"] == ""


def test_a_failed_update_says_so_and_can_be_tried_again(monkeypatch):
    def fail(command):
        raise RuntimeError("no internet")
    monkeypatch.setattr(api, "_run", fail)
    c = device("127.0.0.1", "http://localhost:8000")
    for _ in range(2):
        assert c.post("/api/update", headers=HEAD).status_code == 202
        finish()
        assert c.get("/api/update").json()["error"] == "no internet"
    api._building.acquire()
    try:
        assert c.post("/api/update", headers=HEAD).status_code == 409
    finally:
        api._building.release()


def test_a_request_through_a_proxy_is_not_the_owner(on):
    c = device("127.0.0.1", "http://localhost:8000")
    for h in access.FORWARDED:
        assert c.get("/api/update", headers={h: "203.0.113.9"}).status_code == 401


def test_a_refused_device_sees_a_page_not_code(on, monkeypatch):
    monkeypatch.setattr(access, "_server", None)
    assert "<h1>" in device().get("/").text and device().get("/api/update").json()["detail"]


@pytest.fixture
def server(on, monkeypatch):
    """Behind an HTTPS proxy on a public name, with phone access off."""
    monkeypatch.setattr(access, "_server", None)
    monkeypatch.setattr(site, "URL", "https://quantx.example")


def test_on_a_server_only_the_public_pages_are_open(server):
    c = device("127.0.0.1", "https://quantx.example")
    assert [c.get(p).status_code for p in ("/", "/privacy.html", "/terms.html", "/robots.txt", "/sitemap.xml", "/css/base.css")] == [200] * 6
    assert [c.get(p).status_code for p in ("/app.html", "/api/market", "/api/report", "/api/paper", "/api/phone")] == [401] * 5
    assert c.post("/api/paper/kill", headers=HEAD).status_code == 401 and c.post("/").status_code == 401
    r = c.post("/login", data={"password": GOOD})
    assert r.status_code == 303 and "Secure" in r.headers["set-cookie"] and c.get("/api/update").status_code == 200
    assert c.post("/api/phone", json={"on": True}, headers=HEAD).status_code == 403


def test_on_a_server_nobody_is_the_owner(server):
    for host in ("http://localhost:8000", "http://127.0.0.1:8000", "https://other.example"):
        assert device("127.0.0.1", host).get("/api/update").status_code == 403


def test_a_server_describes_itself_to_search_engines(server):
    c = device("127.0.0.1", "https://quantx.example")
    r = c.get("/terms.html")
    assert '<link rel="canonical" href="https://quantx.example/terms.html">' in r.text and "x-robots-tag" not in r.headers
    assert r.headers["strict-transport-security"] and "noindex" in c.get("/app.html").headers["x-robots-tag"]
    assert "https://quantx.example/privacy.html" in c.get("/sitemap.xml").text and "app.html" not in c.get("/sitemap.xml").text
    assert "Disallow: /app.html" in c.get("/robots.txt").text


@pytest.mark.parametrize("bad", ["http://quantx.example", "quantx.example", "https://a@quantx.example", "https://quantx.example/path"])
def test_a_wrong_production_address_stops_the_start(bad):
    with pytest.raises(ValueError):
        site.read_url(bad)
    assert site.read_url("https://quantx.example/") == "https://quantx.example"

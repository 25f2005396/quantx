import re
import time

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


def test_companies_are_named_for_search(client, tmp_path, monkeypatch):
    (tmp_path / "nifty200.csv").write_text("Company Name,Industry,Symbol\nReliance Industries Ltd.,Energy,RELIANCE\n")
    monkeypatch.setattr(api, "DATA", tmp_path)
    assert client.get("/api/companies").json() == {"RELIANCE": "Reliance Industries Ltd."}


def test_every_page_serves_with_every_file_and_link_it_uses(client):
    for page in ("/", "/app.html", "/privacy.html", "/terms.html", "/404.html"):
        html = client.get(page).text
        used = [x for x in re.findall(r'(?:src|href)="([^"#]+)"', html) if not x.startswith("http")]
        assert used and [x for x in used if client.get(x).status_code != 200] == []
        ids = set(re.findall(r'id="([^"]+)"', client.get("/").text))
        assert {x.split("#")[1] for x in re.findall(r'href="(/#[^"]+)"', html)} <= ids
    for script in ("app", "pages", "simulator", "core", "landing", "site"):
        for x in re.findall(r"from '\./([\w.]+)'", client.get(f"/js/{script}.js").text):
            assert client.get(f"/js/{x}").status_code == 200


def test_every_page_in_the_menu_exists(client):
    app, pages = client.get("/js/app.js").text, client.get("/js/pages.js").text
    menu = re.findall(r"'(\w+)'", re.search(r"const NAV = (.*);", app)[1])
    listed = set(re.findall(r"^  (\w+): \{", pages, re.M))
    built = set(re.findall(r"^  async (\w+)\(", pages, re.M))
    assert listed == built and {x for x in menu if x.islower()} >= listed - {"stock"}
    assert set(re.findall(r"app\.html#(\w+)", client.get("/").text)) <= listed


def test_public_pages_have_their_own_title_and_description(client):
    pages = [client.get(p).text for p in ("/", "/app.html", "/privacy.html", "/terms.html", "/404.html")]
    for find in (r"<title>(.+?)</title>", r'<meta name="description" content="(.+?)">'):
        assert len({re.search(find, h)[1] for h in pages}) == len(pages)
    assert all(len(re.findall(r"<h1[ >]", h)) == 1 for h in pages)


def test_colours_come_from_the_theme(client):
    """A colour written outside the tokens would stay the same in both themes."""
    for css in ("app", "landing"):
        assert re.findall(r"#[0-9a-fA-F]{3,8}(?=[;\s}])", re.sub(r"[^{}]+\{", "{", client.get(f"/css/{css}.css").text)) == []
    for js in ("pages", "simulator", "app", "landing", "charts", "core"):
        assert re.findall(r"""["'(]#[0-9a-fA-F]{6}\b""", client.get(f"/js/{js}.js").text) == []


def test_an_unknown_address_is_a_real_404(client):
    r = client.get("/nothing/here")
    assert r.status_code == 404 and "Page not found" in r.text and client.get("/api/nothing").json()["detail"]
    assert client.get("/api/nothing").status_code == 404
    assert [client.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")] == [404] * 3


def test_answers_carry_security_headers(client):
    for path in ("/", "/app.html", "/api/market", "/missing", "/js/app.js"):
        h = client.get(path).headers
        assert "script-src 'self';" in h["content-security-policy"] and "frame-ancestors 'none'" in h["content-security-policy"]
        assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY" and h["referrer-policy"] == "no-referrer"
        assert "noindex" in h["x-robots-tag"] and "strict-transport-security" not in h      # a personal computer: not indexed, no HTTPS
        assert "access-control-allow-origin" not in h
    assert client.get("/api/market").headers["cache-control"] == "no-store"
    assert client.get("/robots.txt").text == "User-agent: *\nDisallow: /\n" and client.get("/sitemap.xml").status_code == 404


def test_no_script_is_written_inside_a_page(client):
    """The security policy blocks inline scripts, so one would silently not run."""
    for p in ("/", "/app.html", "/privacy.html", "/terms.html", "/404.html"):
        h = client.get(p).text
        assert not re.search(r"<script(?![^>]*src=)", h) and not re.search(r"\son\w+=", h)


def test_errors_do_not_name_files(client, monkeypatch):
    quiet = TestClient(api.app, base_url="http://localhost", client=("127.0.0.1", 5000), raise_server_exceptions=False)
    for error, code in ((FileNotFoundError(2, "No such file", r"C:\Users\someone\secret.csv"), 503), (RuntimeError(r"C:\Users\someone\code.py"), 500)):
        def fail(*_, **__):
            raise error
        monkeypatch.setattr(api.market, "overview", fail)
        r = quiet.get("/api/market")
        assert r.status_code == code and "someone" not in r.text and r.headers["x-frame-options"] == "DENY"
    assert api._plain(f"cannot open {api.ROOT / 'data' / 'x.csv'}") in (r"cannot open \data\x.csv", "cannot open /data/x.csv")


@pytest.mark.parametrize("path", ["/api/book?events=5", "/api/book?seed=-1", "/api/book?seed=99999999999", "/api/audit?symbol=" + "A" * 31])
def test_out_of_range_questions_are_refused(client, path):
    assert client.get(path).status_code == 422


def test_bad_option_figures_and_large_bodies_are_refused(client):
    good, head = {"spot": 100, "strike": 100, "days": 30, "vol": 0.2}, {"X-QuantX": "1", "Content-Type": "application/json"}
    assert client.post("/api/options", json=good, headers=head).status_code == 200
    for bad in ('{"spot": NaN, "strike": 100, "days": 30, "vol": 0.2}', '{"spot": 100, "strike": 100, "days": 30, "vol": 0.2, "legs": [{"kind": "call", "strike": Infinity, "qty": 1}]}'):
        assert client.post("/api/options", content=bad, headers=head).status_code == 422
    assert client.post("/api/options", content=b"x" * 70_000, headers=head).status_code == 413


def test_a_search_cannot_change_the_audit_query(client):
    r = client.get("/api/audit", params={"symbol": "X' or '1'='1"})
    assert r.status_code == 200 and r.json()["entries"] == []


def test_the_landing_page_reads_without_scripts(client):
    """Its words are in the page itself, and its figures are not: those come only from stored research."""
    html, js = client.get("/").text, client.get("/js/landing.js").text
    assert html.count("<article") == 3 and html.count('href="/app.html#') >= 15 and html.count(">Planned<") == 5
    for text in ("You can stop at any step. Nothing asks you to trade.", "Your portfolio", "Limits of forecasts", "Practice and monitor"):
        assert text in html
    assert not re.search(r"51\.\d%|2,4\d\d", html + js)


def test_the_simulator_from_request_to_order(client, panel, tmp_path, monkeypatch):
    from quantx import simulator
    from quantx.sim import traded
    runner = simulator.Runner(simulator.Store(tmp_path / "sims.db"), tmp_path / "sims")

    class Here:
        __enter__, __exit__, map = lambda s: s, lambda s, *_: None, staticmethod(map)
    monkeypatch.setattr(runner, "_pool", Here)
    monkeypatch.setattr(api, "_runner", runner)
    monkeypatch.setattr(simulator, "_market", lambda slug, data: (panel, traded.plain(panel)))
    monkeypatch.setattr(simulator, "fingerprint", lambda: "made-up")
    monkeypatch.setattr(simulator, "DATA", tmp_path)      # no published test here, so only fixed settings can be run
    simulator._cut.cache_clear()
    x = client.get("/api/simulator").json()
    assert [s["name"] for s in x["strategies"]][0] == "momentum" and x["strategies"][0]["walk_from"] is None and "Update data" in x["strategies"][0]["why_not"] and x["runs"] == []
    head = {"X-QuantX": "1"}
    q = {"strategy": "momentum", "setting": "1", "shares": ["s01", " S02 ", "S04"], "capital": 1e6}
    assert client.post("/api/simulator", json=q).status_code == 403
    for bad in ({"strategy": "nothing"}, {"capital": 5}, {"delay": 0}, {"setting": "x"}, {"first": "soon"}, {"shares": ["NOPE"]}, {"setting": "walk"}):
        assert client.post("/api/simulator", json=q | bad, headers=head).status_code == 422, bad
    assert client.get("/api/simulator").json()["runs"] == []
    r = client.post("/api/simulator", json=q, headers=head)
    assert r.status_code == 202 and r.json() == {"run": 1, "again": False}
    for _ in range(600):
        if not client.get("/api/simulator/job").json()["running"] and not runner.busy.locked():
            break
        time.sleep(0.05)
    x = client.get("/api/simulator/runs/1").json()
    assert x["state"] == "done" and x["result"]["same"]["agree"] and x["untouched"] and x["tried"] == 1 and x["choices"].startswith("Fixed setting") and x["request"]["shares"] == ["S01", "S02", "S04"]
    o = client.get("/api/simulator/runs/1/orders?share=s01").json()
    assert o["rows"] and {i["symbol"] for i in o["rows"]} == {"S01"} and o["rows"][0]["steps"]
    assert client.get("/api/simulator/runs/1/trades?state=won&worst=true").status_code == 200
    assert client.get("/api/simulator/runs/7").status_code == 404 and client.get("/api/simulator/runs/7/orders").status_code == 404 and client.get("/api/simulator/runs/1/secrets").status_code == 422
    assert client.post("/api/simulator", json=q, headers=head).json() == {"run": 1, "again": True}
    assert client.post("/api/simulator/stop", headers=head).status_code == 409
    monkeypatch.setitem(api._update, "running", True)
    assert client.post("/api/simulator", json=q | {"setting": "2"}, headers=head).status_code == 409

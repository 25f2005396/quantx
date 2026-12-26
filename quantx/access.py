"""Who may open the dashboard. This computer always may. Other devices on the same Wi-Fi may only while the owner
has phone access switched on, and only after signing in with the password the owner chose.

The main server listens on 127.0.0.1 alone. Phone access is a second listener on the Wi-Fi address, started and
stopped from the dashboard and never remembered, because a laptop also joins networks its owner does not control.
The link is plain HTTP, so the page asks for a password used nowhere else.

On a server with a production address (see site.py) there is no owner at the keyboard: everyone signs in.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import ipaddress
import json
import os
import secrets
import socket
import time
from pathlib import Path
from threading import Lock, Thread
from urllib.parse import parse_qs

import uvicorn
from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from . import site

FILE = Path.home() / ".quantx" / "phone.json"     # outside the project, so it is never committed
COOKIE, DAYS = "quantx", 30
FORWARDED = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip", "via")
MIN_LENGTH, TRIES, WAIT = 10, 5, 300
_failed: list[float] = []      # recent wrong passwords, from every device together
_lock = Lock()
_server: uvicorn.Server | None = None
_address = ""


def _hash(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1).hex()


def _saved() -> dict | None:
    return json.loads(FILE.read_text()) if FILE.exists() else None


def set_password(password: str) -> None:
    """Store a salted hash. The new signing key signs out every device."""
    salt = secrets.token_bytes(16)
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"salt": salt.hex(), "hash": _hash(password, salt), "key": secrets.token_hex(32)}))
    os.replace(tmp, FILE)


def _sign(key: str, until: str) -> str:
    return hmac.new(bytes.fromhex(key), until.encode(), "sha256").hexdigest()


def _signed_in(cookie: str) -> bool:
    s, (until, _, mark) = _saved(), cookie.partition(".")
    return bool(s and until.isdecimal() and until.isascii() and int(until) > time.time() and hmac.compare_digest(mark.encode(), _sign(s["key"], until).encode()))


def is_owner(request: Request) -> bool:
    """On this computer, and asked for by its own name: another website cannot pose as it by pointing its name here.
    A request passed on by a proxy comes from this computer too, but the person asking is somewhere else."""
    if site.URL or any(h in request.headers for h in FORWARDED):
        return False
    host = request.headers.get("host", "").rsplit(":", 1)[0]
    try:
        return ipaddress.ip_address(request.client.host).is_loopback and host in ("localhost", "127.0.0.1")
    except (ValueError, AttributeError):
        return False


_TOP = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex"><title>{}</title>
<style>:root{{{{color-scheme:light;--p:#f5f7fa;--s:#fff;--i:#0e1726;--j:#536074;--l:#c4cdda;--b:#b42d26;--f:#2059d6}}}}@media(prefers-color-scheme:dark){{{{:root{{{{color-scheme:dark;--p:#0a101a;--s:#121a27;--i:#e8eef7;--j:#9aa8bd;--l:#34455f;--b:#ff8d85;--f:#7aa8ff}}}}}}}}*{{{{box-sizing:border-box}}}}body{{{{margin:0;min-height:100vh;display:grid;place-items:center;padding:20px;background:var(--p);color:var(--i);font:16px/1.5 "Segoe UI",system-ui,sans-serif}}}}main{{{{width:min(380px,100%)}}}}svg{{{{width:44px;height:44px}}}}h1{{{{font-size:25px;letter-spacing:-.02em;margin:18px 0 4px}}}}p{{{{color:var(--j);margin:0 0 24px}}}}label{{{{display:block}}}}input,button{{{{font:inherit;width:100%;min-height:48px;padding:10px 14px;border-radius:6px}}}}input{{{{margin:6px 0 16px;border:1px solid var(--l);background:var(--s);color:var(--i)}}}}button{{{{border:0;background:#2563eb;color:#fff;font-weight:600;cursor:pointer}}}}:focus-visible{{{{outline:2px solid var(--f);outline-offset:2px}}}}[role=alert]{{{{color:var(--b);margin:16px 0 0}}}}</style></head><body>
<main><svg viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="8" fill="#2563eb"/><path d="M23.2 12.6A8.5 8.5 0 1 0 22 21.8" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round"/><path d="M11 19l4-4 3.2 3L26 9.5" fill="none" stroke="#9fd0ff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>
"""
PAGE = _TOP.format("Sign in | QuantX AI") + """<h1>Sign in to QuantX AI</h1><p>Use the password chosen for this copy of QuantX.</p><form method="post" action="/login"><label>Password<input type="password" name="password" autocomplete="current-password" required autofocus></label><button>Sign in</button></form><p role="alert">{}</p></main></body></html>"""
NOTE = _TOP.format("Not available | QuantX AI") + """<h1>QuantX is not available here</h1><p>{}</p></main></body></html>"""


async def _login(request: Request) -> Response:
    say = lambda text, code: HTMLResponse(PAGE.format(html.escape(text)), code)
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > 2048:
            return say("That is too long.", 413)
    given, s = parse_qs(body.decode("utf-8", "replace")).get("password", [""])[0], _saved()
    with _lock:
        _failed[:] = [t for t in _failed if t > time.time() - WAIT]
        if len(_failed) >= TRIES:
            return say("Too many wrong passwords. Wait five minutes.", 429)
        if not s or not hmac.compare_digest(_hash(given, bytes.fromhex(s["salt"])), s["hash"]):
            _failed.append(time.time())
            return say("Wrong password.", 401)
        _failed.clear()
    until = str(int(time.time()) + DAYS * 86400)
    r = RedirectResponse("/app.html", 303)
    r.set_cookie(COOKIE, f"{until}.{_sign(s['key'], until)}", max_age=DAYS * 86400, httponly=True, samesite="strict", secure=bool(site.URL))
    return r


async def gate(request: Request, call_next) -> Response:
    if is_owner(request):
        return await call_next(request)
    path, remote = request.url.path, site.is_remote(request)
    if remote and request.method in ("GET", "HEAD") and site.is_open(path):
        return await call_next(request)
    if not remote and (site.URL or _server is None) or not _saved():
        text = "Sign-in is not set up on this server." if remote else "Phone access is off. Turn it on from QuantX on the computer."
        return JSONResponse({"detail": text}, 403) if path.startswith("/api/") else HTMLResponse(NOTE.format(text), 403)
    if path == "/login" and request.method == "POST":
        return await _login(request)
    if _signed_in(request.cookies.get(COOKIE, "")):
        return await call_next(request)
    if path.startswith("/api/"):
        return JSONResponse({"detail": "Signed out. Reload the page to sign in."}, 401)
    return HTMLResponse(PAGE.format(""), 401)


def wifi_address() -> str | None:
    """This computer's address on its own network. Connecting a UDP socket sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
        except OSError:
            return None
    a = ipaddress.ip_address(ip)
    return ip if a.is_private and not a.is_loopback else None


def turn_on(app, port: int) -> None:
    global _server, _address
    turn_off()
    ip = wifi_address()
    if not ip:
        raise RuntimeError("This computer is not on a Wi-Fi or home network.")
    server = uvicorn.Server(uvicorn.Config(app, host=ip, port=port, lifespan="off", proxy_headers=False, log_level="warning"))

    def run():
        try:
            server.run()
        except SystemExit:      # uvicorn's way of saying the address is taken
            pass
    t = Thread(target=run, daemon=True)
    t.start()
    while t.is_alive() and not server.started:
        time.sleep(0.05)
    if not server.started:
        raise RuntimeError(f"{ip}:{port} is already in use.")
    _server, _address = server, f"http://{ip}:{port}"


def turn_off() -> None:
    global _server, _address
    if _server:
        _server.should_exit = True
    _server, _address = None, ""


def state(request: Request) -> dict:
    owner = is_owner(request)
    return {"owner": owner, "on": _server is not None, "password_set": _saved() is not None, "address": _address if owner else "",
            "moved": bool(owner and _server and _address.split("//")[1].split(":")[0] != wifi_address())}

"""Who may open the dashboard. This computer always may. Other devices on the same Wi-Fi may only while the owner
has phone access switched on, and only after signing in with the password the owner chose.

The main server listens on 127.0.0.1 alone. Phone access is a second listener on the Wi-Fi address, started and
stopped from the dashboard and never remembered, because a laptop also joins networks its owner does not control.
The link is plain HTTP, so the page asks for a password used nowhere else.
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

FILE = Path.home() / ".quantx" / "phone.json"     # outside the project, so it is never committed
COOKIE, DAYS = "quantx", 30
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
    """On this computer, and asked for by its own name: another website cannot pose as it by pointing its name here."""
    host = request.headers.get("host", "").rsplit(":", 1)[0]
    try:
        return ipaddress.ip_address(request.client.host).is_loopback and host in ("localhost", "127.0.0.1")
    except (ValueError, AttributeError):
        return False


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>QuantX</title>
<style>:root{{color-scheme:light dark}}body{{font:16px/1.5 system-ui,sans-serif;max-width:340px;margin:18vh auto 0;padding:0 20px}}input,button{{font:inherit;width:100%;box-sizing:border-box;padding:10px;margin:6px 0 12px}}</style>
<h1>QuantX</h1><form method="post" action="/login"><label>Password<input type="password" name="password" autocomplete="current-password" required autofocus></label><button>Sign in</button></form><p role="alert">{}</p></html>"""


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
    r = RedirectResponse("/", 303)
    r.set_cookie(COOKIE, f"{until}.{_sign(s['key'], until)}", max_age=DAYS * 86400, httponly=True, samesite="strict")
    return r


async def gate(request: Request, call_next) -> Response:
    if is_owner(request):
        return await call_next(request)
    if _server is None or not _saved():
        return JSONResponse({"detail": "Phone access is off. Turn it on from QuantX on the computer."}, 403)
    if request.url.path == "/login" and request.method == "POST":
        return await _login(request)
    if _signed_in(request.cookies.get(COOKIE, "")):
        return await call_next(request)
    if request.url.path.startswith("/api/"):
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

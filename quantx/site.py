"""What browsers and search engines are told: security headers, the public pages, and the production address.

QUANTX_URL is unset on a personal computer. Set it (https://example.com) only on a server behind an HTTPS proxy; see
docs/DEPLOYMENT.md. Then every visitor must sign in, except to read the public pages, and nobody counts as the owner.
"""
from __future__ import annotations

import os
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response

from . import ROOT

WEB = ROOT / "web"
PAGES = {"/": "index.html", "/privacy.html": "privacy.html", "/terms.html": "terms.html"}
OPEN = {*PAGES, "/index.html", "/robots.txt", "/sitemap.xml", "/site.webmanifest", "/logo.svg", "/icon.ico", "/favicon.ico", "/icon-180.png", "/icon-192.png", "/icon-512.png", "/og.png"}
MAX_BODY = 64 * 1024
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self'; connect-src 'self'; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def read_url(value: str) -> str:
    """The production address, or an empty string. A wrong one stops QuantX from starting."""
    value = value.strip().rstrip("/")
    u = urlsplit(value)
    if value and (u.scheme != "https" or not u.hostname or u.username or value != f"https://{u.netloc}"):
        raise ValueError("QUANTX_URL must look like https://example.com, with nothing after the name")
    return value


URL = read_url(os.environ.get("QUANTX_URL", ""))


def is_remote(request: Request) -> bool:
    """Asked for by the production name."""
    return bool(URL) and request.headers.get("host", "").lower() == urlsplit(URL).netloc.lower()


def is_open(path: str) -> bool:
    """Files anyone may read on a public site. They hold no market data and nothing personal."""
    return path in OPEN or path.startswith(("/css/", "/js/"))


def protect(path: str, r: Response) -> Response:
    h = r.headers
    h["Content-Security-Policy"] = CSP
    h["X-Content-Type-Options"] = "nosniff"
    h["X-Frame-Options"] = "DENY"
    h["Referrer-Policy"] = "no-referrer"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    h["Cross-Origin-Resource-Policy"] = "same-origin"
    if URL:
        h["Strict-Transport-Security"] = "max-age=31536000"
    if not URL or not is_open(path):
        h["X-Robots-Tag"] = "noindex, nofollow"
    # Answers can hold personal figures, so browsers must not keep them. Files are checked again on every visit, or an
    # upgrade would not show.
    h["Cache-Control"] = "no-store" if path.startswith("/api/") or path == "/login" else "no-cache"
    return r


def page(path: str) -> HTMLResponse:
    """A public page, with its full address filled in when there is one."""
    tags = f'<link rel="canonical" href="{URL}{path}">\n<meta property="og:url" content="{URL}{path}">\n<meta property="og:image" content="{URL}/og.png">\n<meta name="twitter:card" content="summary_large_image">\n' if URL else ""
    return HTMLResponse((WEB / PAGES[path]).read_text(encoding="utf-8").replace("<!--origin-->\n", tags))


def robots() -> PlainTextResponse:
    return PlainTextResponse(f"User-agent: *\nDisallow: /api/\nDisallow: /app.html\n\nSitemap: {URL}/sitemap.xml\n" if URL else "User-agent: *\nDisallow: /\n")


def sitemap() -> Response:
    if not URL:
        return PlainTextResponse("No sitemap: QuantX is running on a personal computer.\n", 404)
    urls = "".join(f"<url><loc>{URL}{p}</loc></url>" for p in PAGES)
    return Response(f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n', media_type="application/xml")

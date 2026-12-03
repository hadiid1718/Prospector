"""Fetch a short text summary of the user's own website (business mode).

Only public http(s) hosts are fetched; private, loopback and link-local addresses
are refused, and redirects are re-validated at every hop.
"""
import html
import ipaddress
import re
import socket
from urllib.parse import urljoin, urlparse

import httpx


def _is_public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified):
            return False
    return True


def fetch_site_summary(url: str, max_chars: int = 2500) -> str:
    cur = url
    page = None
    for _ in range(4):
        p = urlparse(cur)
        if p.scheme not in ("http", "https") or not p.hostname or not _is_public_host(p.hostname):
            return ""
        try:
            r = httpx.get(cur, timeout=10, follow_redirects=False,
                          headers={"User-Agent": "ProspectorBot/1.0"})
        except httpx.HTTPError:
            return ""
        if r.is_redirect and r.headers.get("location"):
            cur = urljoin(cur, r.headers["location"])
            continue
        if r.status_code >= 400 or "html" not in r.headers.get("content-type", "").lower():
            return ""
        page = r.text[:400_000]
        break
    if not page:
        return ""

    def first(pattern: str) -> str:
        m = re.search(pattern, page, re.I | re.S)
        return html.unescape(re.sub(r"\s+", " ", m.group(1))).strip() if m else ""

    title = first(r"<title[^>]*>(.*?)</title>")
    desc = first(r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']')
    body = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", page, flags=re.I | re.S)
    body = re.sub(r"<[^>]+>", " ", body)
    body = html.unescape(re.sub(r"\s+", " ", body)).strip()
    parts = []
    if title:
        parts.append(f"Title: {title}")
    if desc:
        parts.append(f"Description: {desc}")
    if body:
        parts.append(f"Content: {body[:max_chars]}")
    return "\n".join(parts)

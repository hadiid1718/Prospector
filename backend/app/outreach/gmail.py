"""Minimal Gmail client (OAuth + send + bounce lookup) over plain HTTPS.

The refresh token is encrypted at rest with TOKEN_ENCRYPTION_KEY.
Scopes: gmail.send (send) and gmail.readonly (bounce detection now, reply detection later).
"""
import base64
import json
import secrets
import time
from email.message import EmailMessage
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken

from ..config import settings
from . import store

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
SCOPES = [
    "openid",
    "email",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.readonly",
]
TIMEOUT = httpx.Timeout(30.0)

_cache: dict = {"token": "", "exp": 0.0}


class GmailError(Exception):
    pass


class GmailAuthError(GmailError):
    """Authorization is missing, revoked or expired. The user must reconnect."""


class GmailTransient(GmailError):
    """Temporary problem (rate limit, 5xx). Safe to retry later."""


# ---------------------------------------------------------------- config / crypto
def configured() -> bool:
    return bool(settings.google_client_id and settings.google_client_secret)


def _fernet() -> Fernet:
    if not settings.token_encryption_key:
        raise GmailError("TOKEN_ENCRYPTION_KEY is not set on the server")
    try:
        return Fernet(settings.token_encryption_key.encode())
    except Exception as e:  # noqa: BLE001
        raise GmailError("TOKEN_ENCRYPTION_KEY is not a valid Fernet key") from e


def _record() -> dict:
    return store.kv_get("gmail", {}) or {}


def connected() -> bool:
    return bool(_record().get("token"))


def connected_email() -> str:
    return _record().get("email", "")


def status() -> dict:
    rec = _record()
    return {
        "configured": configured(),
        "encryption_key": bool(settings.token_encryption_key),
        "connected": bool(rec.get("token")),
        "email": rec.get("email", ""),
        "error": store.kv_get("gmail_error", "") or "",
    }


# ---------------------------------------------------------------- OAuth
def auth_url() -> str:
    if not configured():
        raise GmailError("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are not set on the server")
    _fernet()  # fail early if the encryption key is missing
    state = secrets.token_urlsafe(24)
    store.kv_set("oauth_state", {"state": state, "ts": time.time()})
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def handle_callback(code: str, state: str) -> str:
    saved = store.kv_get("oauth_state", {}) or {}
    store.kv_delete("oauth_state")
    if not saved or not secrets.compare_digest(saved.get("state", ""), state or "") or time.time() - saved.get("ts", 0) > 600:
        raise GmailError("Authorization expired or was not started here. Try connecting again.")
    r = httpx.post(
        TOKEN_URL,
        data={
            "code": code,
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "redirect_uri": settings.google_redirect_uri,
            "grant_type": "authorization_code",
        },
        timeout=TIMEOUT,
    )
    if r.status_code != 200:
        raise GmailError(f"Google rejected the authorization code: {_err(r)}")
    tok = r.json()
    granted = set((tok.get("scope") or "").split())
    needed = {s for s in SCOPES if s.startswith("https://www.googleapis.com/auth/gmail")}
    if not needed <= granted:
        raise GmailError("Both Gmail permissions (send and read) are required. Connect again and keep both ticked.")
    refresh = tok.get("refresh_token")
    if not refresh:
        raise GmailError("Google did not return a refresh token. Remove the app at myaccount.google.com/permissions and connect again.")
    u = httpx.get(USERINFO_URL, headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=TIMEOUT)
    email = (u.json() or {}).get("email", "") if u.status_code == 200 else ""
    if not email:
        raise GmailError("Could not read the Gmail address for this account")
    store.kv_set("gmail", {"email": email, "token": _fernet().encrypt(refresh.encode()).decode()})
    store.kv_delete("gmail_error")
    _cache.update(token=tok["access_token"], exp=time.time() + int(tok.get("expires_in", 3600)) - 60)
    return email


def disconnect() -> None:
    rec = _record()
    try:
        if rec.get("token"):
            httpx.post(REVOKE_URL, params={"token": _fernet().decrypt(rec["token"].encode()).decode()}, timeout=TIMEOUT)
    except Exception:  # noqa: BLE001 - revoking is best effort
        pass
    store.kv_delete("gmail")
    store.kv_delete("gmail_error")
    _cache.update(token="", exp=0.0)


def _access_token(force: bool = False) -> str:
    if not force and _cache["token"] and time.time() < _cache["exp"]:
        return _cache["token"]
    rec = _record()
    if not rec.get("token"):
        raise GmailAuthError("Gmail is not connected")
    try:
        refresh = _fernet().decrypt(rec["token"].encode()).decode()
    except InvalidToken as e:
        raise GmailAuthError("Stored Gmail token can't be decrypted. Reconnect Gmail.") from e
    r = httpx.post(
        TOKEN_URL,
        data={
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "refresh_token": refresh,
            "grant_type": "refresh_token",
        },
        timeout=TIMEOUT,
    )
    if r.status_code in (400, 401):
        msg = "Gmail authorization expired or was revoked. Reconnect Gmail."
        store.kv_set("gmail_error", msg)
        raise GmailAuthError(msg)
    if r.status_code != 200:
        raise GmailTransient(f"Token refresh failed ({r.status_code})")
    tok = r.json()
    _cache.update(token=tok["access_token"], exp=time.time() + int(tok.get("expires_in", 3600)) - 60)
    store.kv_delete("gmail_error")
    return _cache["token"]


def _err(r: httpx.Response) -> str:
    try:
        e = r.json().get("error")
        if isinstance(e, dict):
            return f"{e.get('message', '')} ({e.get('status', r.status_code)})"
        return str(e or r.text[:200])
    except Exception:  # noqa: BLE001
        return r.text[:200]


def _request(method: str, path: str, **kw) -> httpx.Response:
    for attempt in (1, 2):
        token = _access_token(force=attempt == 2)
        r = httpx.request(method, f"{API}{path}", headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT, **kw)
        if r.status_code == 401 and attempt == 1:
            continue
        break
    if r.status_code in (429, 500, 502, 503, 504):
        raise GmailTransient(f"Gmail temporarily unavailable ({r.status_code})")
    if r.status_code == 403:
        msg = _err(r).lower()
        if "rate" in msg or "quota" in msg or "limit" in msg:
            raise GmailTransient(f"Gmail sending limit reached: {_err(r)}")
        raise GmailAuthError(f"Gmail refused the request: {_err(r)}")
    if r.status_code == 401:
        raise GmailAuthError("Gmail authorization failed. Reconnect Gmail.")
    if r.status_code >= 400:
        raise GmailError(f"Gmail error: {_err(r)}")
    return r


# ---------------------------------------------------------------- send
def send(msg: EmailMessage, thread_id: str | None = None) -> dict:
    payload: dict = {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()}
    if thread_id:
        payload["threadId"] = thread_id
    return _request("POST", "/messages/send", json=payload).json()


# ---------------------------------------------------------------- bounces
def _is_failure_subject(subject: str) -> bool:
    s = (subject or "").lower()
    if "delay" in s:
        return False
    return any(k in s for k in ("failure", "undeliverable", "undelivered", "returned mail", "delivery incomplete"))


def list_failure_threads(days: int = 14) -> list[str]:
    """Thread IDs that received a permanent delivery-failure notice from a mail daemon."""
    seen: set[str] = set(store.kv_get("bounce_seen", []) or [])
    q = f"(from:mailer-daemon OR from:postmaster) newer_than:{days}d"
    r = _request("GET", "/messages", params={"q": q, "maxResults": 100})
    threads: list[str] = []
    for m in r.json().get("messages", []) or []:
        if m["id"] in seen:
            continue
        d = _request("GET", f"/messages/{m['id']}", params=[("format", "metadata"), ("metadataHeaders", "Subject")]).json()
        subject = next((h["value"] for h in d.get("payload", {}).get("headers", []) if h["name"].lower() == "subject"), "")
        seen.add(m["id"])
        if _is_failure_subject(subject):
            threads.append(m["threadId"])
    store.kv_set("bounce_seen", sorted(seen)[-500:])
    return threads
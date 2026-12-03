"""Signed unsubscribe links (one-click, RFC 8058 compatible)."""
import base64
import hashlib
import hmac
import secrets

from ..config import settings
from . import store


def _secret() -> bytes:
    s = store.kv_get("app_secret")
    if not s:
        s = secrets.token_hex(32)
        store.kv_set("app_secret", s)
    return s.encode()


def _sig(email_id: int) -> str:
    mac = hmac.new(_secret(), f"unsub:{email_id}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")[:24]


def make_token(email_id: int) -> str:
    return f"{email_id}.{_sig(email_id)}"


def verify(token: str) -> int | None:
    try:
        raw_id, sig = token.split(".", 1)
        email_id = int(raw_id)
    except ValueError:
        return None
    return email_id if hmac.compare_digest(sig, _sig(email_id)) else None


def url_for(email_id: int) -> str:
    return f"{settings.public_base_url.rstrip('/')}/u/{make_token(email_id)}"


def perform(email_id: int) -> str | None:
    """Suppress the recipient, cancel anything queued for them. Returns the address, or None."""
    row = store.get_email(email_id)
    if not row:
        return None
    store.suppress(row["to_email"], "unsubscribed", email_id)
    store.cancel_unsent_for(row["to_email"], "Recipient unsubscribed")
    if row["status"] == "sent":
        store.update_email(email_id, status="unsubscribed")
    store.log_event(email_id, "unsubscribed")
    return row["to_email"]
"""Persistence for outreach: kv settings, campaigns, emails, suppression list, events."""
import json
from datetime import datetime, timezone
from typing import Any

from .. import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS campaigns (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    search_id TEXT NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
    name TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL,
    pitch TEXT NOT NULL DEFAULT '',
    angles TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'drafting'
);
CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    lead_id INTEGER NOT NULL,
    to_email TEXT NOT NULL,
    to_name TEXT NOT NULL DEFAULT '',
    to_country TEXT NOT NULL DEFAULT '',
    country_flag TEXT NOT NULL DEFAULT 'unknown',
    step INTEGER NOT NULL DEFAULT 0,
    angle TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    issues TEXT NOT NULL DEFAULT '[]',
    low_context INTEGER NOT NULL DEFAULT 0,
    context_auto TEXT NOT NULL DEFAULT '',
    extra_context TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'drafting',
    note TEXT NOT NULL DEFAULT '',
    gmail_message_id TEXT NOT NULL DEFAULT '',
    gmail_thread_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    approved_at TEXT,
    send_after TEXT,
    sent_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_emails_campaign ON emails(campaign_id);
CREATE INDEX IF NOT EXISTS idx_emails_status ON emails(status);
CREATE INDEX IF NOT EXISTS idx_emails_to ON emails(to_email);
CREATE INDEX IF NOT EXISTS idx_emails_thread ON emails(gmail_thread_id);
CREATE TABLE IF NOT EXISTS suppression (
    email TEXT PRIMARY KEY,
    reason TEXT NOT NULL,
    added_at TEXT NOT NULL,
    source_email_id INTEGER
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email_id INTEGER NOT NULL,
    type TEXT NOT NULL,
    ts TEXT NOT NULL,
    meta TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_events_email ON events(email_id);
"""

# Statuses that mean "this address has already been (or is being) handled"
ACTIVE_STATUSES = ("drafting", "draft", "approved", "sending", "sent", "bounced", "unsubscribed")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init_schema() -> None:
    with db.conn() as c:
        c.executescript(SCHEMA)
        # Never resend after a crash: a half-finished send may already be in Gmail.
        c.execute(
            "UPDATE emails SET status='failed', note='Interrupted while sending. Check your Gmail Sent folder before retrying.' "
            "WHERE status='sending'"
        )
        c.execute(
            "UPDATE emails SET status='failed', note='Drafting was interrupted. Use Regenerate.' "
            "WHERE status='drafting'"
        )
        c.execute("UPDATE campaigns SET status='ready' WHERE status='drafting'")


# ---------------------------------------------------------------- kv
def kv_get(key: str, default: Any = None) -> Any:
    with db.conn() as c:
        r = c.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return json.loads(r["value"]) if r else default


def kv_set(key: str, value: Any) -> None:
    with db.conn() as c:
        c.execute(
            "INSERT INTO kv(key, value, updated_at) VALUES (?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, json.dumps(value), now_iso()),
        )


def kv_delete(key: str) -> None:
    with db.conn() as c:
        c.execute("DELETE FROM kv WHERE key=?", (key,))


def get_sender() -> dict[str, Any]:
    return kv_get("sender", {}) or {}


def save_sender(data: dict[str, Any]) -> None:
    kv_set("sender", data)


# ---------------------------------------------------------------- leads
def get_lead(lead_id: int) -> dict[str, Any] | None:
    with db.conn() as c:
        r = c.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone()
    return dict(r) if r else None


# ---------------------------------------------------------------- campaigns
def create_campaign(cid: str, search_id: str, name: str, mode: str, pitch: str, angles: list[str]) -> None:
    with db.conn() as c:
        c.execute(
            "INSERT INTO campaigns(id, created_at, search_id, name, mode, pitch, angles) VALUES (?,?,?,?,?,?,?)",
            (cid, now_iso(), search_id, name, mode, pitch, json.dumps(angles)),
        )


def get_campaign(cid: str) -> dict[str, Any] | None:
    with db.conn() as c:
        r = c.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["angles"] = json.loads(d["angles"] or "[]")
    return d


def set_campaign_status(cid: str, status: str) -> None:
    with db.conn() as c:
        c.execute("UPDATE campaigns SET status=? WHERE id=?", (status, cid))


def campaign_counts(cid: str) -> dict[str, int]:
    with db.conn() as c:
        rows = c.execute(
            "SELECT status, COUNT(*) AS n FROM emails WHERE campaign_id=? GROUP BY status", (cid,)
        ).fetchall()
    out = {r["status"]: r["n"] for r in rows}
    out["total"] = sum(out.values())
    return out


def list_campaigns() -> list[dict[str, Any]]:
    with db.conn() as c:
        rows = c.execute("SELECT * FROM campaigns ORDER BY created_at DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["angles"] = json.loads(d["angles"] or "[]")
        d["counts"] = campaign_counts(d["id"])
        out.append(d)
    return out


def delete_campaign(cid: str) -> None:
    with db.conn() as c:
        c.execute("DELETE FROM campaigns WHERE id=?", (cid,))


def campaign_has_sent(cid: str) -> bool:
    with db.conn() as c:
        r = c.execute(
            "SELECT 1 FROM emails WHERE campaign_id=? AND sent_at IS NOT NULL LIMIT 1", (cid,)
        ).fetchone()
    return bool(r)


# ---------------------------------------------------------------- emails
def insert_email(**f: Any) -> int:
    now = now_iso()
    f.setdefault("created_at", now)
    f.setdefault("updated_at", now)
    cols = ", ".join(f)
    marks = ", ".join("?" * len(f))
    with db.conn() as c:
        cur = c.execute(f"INSERT INTO emails({cols}) VALUES ({marks})", tuple(f.values()))
        return int(cur.lastrowid)


def update_email(email_id: int, **f: Any) -> None:
    if not f:
        return
    f["updated_at"] = now_iso()
    cols = ", ".join(f"{k}=?" for k in f)
    with db.conn() as c:
        c.execute(f"UPDATE emails SET {cols} WHERE id=?", (*f.values(), email_id))


def _email_dict(r: Any) -> dict[str, Any]:
    d = dict(r)
    d["issues"] = json.loads(d.get("issues") or "[]")
    d["low_context"] = bool(d["low_context"])
    return d


def get_email(email_id: int) -> dict[str, Any] | None:
    with db.conn() as c:
        r = c.execute("SELECT * FROM emails WHERE id=?", (email_id,)).fetchone()
    return _email_dict(r) if r else None


def list_emails(campaign_id: str) -> list[dict[str, Any]]:
    with db.conn() as c:
        rows = c.execute("SELECT * FROM emails WHERE campaign_id=? ORDER BY id", (campaign_id,)).fetchall()
    return [_email_dict(r) for r in rows]


def emails_by_thread(thread_id: str) -> list[dict[str, Any]]:
    with db.conn() as c:
        rows = c.execute("SELECT * FROM emails WHERE gmail_thread_id=?", (thread_id,)).fetchall()
    return [_email_dict(r) for r in rows]


def drafting_remaining(campaign_id: str) -> int:
    with db.conn() as c:
        r = c.execute(
            "SELECT COUNT(*) AS n FROM emails WHERE campaign_id=? AND status='drafting'", (campaign_id,)
        ).fetchone()
    return r["n"]


def claim_next_approved(now: str) -> dict[str, Any] | None:
    """Atomically move the oldest due approved email to 'sending' so it can't be sent twice."""
    with db.conn() as c:
        row = c.execute(
            "SELECT * FROM emails WHERE status='approved' AND (send_after IS NULL OR send_after <= ?) "
            "ORDER BY approved_at, id LIMIT 1",
            (now,),
        ).fetchone()
        if not row:
            return None
        cur = c.execute(
            "UPDATE emails SET status='sending', updated_at=? WHERE id=? AND status='approved'",
            (now, row["id"]),
        )
        if cur.rowcount != 1:
            return None
    return _email_dict(row)


def already_handled(to_email: str) -> bool:
    marks = ",".join("?" * len(ACTIVE_STATUSES))
    with db.conn() as c:
        r = c.execute(
            f"SELECT 1 FROM emails WHERE to_email=? AND status IN ({marks}) LIMIT 1",
            (to_email.lower(), *ACTIVE_STATUSES),
        ).fetchone()
    return bool(r)


def sent_between(start_iso: str, end_iso: str) -> int:
    with db.conn() as c:
        r = c.execute(
            "SELECT COUNT(*) AS n FROM emails WHERE sent_at >= ? AND sent_at < ?", (start_iso, end_iso)
        ).fetchone()
    return r["n"]


def first_sent_at() -> str | None:
    with db.conn() as c:
        r = c.execute("SELECT MIN(sent_at) AS m FROM emails WHERE sent_at IS NOT NULL").fetchone()
    return r["m"]


def sent_and_bounced_since(iso: str) -> tuple[int, int]:
    with db.conn() as c:
        r = c.execute(
            "SELECT COUNT(*) AS sent, SUM(CASE WHEN status='bounced' THEN 1 ELSE 0 END) AS bounced "
            "FROM emails WHERE sent_at >= ?",
            (iso,),
        ).fetchone()
    return r["sent"] or 0, r["bounced"] or 0


def cancel_unsent_for(to_email: str, note: str) -> int:
    with db.conn() as c:
        cur = c.execute(
            "UPDATE emails SET status='skipped', note=?, updated_at=? "
            "WHERE to_email=? AND status IN ('drafting','draft','approved')",
            (note, now_iso(), to_email.lower()),
        )
        return cur.rowcount


# ---------------------------------------------------------------- suppression
def is_suppressed(email: str) -> bool:
    with db.conn() as c:
        r = c.execute("SELECT 1 FROM suppression WHERE email=?", (email.lower(),)).fetchone()
    return bool(r)


def suppress(email: str, reason: str, source_email_id: int | None = None) -> None:
    with db.conn() as c:
        c.execute(
            "INSERT OR IGNORE INTO suppression(email, reason, added_at, source_email_id) VALUES (?,?,?,?)",
            (email.lower(), reason, now_iso(), source_email_id),
        )


def list_suppression() -> list[dict[str, Any]]:
    with db.conn() as c:
        rows = c.execute("SELECT * FROM suppression ORDER BY added_at DESC").fetchall()
    return [dict(r) for r in rows]


def remove_suppression(email: str) -> bool:
    """Only manual entries can be removed; unsubscribes, bounces and declines stay permanently."""
    with db.conn() as c:
        cur = c.execute("DELETE FROM suppression WHERE email=? AND reason='manual'", (email.lower(),))
        return cur.rowcount > 0


# ---------------------------------------------------------------- events
def log_event(email_id: int, type_: str, meta: dict[str, Any] | None = None) -> None:
    with db.conn() as c:
        c.execute(
            "INSERT INTO events(email_id, type, ts, meta) VALUES (?,?,?,?)",
            (email_id, type_, now_iso(), json.dumps(meta or {})),
        )
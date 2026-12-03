import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS searches (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL,
    stage TEXT NOT NULL,
    params TEXT NOT NULL,
    queries TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    search_id TEXT NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
    linkedin_url TEXT NOT NULL,
    full_name TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    company TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    snippet TEXT NOT NULL DEFAULT '',
    company_domain TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    email_status TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    contact_source TEXT NOT NULL DEFAULT '',
    score INTEGER,
    fit_reason TEXT NOT NULL DEFAULT '',
    enriched INTEGER NOT NULL DEFAULT 0,
    kept INTEGER NOT NULL DEFAULT 1,
    kind TEXT NOT NULL DEFAULT 'person',
    opening TEXT NOT NULL DEFAULT '',
    author_url TEXT NOT NULL DEFAULT '',
    applicant_count TEXT NOT NULL DEFAULT '',
    application_status TEXT NOT NULL DEFAULT 'unknown',
    UNIQUE(search_id, linkedin_url)
);
CREATE TABLE IF NOT EXISTS profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    data TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    search_id TEXT NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
    ts TEXT NOT NULL,
    agent TEXT NOT NULL,
    message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_leads_search_kept_score
    ON leads(search_id, kept, score DESC, id ASC);
CREATE INDEX IF NOT EXISTS idx_logs_search_id_id ON logs(search_id, id DESC);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def conn():
    Path(settings.database_path).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(settings.database_path, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        yield c
        c.commit()
    finally:
        c.close()


_NEW_LEAD_COLS = {
    "kind": "TEXT NOT NULL DEFAULT 'person'",
    "opening": "TEXT NOT NULL DEFAULT ''",
    "author_url": "TEXT NOT NULL DEFAULT ''",
    "applicant_count": "TEXT NOT NULL DEFAULT ''",
    "application_status": "TEXT NOT NULL DEFAULT 'unknown'",
}


def _migrate(c: sqlite3.Connection) -> None:
    existing = {r["name"] for r in c.execute("PRAGMA table_info(leads)")}
    for name, ddl in _NEW_LEAD_COLS.items():
        if name not in existing:
            c.execute(f"ALTER TABLE leads ADD COLUMN {name} {ddl}")
    c.execute("DROP INDEX IF EXISTS idx_leads_search")
    c.execute("DROP INDEX IF EXISTS idx_logs_search")


def init_db() -> None:
    with conn() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        _migrate(c)
        c.execute(
            "UPDATE searches SET status='failed', stage='failed', "
            "error='Interrupted by a server restart', updated_at=? "
            "WHERE status IN ('queued','running')",
            (_now(),),
        )


# ---------- searches ----------
def create_search(params: dict[str, Any]) -> str:
    sid = uuid.uuid4().hex[:12]
    now = _now()
    with conn() as c:
        c.execute(
            "INSERT INTO searches(id, created_at, updated_at, status, stage, params) "
            "VALUES (?,?,?,?,?,?)",
            (sid, now, now, "queued", "queued", json.dumps(params)),
        )
    return sid


def update_search(sid: str, **fields: Any) -> None:
    if not fields:
        return
    fields["updated_at"] = _now()
    cols = ", ".join(f"{k}=?" for k in fields)
    with conn() as c:
        c.execute(f"UPDATE searches SET {cols} WHERE id=?", (*fields.values(), sid))


def set_stage(sid: str, stage: str) -> None:
    update_search(sid, stage=stage)


def get_search_row(sid: str) -> dict[str, Any] | None:
    with conn() as c:
        row = c.execute("SELECT * FROM searches WHERE id=?", (sid,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["params"] = json.loads(d["params"])
    d["queries"] = json.loads(d["queries"] or "[]")
    return d


def stats(sid: str) -> dict[str, int]:
    with conn() as c:
        r = c.execute(
            "SELECT COUNT(*) AS found, "
            "SUM(CASE WHEN email != '' THEN 1 ELSE 0 END) AS with_email, "
            "SUM(CASE WHEN phone != '' THEN 1 ELSE 0 END) AS with_phone, "
            "SUM(CASE WHEN enriched = 1 THEN 1 ELSE 0 END) AS enriched "
            "FROM leads WHERE search_id=? AND kept=1",
            (sid,),
        ).fetchone()
    return {k: (r[k] or 0) for k in ("found", "with_email", "with_phone", "enriched")}


def list_searches(limit: int = 50) -> list[dict[str, Any]]:
    with conn() as c:
        rows = c.execute(
            "WITH recent AS ("
            "SELECT id, created_at, status, stage, params FROM searches "
            "ORDER BY created_at DESC LIMIT ?"
            ") "
            "SELECT s.id, s.created_at, s.status, s.stage, s.params, "
            "COUNT(l.id) AS found, "
            "COALESCE(SUM(CASE WHEN l.email != '' THEN 1 ELSE 0 END), 0) AS with_email, "
            "COALESCE(SUM(CASE WHEN l.phone != '' THEN 1 ELSE 0 END), 0) AS with_phone, "
            "COALESCE(SUM(CASE WHEN l.enriched = 1 THEN 1 ELSE 0 END), 0) AS enriched "
            "FROM recent s LEFT JOIN leads l ON l.search_id=s.id AND l.kept=1 "
            "GROUP BY s.id ORDER BY s.created_at DESC",
            (limit,),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["params"] = json.loads(d["params"])
        d["stats"] = {
            key: d.pop(key) for key in ("found", "with_email", "with_phone", "enriched")
        }
        out.append(d)
    return out


def delete_search(sid: str) -> None:
    with conn() as c:
        c.execute("DELETE FROM searches WHERE id=?", (sid,))


# ---------- leads ----------
def known_urls(exclude_search_id: str) -> set[str]:
    with conn() as c:
        rows = c.execute(
            "SELECT DISTINCT linkedin_url FROM leads WHERE search_id != ?",
            (exclude_search_id,),
        ).fetchall()
    return {r["linkedin_url"] for r in rows}


def insert_lead(sid: str, lead: dict[str, Any]) -> bool:
    with conn() as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO leads(search_id, linkedin_url, full_name, title, "
            "company, location, snippet, kind, opening, author_url, applicant_count, application_status) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                sid,
                lead["linkedin_url"],
                lead.get("full_name", ""),
                lead.get("title", ""),
                lead.get("company", ""),
                lead.get("location", ""),
                lead.get("snippet", ""),
                lead.get("kind", "person"),
                lead.get("opening", ""),
                lead.get("author_url", ""),
                lead.get("applicant_count", ""),
                lead.get("application_status", "unknown"),
            ),
        )
        return cur.rowcount > 0


def update_lead(lead_id: int, **fields: Any) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    with conn() as c:
        c.execute(f"UPDATE leads SET {cols} WHERE id=?", (*fields.values(), lead_id))


def _lead_filter(
    sid: str,
    only_kept: bool,
    query: str,
    kind: str,
    contact_only: bool,
) -> tuple[str, list[Any]]:
    conditions = ["search_id=?"]
    values: list[Any] = [sid]
    if only_kept:
        conditions.append("kept=1")
    if kind in {"job", "post", "person"}:
        conditions.append("kind=?")
        values.append(kind)
    if contact_only:
        conditions.append("(email != '' OR phone != '')")
    query = query.strip()
    if query:
        pattern = f"%{query}%"
        columns = (
            "full_name", "title", "company", "location", "email",
            "opening", "applicant_count",
        )
        conditions.append(
            "(" + " OR ".join(f"lower({column}) LIKE lower(?)" for column in columns) + ")"
        )
        values.extend([pattern] * len(columns))
    return " AND ".join(conditions), values


def count_leads(
    sid: str,
    only_kept: bool = True,
    query: str = "",
    kind: str = "all",
    contact_only: bool = False,
) -> int:
    where, values = _lead_filter(sid, only_kept, query, kind, contact_only)
    with conn() as c:
        row = c.execute(f"SELECT COUNT(*) FROM leads WHERE {where}", values).fetchone()
    return row[0]


def get_leads(
    sid: str,
    only_kept: bool = True,
    limit: int | None = None,
    offset: int = 0,
    query: str = "",
    kind: str = "all",
    contact_only: bool = False,
) -> list[dict[str, Any]]:
    where, values = _lead_filter(sid, only_kept, query, kind, contact_only)
    q = f"SELECT * FROM leads WHERE {where} ORDER BY score DESC, id ASC"
    if limit is not None:
        q += " LIMIT ? OFFSET ?"
        values.extend((limit, offset))
    with conn() as c:
        rows = c.execute(q, values).fetchall()
    return [dict(r) for r in rows]


def set_kept(sid: str, keep_ids: list[int]) -> None:
    with conn() as c:
        c.execute("UPDATE leads SET kept=0 WHERE search_id=?", (sid,))
        if keep_ids:
            marks = ",".join("?" * len(keep_ids))
            c.execute(
                f"UPDATE leads SET kept=1 WHERE search_id=? AND id IN ({marks})",
                (sid, *keep_ids),
            )


# ---------- logs ----------
def log(sid: str, agent: str, message: str) -> None:
    with conn() as c:
        c.execute(
            "INSERT INTO logs(search_id, ts, agent, message) VALUES (?,?,?,?)",
            (sid, _now(), agent, message[:600]),
        )


def get_logs(sid: str, limit: int = 200) -> list[dict[str, Any]]:
    with conn() as c:
        rows = c.execute(
            "SELECT ts, agent, message FROM logs WHERE search_id=? "
            "ORDER BY id DESC LIMIT ?",
            (sid, limit),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


# ---------- profile (single user: remembered mode + last-used form values) ----------
def get_profile() -> dict[str, Any]:
    with conn() as c:
        row = c.execute("SELECT data FROM profile WHERE id=1").fetchone()
    return json.loads(row["data"]) if row else {}


def save_profile(data: dict[str, Any]) -> None:
    with conn() as c:
        c.execute(
            "INSERT INTO profile(id, data, updated_at) VALUES (1, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
            (json.dumps(data), _now()),
        )

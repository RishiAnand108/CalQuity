"""The audit log, and the two other tables that change at runtime.

Serverless functions forget everything written to disk, so escalations, ticket updates
and this log go to Postgres (Neon) in production. Locally, and in tests, they go to a
SQLite file so the system runs with no external dependency. One interface, chosen by
whether DATABASE_URL is set.

Every denial lands here with the principal, the tool, the arguments and the timestamp.
That is what makes "access is enforced in the data layer" a claim you can check rather
than a claim you have to believe.
"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCAL_DB = REPO_ROOT / "data" / "runtime.sqlite"

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
    id           TEXT PRIMARY KEY,
    at           TEXT NOT NULL,
    principal    TEXT NOT NULL,
    role         TEXT NOT NULL,
    account_id   TEXT,
    tool         TEXT NOT NULL,
    args         TEXT,
    effect       TEXT NOT NULL,
    reason       TEXT,
    detail       TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_at ON audit_log(at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_effect ON audit_log(effect);

CREATE TABLE IF NOT EXISTS escalations (
    id           TEXT PRIMARY KEY,
    at           TEXT NOT NULL,
    principal    TEXT NOT NULL,
    account_id   TEXT,
    order_id     TEXT,
    ticket_ref   TEXT,
    summary      TEXT NOT NULL,
    question     TEXT,
    sources      TEXT,
    status       TEXT NOT NULL DEFAULT 'open'
);

CREATE TABLE IF NOT EXISTS ticket_updates (
    id           TEXT PRIMARY KEY,
    at           TEXT NOT NULL,
    principal    TEXT NOT NULL,
    ticket_id    TEXT NOT NULL,
    field        TEXT NOT NULL,
    old_value    TEXT,
    new_value    TEXT
);
"""

# Postgres wants its own DDL: TEXT is fine, but AUTOINCREMENT and the index syntax
# differ enough that sharing one string would be a lie.
POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
    id           TEXT PRIMARY KEY,
    at           TIMESTAMPTZ NOT NULL,
    principal    TEXT NOT NULL,
    role         TEXT NOT NULL,
    account_id   TEXT,
    tool         TEXT NOT NULL,
    args         JSONB,
    effect       TEXT NOT NULL,
    reason       TEXT,
    detail       TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_at ON audit_log(at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_effect ON audit_log(effect);

CREATE TABLE IF NOT EXISTS escalations (
    id           TEXT PRIMARY KEY,
    at           TIMESTAMPTZ NOT NULL,
    principal    TEXT NOT NULL,
    account_id   TEXT,
    order_id     TEXT,
    ticket_ref   TEXT,
    summary      TEXT NOT NULL,
    question     TEXT,
    sources      JSONB,
    status       TEXT NOT NULL DEFAULT 'open'
);

CREATE TABLE IF NOT EXISTS ticket_updates (
    id           TEXT PRIMARY KEY,
    at           TIMESTAMPTZ NOT NULL,
    principal    TEXT NOT NULL,
    ticket_id    TEXT NOT NULL,
    field        TEXT NOT NULL,
    old_value    TEXT,
    new_value    TEXT
);
"""


def _database_url() -> str | None:
    url = os.getenv("DATABASE_URL", "").strip()
    return url or None


def _now() -> str:
    """Wall-clock, deliberately.

    The workbook snapshot is the system's "now" for anything a customer is owed. This
    is different: it records when a request actually happened, which is a real event in
    real time and would be wrong to freeze.
    """
    return datetime.now(UTC).isoformat()


@contextmanager
def _connect():
    url = _database_url()
    if url:
        import psycopg

        conn = psycopg.connect(url)
        try:
            yield ("postgres", conn)
            conn.commit()
        finally:
            conn.close()
    else:
        LOCAL_DB.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(LOCAL_DB)
        conn.row_factory = sqlite3.Row
        try:
            yield ("sqlite", conn)
            conn.commit()
        finally:
            conn.close()


_initialised = False


def init(force: bool = False) -> str:
    """Create the tables if they are missing. Returns which backend is in use."""
    global _initialised
    with _connect() as (backend, conn):
        if backend == "postgres":
            with conn.cursor() as cur:
                cur.execute(POSTGRES_SCHEMA)
        else:
            conn.executescript(SQLITE_SCHEMA)
    _initialised = True
    return backend


def _ensure() -> None:
    """Create the tables on first use.

    A serverless instance starts cold with no guarantee that any startup hook ran, and
    an audit write that fails because a table is missing would lose exactly the record
    that matters most.
    """
    if not _initialised:
        init()


def _insert(table: str, row: dict[str, Any]) -> None:
    _ensure()
    columns = list(row)
    with _connect() as (backend, conn):
        if backend == "postgres":
            placeholders = ",".join(["%s"] * len(columns))
            values = [
                json.dumps(row[c]) if isinstance(row[c], dict | list) else row[c] for c in columns
            ]
            with conn.cursor() as cur:
                cur.execute(
                    f"INSERT INTO {table} ({','.join(columns)}) VALUES ({placeholders})", values
                )
        else:
            placeholders = ",".join(["?"] * len(columns))
            values = [
                json.dumps(row[c]) if isinstance(row[c], dict | list) else row[c] for c in columns
            ]
            conn.execute(
                f"INSERT INTO {table} ({','.join(columns)}) VALUES ({placeholders})", values
            )


def record(
    principal,
    tool: str,
    effect: str,
    reason: str = "",
    args: dict | None = None,
    detail: str = "",
) -> str:
    """Append one entry. Called for every gate decision, allow and deny alike."""
    entry_id = str(uuid.uuid4())
    _insert(
        "audit_log",
        {
            "id": entry_id,
            "at": _now(),
            "principal": principal.user_id,
            "role": principal.role,
            "account_id": principal.account_id,
            "tool": tool,
            "args": args or {},
            "effect": effect,
            "reason": reason,
            "detail": detail,
        },
    )
    return entry_id


def record_escalation(
    principal,
    summary: str,
    question: str = "",
    order_id: str | None = None,
    sources: list | None = None,
) -> str:
    ref = f"ESC-{uuid.uuid4().hex[:8].upper()}"
    _insert(
        "escalations",
        {
            "id": str(uuid.uuid4()),
            "at": _now(),
            "principal": principal.user_id,
            "account_id": principal.account_id,
            "order_id": order_id,
            "ticket_ref": ref,
            "summary": summary,
            "question": question,
            "sources": sources or [],
            "status": "open",
        },
    )
    return ref


def record_ticket_update(principal, ticket_id: str, field: str, old: str, new: str) -> str:
    update_id = str(uuid.uuid4())
    _insert(
        "ticket_updates",
        {
            "id": update_id,
            "at": _now(),
            "principal": principal.user_id,
            "ticket_id": ticket_id,
            "field": field,
            "old_value": old,
            "new_value": new,
        },
    )
    return update_id


def _fetch(query: str, params: tuple) -> list[dict]:
    _ensure()
    with _connect() as (backend, conn):
        if backend == "postgres":
            with conn.cursor() as cur:
                cur.execute(query.replace("?", "%s"), params)
                columns = [d[0] for d in cur.description]
                return [dict(zip(columns, row, strict=False)) for row in cur.fetchall()]
        cursor = conn.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]


def recent(limit: int = 100, effect: str | None = None) -> list[dict]:
    """Read the log back. Surfaced in the internal UI, staff-only at the route."""
    if effect:
        return _fetch(
            "SELECT * FROM audit_log WHERE effect = ? ORDER BY at DESC LIMIT ?",
            (effect, limit),
        )
    return _fetch("SELECT * FROM audit_log ORDER BY at DESC LIMIT ?", (limit,))


def escalations(limit: int = 50) -> list[dict]:
    return _fetch("SELECT * FROM escalations ORDER BY at DESC LIMIT ?", (limit,))


def backend_name() -> str:
    return "postgres" if _database_url() else "sqlite"

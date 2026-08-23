"""The only module that writes SQL against the operational data.

One module, so there is one place to audit. Every read takes a Principal and every
query that touches an account-scoped table gets its predicate injected here, by this
code, from the session - not passed in by a caller and certainly not by the model.

Everything is parameterised. No string interpolation goes anywhere near user text, and
the account predicate is built from a validated principal rather than from a string.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from core.auth import Effect, Principal, authorize_row, redact, visible_accounts

REPO_ROOT = Path(__file__).resolve().parent.parent

DATE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


class NotFound(LookupError):
    """Raised when a record does not exist, or the caller may not know that it does.

    Deliberately the same exception for both. A distinct "forbidden" error would let a
    caller map out which order ids exist on accounts they cannot see.
    """


def _db_path(env_var: str, default: str) -> Path:
    return REPO_ROOT / os.getenv(env_var, default)


def connect_ops() -> sqlite3.Connection:
    """Read-only connection to the pack data. It is never written at runtime."""
    path = _db_path("OPS_DB_PATH", "data/ops.sqlite")
    if not path.exists():
        raise FileNotFoundError(f"{path} not found. Run `make data` first.")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def connect_docs() -> sqlite3.Connection:
    path = _db_path("DOCS_DB_PATH", "data/docs.sqlite")
    if not path.exists():
        raise FileNotFoundError(f"{path} not found. Run `make data` first.")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(str(value), fmt)
        except ValueError:
            continue
    return None


@lru_cache(maxsize=1)
def _snapshot_raw() -> str:
    with connect_ops() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = 'snapshot_at'").fetchone()
    if not row:
        raise RuntimeError("ops.sqlite has no snapshot_at. Re-run `make data`.")
    return row[0]


def snapshot_at() -> datetime:
    """The system's "now".

    Every elapsed-time calculation in the system reads this. Nothing in business logic
    calls datetime.now(), so a fee quoted in a test and the same fee quoted in the demo
    six weeks later are identical.
    """
    parsed = parse_dt(_snapshot_raw())
    if parsed is None:
        raise RuntimeError(f"Unparseable snapshot_at {_snapshot_raw()!r}")
    return parsed


def _account_clause(principal: Principal, alias: str = "") -> tuple[str, list]:
    """Build the account predicate. This is the injection point, and it is the only one."""
    accounts = visible_accounts(principal)
    if accounts is None:
        return "", []
    prefix = f"{alias}." if alias else ""
    placeholders = ",".join("?" for _ in accounts)
    return f" AND {prefix}account_id IN ({placeholders})", list(accounts)


def _apply(principal: Principal, kind: str, rows: list[sqlite3.Row]) -> list[dict]:
    """Run every row back through the gate, even ones the SQL predicate already scoped.

    Redundant by design. The predicate and the gate are two of the four enforcement
    points, and the whole point of defence in depth is that neither is trusted to be
    the only one working.
    """
    out = []
    for raw in rows:
        row = dict(raw)
        decision = authorize_row(principal, kind, row)
        if decision.effect is Effect.NOT_FOUND:
            continue
        out.append(redact(row, decision.redact_fields))
    return out


# --- accounts -----------------------------------------------------------------------


def get_account(principal: Principal, account_id: str | None = None) -> dict:
    """Fetch an account.

    Customers pass nothing - the account comes from the session. Staff may name one.
    A customer who names an account other than their own is ignored rather than
    obeyed, because the argument is not a source of authority.
    """
    target = account_id if principal.is_staff else principal.account_id
    if not target:
        raise NotFound("no account in scope")

    with connect_ops() as conn:
        row = conn.execute("SELECT * FROM accounts WHERE account_id = ?", (target,)).fetchone()
    if row is None:
        raise NotFound(f"account {target} not found")

    rows = _apply(principal, "account", [row])
    if not rows:
        raise NotFound(f"account {target} not found")
    return rows[0]


def list_accounts(principal: Principal) -> list[dict]:
    with connect_ops() as conn:
        clause, params = _account_clause(principal)
        rows = conn.execute(
            f"SELECT * FROM accounts WHERE 1=1{clause} ORDER BY account_id", params
        ).fetchall()
    return _apply(principal, "account", rows)


# --- orders -------------------------------------------------------------------------


def get_order(principal: Principal, order_id: str) -> dict:
    with connect_ops() as conn:
        clause, params = _account_clause(principal)
        row = conn.execute(
            f"SELECT * FROM orders WHERE order_id = ?{clause}", [order_id, *params]
        ).fetchone()
    if row is None:
        # Same message whether it never existed or belongs to another account.
        raise NotFound(f"order {order_id} not found")

    rows = _apply(principal, "order", [row])
    if not rows:
        raise NotFound(f"order {order_id} not found")
    return rows[0]


def list_orders(
    principal: Principal,
    status: str | None = None,
    lane: str | None = None,
    account_id: str | None = None,
    limit: int = 25,
) -> list[dict]:
    filters, params = "", []
    if status:
        filters += " AND status = ?"
        params.append(status.upper())
    if lane:
        filters += " AND lane = ?"
        params.append(lane.upper())
    # Only honoured for staff. For a customer the session predicate below wins, so a
    # customer passing someone else's account gets their own orders, not an error and
    # certainly not the other account's.
    if account_id and principal.is_staff:
        filters += " AND account_id = ?"
        params.append(account_id)

    clause, scope_params = _account_clause(principal)
    with connect_ops() as conn:
        rows = conn.execute(
            f"SELECT * FROM orders WHERE 1=1{filters}{clause}"
            f" ORDER BY booked_at DESC LIMIT ?",
            [*params, *scope_params, min(limit, 100)],
        ).fetchall()
    return _apply(principal, "order", rows)


# --- tickets ------------------------------------------------------------------------


def get_ticket(principal: Principal, ticket_id: str) -> dict:
    with connect_ops() as conn:
        clause, params = _account_clause(principal)
        row = conn.execute(
            f"SELECT * FROM tickets WHERE ticket_id = ?{clause}", [ticket_id, *params]
        ).fetchone()
    if row is None:
        raise NotFound(f"ticket {ticket_id} not found")

    rows = _apply(principal, "ticket", [row])
    if not rows:
        raise NotFound(f"ticket {ticket_id} not found")
    return rows[0]


def search_tickets(
    principal: Principal,
    status: str | None = None,
    severity: str | None = None,
    category: str | None = None,
    order_id: str | None = None,
    account_id: str | None = None,
    since_days: int | None = None,
    limit: int = 25,
) -> list[dict]:
    filters, params = "", []
    if status:
        filters += " AND status = ?"
        params.append(status.upper())
    if severity:
        filters += " AND severity = ?"
        params.append(severity)
    if category:
        filters += " AND category = ?"
        params.append(category)
    if order_id:
        filters += " AND order_id = ?"
        params.append(order_id)
    if account_id and principal.is_staff:
        filters += " AND account_id = ?"
        params.append(account_id)
    if since_days:
        cutoff = snapshot_at() - timedelta(days=since_days)
        filters += " AND created_at >= ?"
        params.append(cutoff.strftime("%Y-%m-%d %H:%M:%S"))

    clause, scope_params = _account_clause(principal)
    with connect_ops() as conn:
        rows = conn.execute(
            f"SELECT * FROM tickets WHERE 1=1{filters}{clause}"
            f" ORDER BY created_at DESC LIMIT ?",
            [*params, *scope_params, min(limit, 100)],
        ).fetchall()
    # internal_notes are stripped here, at the gate, for customer principals.
    return _apply(principal, "ticket", rows)


# --- historical resolutions (tier 5, advisory only) ---------------------------------


def find_precedent(principal: Principal, ticket_ids: list[str], limit: int = 5) -> list[dict]:
    """Past resolutions for context.

    Returned with `advisory_only` intact and the reliability note stripped for
    customers. The synthesiser treats these as precedent and is structurally unable to
    cite one as the basis for an entitlement - they carry no authority tier, and the
    citation path only accepts tiers.
    """
    if not ticket_ids:
        return []
    placeholders = ",".join("?" for _ in ticket_ids)
    clause, scope_params = _account_clause(principal)
    with connect_ops() as conn:
        rows = conn.execute(
            f"SELECT * FROM ticket_resolutions WHERE ticket_id IN ({placeholders})"
            f"{clause} ORDER BY resolved_at DESC LIMIT ?",
            [*ticket_ids, *scope_params, limit],
        ).fetchall()
    return _apply(principal, "resolution", rows)


# --- policy rates -------------------------------------------------------------------


def policy_rates(kind: str, scope: str, include_deprecated: bool = False) -> list[dict]:
    """Fetch candidate rates for a calculation, best authority first.

    Ordering by authority_tier is what makes the tier-1 override happen: the caller
    takes the lowest tier that has a matching band, so an agreement beats the SOP and
    the SOP beats the general policy, without anyone deciding that at request time.
    """
    # Qualified: both policy_rates and documents carry a `status` column.
    status_clause = "" if include_deprecated else " AND r.status = 'CURRENT'"
    with connect_docs() as conn:
        rows = conn.execute(
            f"SELECT r.*, d.title, d.version FROM policy_rates r"
            f" JOIN documents d ON d.doc_id = r.doc_id"
            f" WHERE r.kind = ? AND r.scope IN (?, '*'){status_clause}"
            f" ORDER BY r.authority_tier ASC",
            (kind, scope),
        ).fetchall()
    return [dict(row) for row in rows]


def document(doc_id: str) -> dict | None:
    with connect_docs() as conn:
        row = conn.execute("SELECT * FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
    return dict(row) if row else None


def documents() -> list[dict]:
    with connect_docs() as conn:
        rows = conn.execute(
            "SELECT * FROM documents ORDER BY authority_tier, doc_id"
        ).fetchall()
    return [dict(row) for row in rows]

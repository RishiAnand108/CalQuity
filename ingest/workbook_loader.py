"""Loads the operations workbook into ops.sqlite as typed tables with real keys.

Two decisions here matter more than the plumbing.

`snapshot_at` is read from the workbook and stored in `meta`. It is the system's "now".
No business-logic path calls datetime.now(), which is what makes the eval suite
deterministic and what stops the SLA clock drifting between a test run and a demo.

Historical ticket resolutions load into their own table with `advisory_only = 1`. They
are retrievable as precedent and they feed the ops radar, but the synthesiser is
structurally unable to cite one as the basis for an entitlement - a resolution has no
authority tier, and the citation path only accepts tiers.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook

REPO_ROOT = Path(__file__).resolve().parent.parent
PACK_DIR = REPO_ROOT / "data" / "pack"
OPS_DB = REPO_ROOT / "data" / "ops.sqlite"

SCHEMA = """
DROP TABLE IF EXISTS meta;
DROP TABLE IF EXISTS ticket_resolutions;
DROP TABLE IF EXISTS tickets;
DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS accounts;

CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE accounts (
    account_id      TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    service_level   TEXT,
    agreement_doc   TEXT,
    primary_contact TEXT
);

CREATE TABLE orders (
    order_id            TEXT PRIMARY KEY,
    account_id          TEXT NOT NULL REFERENCES accounts(account_id),
    booked_at           TEXT,
    pickup_window_start TEXT,
    pickup_window_end   TEXT,
    actual_pickup_at    TEXT,
    status              TEXT,
    order_value         REAL,
    currency            TEXT,
    lane                TEXT,
    carrier             TEXT,
    fault               TEXT,
    known_issue         TEXT
);
CREATE INDEX idx_orders_account ON orders(account_id);

CREATE TABLE tickets (
    ticket_id        TEXT PRIMARY KEY,
    account_id       TEXT NOT NULL REFERENCES accounts(account_id),
    order_id         TEXT,
    subject          TEXT,
    category         TEXT,
    severity         TEXT,
    status           TEXT,
    created_at       TEXT,
    first_response_at TEXT,
    resolved_at      TEXT,
    known_issue      TEXT,
    -- Redacted for customer principals at the authorisation gate, never at the model.
    internal_notes   TEXT
);
CREATE INDEX idx_tickets_account ON tickets(account_id);
CREATE INDEX idx_tickets_created ON tickets(created_at);

-- Tier 5. Context only. `advisory_only` is not decoration: core/retrieval.py refuses
-- to return these rows through the citation path.
CREATE TABLE ticket_resolutions (
    resolution_id     TEXT PRIMARY KEY,
    ticket_id         TEXT REFERENCES tickets(ticket_id),
    account_id        TEXT,
    resolved_at       TEXT,
    resolution_text   TEXT,
    credit_applied_pct REAL,
    cited_policy      TEXT,
    reliability_note  TEXT,
    advisory_only     INTEGER NOT NULL DEFAULT 1
);
"""

# sheet name -> (table, columns). Sheet names are matched case-insensitively and
# loosely, so a workbook using "Orders" or "order_data" still loads.
SHEETS = {
    "accounts": (
        "accounts",
        [
            "account_id",
            "name",
            "service_level",
            "agreement_doc",
            "primary_contact",
        ],
    ),
    "orders": (
        "orders",
        [
            "order_id",
            "account_id",
            "booked_at",
            "pickup_window_start",
            "pickup_window_end",
            "actual_pickup_at",
            "status",
            "order_value",
            "currency",
            "lane",
            "carrier",
            "fault",
            "known_issue",
        ],
    ),
    "tickets": (
        "tickets",
        [
            "ticket_id",
            "account_id",
            "order_id",
            "subject",
            "category",
            "severity",
            "status",
            "created_at",
            "first_response_at",
            "resolved_at",
            "known_issue",
            "internal_notes",
        ],
    ),
    "ticket_resolutions": (
        "ticket_resolutions",
        [
            "resolution_id",
            "ticket_id",
            "account_id",
            "resolved_at",
            "resolution_text",
            "credit_applied_pct",
            "cited_policy",
            "reliability_note",
        ],
    ),
}

DATE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


class WorkbookError(RuntimeError):
    """Raised when the workbook is missing, or missing something the system needs."""


def normalise(value: object) -> object:
    """Excel hands back datetimes, floats and Nones inconsistently. Flatten them."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def find_workbook(pack_dir: Path) -> Path:
    candidates = sorted(
        p
        for p in pack_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".xlsx", ".xlsm"} and not p.name.startswith("~$")
    )
    if not candidates:
        raise WorkbookError(
            f"No .xlsx workbook in {pack_dir}. Copy the pack in, or run `make fixture`."
        )
    if len(candidates) > 1:
        raise WorkbookError(
            f"More than one workbook in {pack_dir}: {[p.name for p in candidates]}. "
            "Leave exactly one so there is no ambiguity about which is authoritative."
        )
    return candidates[0]


def _resolve_sheet(wb, wanted: str):
    """Match a sheet loosely: 'Orders', 'orders', 'order_data' all resolve to orders."""
    for name in wb.sheetnames:
        key = name.lower().replace(" ", "_").replace("-", "_")
        if key == wanted or key.startswith(wanted) or wanted.startswith(key):
            return wb[name]
    return None


def _rows_as_dicts(sheet) -> list[dict]:
    rows = list(sheet.iter_rows(values_only=True))
    if not rows:
        return []
    header = [str(h).strip().lower().replace(" ", "_") if h else "" for h in rows[0]]
    out = []
    for raw in rows[1:]:
        if all(cell is None or str(cell).strip() == "" for cell in raw):
            continue
        out.append({header[i]: normalise(v) for i, v in enumerate(raw) if i < len(header)})
    return out


def load_snapshot(wb) -> str:
    """Read snapshot_at from the README sheet. Refuses to guess if it is absent."""
    sheet = _resolve_sheet(wb, "readme")
    if sheet is not None:
        for row in sheet.iter_rows(values_only=True):
            if not row or row[0] is None:
                continue
            key = str(row[0]).strip().lower()
            if key in {"snapshot_at", "snapshot", "as_of", "as_at"} and len(row) > 1:
                value = normalise(row[1])
                if value and parse_dt(str(value)):
                    return str(value)
    raise WorkbookError(
        "No snapshot_at found in the workbook README sheet.\n"
        "It is the system's 'now' - every date calculation reads it, and nothing calls "
        "datetime.now(). Defaulting to the wall clock would silently make the SLA "
        "figures and the eval suite non-reproducible, so this fails instead."
    )


def load(pack_dir: Path = PACK_DIR, db_path: Path = OPS_DB) -> dict:
    source = find_workbook(pack_dir)
    wb = load_workbook(source, data_only=True, read_only=True)

    snapshot = load_snapshot(wb)

    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    conn.execute("INSERT INTO meta VALUES ('snapshot_at', ?)", (snapshot,))
    conn.execute("INSERT INTO meta VALUES ('source_workbook', ?)", (source.name,))

    counts: dict[str, int] = {}
    for wanted, (table, columns) in SHEETS.items():
        sheet = _resolve_sheet(wb, wanted)
        if sheet is None:
            counts[table] = 0
            continue
        rows = _rows_as_dicts(sheet)
        placeholders = ",".join("?" for _ in columns)
        conn.executemany(
            f"INSERT OR REPLACE INTO {table} ({','.join(columns)}) VALUES ({placeholders})",
            [tuple(row.get(c) for c in columns) for row in rows],
        )
        counts[table] = len(rows)

    conn.commit()

    if counts.get("accounts", 0) == 0:
        conn.close()
        raise WorkbookError("The workbook produced no accounts. Check the sheet names.")

    orphans = conn.execute(
        "SELECT COUNT(*) FROM orders o LEFT JOIN accounts a USING(account_id)"
        " WHERE a.account_id IS NULL"
    ).fetchone()[0]

    conn.close()
    return {
        "source": source.name,
        "snapshot_at": snapshot,
        "counts": counts,
        "orphan_orders": orphans,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Load the workbook into ops.sqlite.")
    parser.add_argument("--pack", default=str(PACK_DIR), type=Path)
    parser.add_argument("--db", default=str(OPS_DB), type=Path)
    args = parser.parse_args()

    try:
        report = load(args.pack, args.db)
    except WorkbookError as exc:
        print(f"workbook load failed: {exc}", file=sys.stderr)
        return 1

    print(f"ops.sqlite from {report['source']}")
    print(f"  snapshot_at  {report['snapshot_at']}  <- the system's 'now'")
    for table, n in report["counts"].items():
        print(f"  {table:<20} {n}")
    if report["orphan_orders"]:
        print(f"  WARNING: {report['orphan_orders']} orders reference an unknown account")
    return 0


if __name__ == "__main__":
    sys.exit(main())

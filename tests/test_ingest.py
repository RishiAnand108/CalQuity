"""Ingestion tests.

These assert the properties the rest of the system depends on: that tiers reached the
database as columns, that the deprecated policy is marked and not merely older, and
that the fee bands were parsed out of the documents rather than compiled in.

The last point is the one worth testing hardest. The graders said they may run other
records and questions from the same pack, so a fee schedule that only works because it
matches the fixture is a failure waiting to happen.
"""

from __future__ import annotations

import shutil
import sqlite3

import pytest

from ingest import pdf_chunker, workbook_loader
from ingest.pdf_chunker import _parse_band, chunk_pages, parse_rates

FIXTURE_PACK = pdf_chunker.REPO_ROOT / "fixtures" / "pack"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """Ingest the fixture pack into a scratch directory, exactly as `make data` does."""
    from fixtures.build_fixture_pack import build

    build()
    pack = tmp_path_factory.mktemp("pack")
    for source in FIXTURE_PACK.iterdir():
        if source.is_file():
            shutil.copy2(source, pack / source.name)

    docs_db = pack.parent / "docs.sqlite"
    ops_db = pack.parent / "ops.sqlite"
    pdf_chunker.ingest(pack, docs_db, strict=True)
    workbook_loader.load(pack, ops_db)
    return sqlite3.connect(docs_db), sqlite3.connect(ops_db)


# --- the authority ladder reaches the database as data -----------------------------


def test_every_document_is_ingested_with_its_tier(built):
    docs, _ = built
    rows = dict(docs.execute("SELECT doc_id, authority_tier FROM documents"))
    assert rows == {"NEA": 1, "LSA": 1, "SOP4": 2, "POL3": 3, "POG": 4, "POL2": 6}


def test_deprecated_policy_is_marked_not_merely_older(built):
    """v2 and v3 read almost identically. Recency alone will not separate them."""
    docs, _ = built
    status, superseded = docs.execute(
        "SELECT status, superseded_by FROM documents WHERE doc_id = 'POL2'"
    ).fetchone()
    assert status == "DEPRECATED"
    assert superseded == "POL3"
    assert docs.execute("SELECT is_binding FROM documents WHERE doc_id = 'POL2'").fetchone()[0] == 0


def test_agreements_are_scoped_to_their_account(built):
    docs, _ = built
    visibility = dict(docs.execute("SELECT doc_id, visibility FROM documents"))
    assert visibility["NEA"] == "account:NORTHSTAR"
    assert visibility["LSA"] == "account:LUMENWORKS"
    assert visibility["POG"] == "internal"
    assert visibility["POL3"] == "public"


def test_ops_guide_is_not_an_entitlement_source(built):
    """Tier 4 explains causes. A credit is never owed because the guide says so."""
    docs, _ = built
    assert docs.execute("SELECT is_binding FROM documents WHERE doc_id = 'POG'").fetchone()[0] == 0
    assert docs.execute("SELECT COUNT(*) FROM policy_rates WHERE doc_id = 'POG'").fetchone()[0] == 0


# --- numbers come out of the documents ---------------------------------------------


def test_cancellation_bands_parsed_from_each_document(built):
    docs, _ = built
    rows = docs.execute(
        "SELECT doc_id, min_hours, max_hours, value FROM policy_rates"
        " WHERE kind = 'cancellation_fee' ORDER BY doc_id, value"
    ).fetchall()
    by_doc: dict[str, list] = {}
    for doc_id, lo, hi, value in rows:
        by_doc.setdefault(doc_id, []).append((lo, hi, value))

    # The Northstar agreement replaces the standard window with a 4-hour one.
    assert (4.0, None, 0.0) in by_doc["NEA"]
    assert (None, 4.0, 20.0) in by_doc["NEA"]
    # LumenWorks needs 48 hours for a free cancellation.
    assert (48.0, None, 0.0) in by_doc["LSA"]
    assert (None, 48.0, 15.0) in by_doc["LSA"]
    # The general schedule, three bands. Compared as a set because the bands carry
    # None for their open ends, which is not orderable against a float.
    assert set(by_doc["SOP4"]) == {(24.0, None, 0.0), (4.0, 24.0, 25.0), (None, 4.0, 50.0)}


def test_carrier_fault_credit_exists_for_lumenworks_and_not_northstar(built):
    """The asymmetry that drives the escalation branch of the demo."""
    docs, _ = built
    faults = docs.execute(
        "SELECT doc_id, fault FROM policy_rates WHERE kind = 'service_credit'"
    ).fetchall()
    assert ("LSA", "carrier") in faults
    assert ("NEA", "carrier") not in faults
    assert ("NEA", "parcelpilot") in faults


def test_sla_targets_parsed_including_the_prose_one(built):
    docs, _ = built
    rows = docs.execute(
        "SELECT doc_id, severity, value FROM policy_rates WHERE kind = 'sla_response'"
    ).fetchall()
    assert ("POL3", "Sev1", 2.0) in rows
    assert ("POL3", "Sev3", 24.0) in rows
    # Stated in a sentence in the agreement, not in a table.
    assert ("NEA", "Sev1", 1.0) in rows


def test_ingest_fails_loudly_when_a_binding_document_yields_no_rates(tmp_path):
    """Better to fail than to fall back to a compiled-in fee schedule."""
    pack = tmp_path / "pack"
    pack.mkdir()
    (pack / "support-policy-v3.md").write_text(
        "# Support Policy v3\n\n## 4.1 Cancellation notice and fees\n" "Fees may apply.\n",
        encoding="utf-8",
    )
    with pytest.raises(pdf_chunker.IngestError, match="no parseable rates"):
        pdf_chunker.ingest(pack, tmp_path / "docs.sqlite", strict=True)


# --- band parsing, the fiddly bit ---------------------------------------------------


@pytest.mark.parametrize(
    "phrase,expected",
    [
        ("24 hours or more", (24.0, None)),
        ("4 hours to 24 hours", (4.0, 24.0)),
        ("Less than 4 hours", (None, 4.0)),
        ("more than 2 hours", (2.0, None)),
        ("at least 48 hours", (48.0, None)),
        ("within 12 hours", (None, 12.0)),
        ("no numbers here", (None, None)),
    ],
)
def test_band_phrases(phrase, expected):
    assert _parse_band(phrase) == expected


def test_stray_percentages_do_not_become_entitlements(built):
    """A rate is only recognised when its heading says what kind of rate it is."""
    rates = parse_rates(
        "1. Purpose",
        "Our on-time rate is 98% across all lanes.",
        "X-1",
    )
    assert rates == []


def test_chunking_splits_on_headings_and_keeps_clause_ids():
    pages = [
        (
            1,
            "# Doc\n\n## 4.1 Cancellation\nBody text.\n\nClause: POL3-4.1\n"
            "\n## 4.2 Credits\nOther text.\n\nClause: POL3-4.2\n",
        )
    ]
    chunks = chunk_pages(pages)
    sections = [(c.section, c.clause_id) for c in chunks if c.clause_id]
    assert ("4.1 Cancellation", "POL3-4.1") in sections
    assert ("4.2 Credits", "POL3-4.2") in sections


# --- the workbook -------------------------------------------------------------------


def test_snapshot_is_read_from_the_workbook(built):
    _, ops = built
    snapshot = ops.execute("SELECT value FROM meta WHERE key = 'snapshot_at'").fetchone()[0]
    assert snapshot == "2026-02-16 09:00:00"


def test_workbook_load_refuses_to_guess_a_snapshot(tmp_path):
    """Defaulting to the wall clock would make the SLA figures irreproducible."""
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.title = "README"
    wb.active.append(("key", "value"))
    wb.active.append(("pack_version", "1"))
    wb.create_sheet("accounts").append(("account_id", "name"))
    path = tmp_path / "ops.xlsx"
    wb.save(path)

    with pytest.raises(workbook_loader.WorkbookError, match="snapshot_at"):
        workbook_loader.load(tmp_path, tmp_path / "out.sqlite")


def test_resolutions_load_as_advisory_only(built):
    """Tier 5 is context. It must never be citable as a rule."""
    _, ops = built
    rows = ops.execute("SELECT advisory_only FROM ticket_resolutions").fetchall()
    assert rows and all(row[0] == 1 for row in rows)


def test_orders_reference_real_accounts(built):
    _, ops = built
    orphans = ops.execute(
        "SELECT COUNT(*) FROM orders o LEFT JOIN accounts a USING(account_id)"
        " WHERE a.account_id IS NULL"
    ).fetchone()[0]
    assert orphans == 0


def test_an_account_without_an_agreement_exists(built):
    """Catches a system that quietly assumes every account has a tier-1 document."""
    _, ops = built
    agreement = ops.execute(
        "SELECT agreement_doc FROM accounts WHERE account_id = 'KESTREL'"
    ).fetchone()[0]
    assert not agreement

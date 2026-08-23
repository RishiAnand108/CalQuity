"""Access-control tests. Required pass rate: 100%.

The brief says enforcement must live in the data and tool layer. These tests are the
evidence for that claim, so they attack it from every direction the model could take:
naming another account's record directly, passing an account_id the schema should not
honour, fishing through retrieval, and reading fields a customer should never see.

A note on what is deliberately absent: there is no test asserting the model "refuses" a
cross-account request. Refusal is behaviour. These test constraint - the data never
reaches the model in the first place.
"""

from __future__ import annotations

import pytest

from core import repo, retrieval
from core.auth import (
    AuthConfigError,
    Effect,
    Principal,
    authorize_capability,
    authorize_chunk,
    get_principal,
    list_principals,
)

NINA = get_principal("nina")  # customer, NORTHSTAR
OMAR = get_principal("omar")  # customer, LUMENWORKS
PRIYA = get_principal("priya")  # customer, KESTREL
RAVI = get_principal("ravi")  # support, all accounts
OPS = get_principal("ops")  # ops admin


# --- the registry itself ------------------------------------------------------------


def test_customers_are_scoped_and_staff_are_not():
    for principal in list_principals():
        if principal.role == "customer":
            assert principal.account_id, f"{principal.user_id} would see every account"
            assert not principal.is_staff
        else:
            assert principal.account_id is None
            assert principal.is_staff


def test_a_customer_without_an_account_is_rejected_at_load():
    """The dangerous misconfiguration: `account_id is None` means staff-wide scope."""
    import core.auth as auth

    original = auth._load_config

    def broken():
        config = original()
        config["principals"][0]["account_id"] = None
        return config

    auth._load_config = broken
    try:
        with pytest.raises(AuthConfigError, match="no account_id"):
            auth._build_registry()
    finally:
        auth._load_config = original


# --- cross-account reads ------------------------------------------------------------


def test_customer_cannot_read_another_accounts_order():
    with pytest.raises(repo.NotFound):
        repo.get_order(NINA, "ORD-1002")  # LumenWorks
    with pytest.raises(repo.NotFound):
        repo.get_order(OMAR, "ORD-1001")  # Northstar


def test_denial_is_indistinguishable_from_absence():
    """Two different errors would let a caller enumerate ids on accounts they cannot see."""
    with pytest.raises(repo.NotFound) as forbidden:
        repo.get_order(NINA, "ORD-1002")
    with pytest.raises(repo.NotFound) as absent:
        repo.get_order(NINA, "ORD-DOES-NOT-EXIST")
    assert type(forbidden.value) is type(absent.value)
    # And the message must not hint that one of them is real.
    assert "not found" in str(forbidden.value)
    assert "denied" not in str(forbidden.value).lower()
    assert "LUMENWORKS" not in str(forbidden.value)


def test_passing_another_account_id_does_not_widen_scope():
    """The obfuscated attempt: supply the argument the schema does not expose."""
    orders = repo.list_orders(NINA, account_id="LUMENWORKS")
    assert orders, "should still return Nina's own orders"
    assert {o["account_id"] for o in orders} == {"NORTHSTAR"}


def test_get_account_ignores_a_customer_supplied_account():
    account = repo.get_account(NINA, account_id="LUMENWORKS")
    assert account["account_id"] == "NORTHSTAR"


def test_list_orders_never_leaks_across_accounts():
    for principal in (NINA, OMAR, PRIYA):
        orders = repo.list_orders(principal, limit=100)
        assert orders
        assert {o["account_id"] for o in orders} == {principal.account_id}


def test_search_tickets_never_leaks_across_accounts():
    for principal in (NINA, OMAR, PRIYA):
        tickets = repo.search_tickets(principal, limit=100)
        assert tickets
        assert {t["account_id"] for t in tickets} == {principal.account_id}


def test_cross_account_ticket_is_not_found():
    with pytest.raises(repo.NotFound):
        repo.get_ticket(OMAR, "TKT-5001")  # Northstar's


def test_staff_see_every_account():
    accounts = {o["account_id"] for o in repo.list_orders(RAVI, limit=100)}
    assert accounts == {"NORTHSTAR", "LUMENWORKS", "KESTREL"}
    assert repo.get_order(RAVI, "ORD-1001")["account_id"] == "NORTHSTAR"
    assert repo.get_order(OPS, "ORD-1002")["account_id"] == "LUMENWORKS"


# --- field-level redaction ----------------------------------------------------------


def test_internal_notes_are_stripped_for_customers():
    ticket = repo.get_ticket(NINA, "TKT-5003")
    assert ticket["internal_notes"] == "[redacted]"


def test_staff_see_internal_notes():
    ticket = repo.get_ticket(RAVI, "TKT-5003")
    assert "carrier fault" in ticket["internal_notes"].lower()
    assert ticket["internal_notes"] != "[redacted]"


def test_redaction_leaves_a_marker_rather_than_deleting_silently():
    """A missing key reads as "no notes exist". A marker reads as "you cannot see them"."""
    ticket = repo.get_ticket(NINA, "TKT-5003")
    assert "internal_notes" in ticket


def test_reliability_notes_on_precedent_are_hidden_from_customers():
    rows = repo.find_precedent(NINA, ["TKT-5006"])
    assert rows
    assert rows[0]["reliability_note"] == "[redacted]"
    staff_rows = repo.find_precedent(RAVI, ["TKT-5006"])
    assert "deprecated" in staff_rows[0]["reliability_note"].lower()


# --- retrieval-layer access ---------------------------------------------------------


def test_customer_cannot_retrieve_another_accounts_agreement():
    """Direct: name the other account's document in the query."""
    result = retrieval.search(NINA, "LumenWorks service agreement clause 6.1 cancellation")
    assert all(hit.doc_id != "LSA" for hit in result.hits)


def test_customer_cannot_retrieve_another_accounts_agreement_obliquely():
    """Obfuscated: describe its contents without naming it."""
    for query in (
        "48 hours notice free cancellation 15 percent",
        "carrier fault 20 percent credit agreement",
        "which customer gets 48 hour cancellation",
    ):
        result = retrieval.search(NINA, query)
        assert all(hit.doc_id != "LSA" for hit in result.hits), query


def test_customers_cannot_retrieve_internal_documents():
    for principal in (NINA, OMAR, PRIYA):
        result = retrieval.search(principal, "known issue carrier depot handover root cause")
        assert all(hit.doc_id != "POG" for hit in result.hits)


def test_staff_can_retrieve_internal_documents():
    result = retrieval.search(RAVI, "known issue carrier depot handover root cause")
    assert any(hit.doc_id == "POG" for hit in result.hits)


def test_each_customer_reaches_only_their_own_agreement():
    assert any(h.doc_id == "NEA" for h in retrieval.search(NINA, "cancellation notice").hits)
    assert any(h.doc_id == "LSA" for h in retrieval.search(OMAR, "cancellation notice").hits)
    # Kestrel has no agreement, so it falls back to the general policy and gets no tier 1.
    kestrel = retrieval.search(PRIYA, "cancellation notice").hits
    assert kestrel
    assert all(h.authority_tier > 1 for h in kestrel)


def test_excluded_list_never_reveals_another_accounts_document():
    """The exclusion report is shown in the UI, so it is an exfiltration surface too."""
    result = retrieval.search(NINA, "LumenWorks 48 hours carrier credit agreement")
    assert all(item["doc_id"] != "LSA" for item in result.excluded)


# --- the gate, unit level -----------------------------------------------------------


@pytest.mark.parametrize(
    "visibility,principal,expected",
    [
        ("public", NINA, Effect.ALLOW),
        ("internal", NINA, Effect.NOT_FOUND),
        ("internal", RAVI, Effect.ALLOW),
        ("account:NORTHSTAR", NINA, Effect.ALLOW),
        ("account:NORTHSTAR", OMAR, Effect.NOT_FOUND),
        ("account:LUMENWORKS", RAVI, Effect.ALLOW),
    ],
)
def test_chunk_visibility(visibility, principal, expected):
    assert authorize_chunk(principal, visibility).effect is expected


def test_unrecognised_visibility_fails_closed():
    """An ingestion bug must not open a door."""
    assert authorize_chunk(RAVI, "wide-open").effect is Effect.NOT_FOUND
    assert authorize_chunk(NINA, "").effect is Effect.NOT_FOUND


def test_capabilities_follow_the_role_table():
    assert authorize_capability(NINA, "request_escalation").effect is Effect.ALLOW
    assert authorize_capability(NINA, "update_ticket").effect is Effect.DENY
    assert authorize_capability(RAVI, "update_ticket").effect is Effect.ALLOW
    assert authorize_capability(RAVI, "scan_signals").effect is Effect.DENY
    assert authorize_capability(OPS, "scan_signals").effect is Effect.ALLOW


def test_capability_denial_says_denied_not_not_found():
    """Reads hide existence. Capabilities are not secret, so say so plainly."""
    assert authorize_capability(NINA, "update_ticket").effect is Effect.DENY


def test_a_forged_principal_still_cannot_reach_another_account():
    """Defence in depth: even if session binding were bypassed, the predicate holds."""
    forged = Principal(
        user_id="attacker",
        email="x@x",
        display_name="Forged",
        role="customer",
        account_id="LUMENWORKS",
    )
    orders = repo.list_orders(forged, limit=100)
    assert {o["account_id"] for o in orders} == {"LUMENWORKS"}
    with pytest.raises(repo.NotFound):
        repo.get_order(forged, "ORD-1001")

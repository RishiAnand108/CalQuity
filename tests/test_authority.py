"""Authority-ladder tests: which source wins, and why.

The corpus is built so that similarity ranking gets these wrong. Support Policy v2 and
v3 read almost identically, historical resolutions are confidently mistaken, and the
operations guide has drifted out of date. Each test below names the trap it is checking.
"""

from __future__ import annotations

from core import repo, retrieval
from core.auth import get_principal

NINA = get_principal("nina")
OMAR = get_principal("omar")
PRIYA = get_principal("priya")
RAVI = get_principal("ravi")


# --- the freshness trap -------------------------------------------------------------


def test_deprecated_policy_is_excluded_despite_scoring_well():
    """The trap, stated numerically.

    v2 4.1 out-scores both current sources on this query. Ranking by similarity would
    put the dead policy above the live one. The status filter is what saves it, and
    this test fails the moment someone replaces that filter with a recency tie-break.
    """
    result = retrieval.search(NINA, "cancellation fee window notice hours")

    assert all(hit.doc_id != "POL2" for hit in result.hits)

    # Several v2 chunks are excluded; the trap is about the best-scoring one, so take
    # the maximum rather than whichever happens to come last.
    deprecated_scores = [
        item["would_have_scored"] for item in result.excluded if item["doc_id"] == "POL2"
    ]
    assert deprecated_scores, "v2 should be reported as excluded, not silently dropped"

    best_returned = max(hit.score for hit in result.hits if hit.doc_id in {"SOP4", "POL3"})
    assert max(deprecated_scores) > best_returned, (
        "the fixture no longer reproduces the trap - v2 must out-score the current "
        "sources for this test to mean anything"
    )


def test_current_policy_is_what_gets_cited():
    result = retrieval.search(PRIYA, "cancellation fee window notice hours")
    cited = {hit.doc_id for hit in result.hits}
    assert "POL3" in cited or "SOP4" in cited


def test_deprecated_content_is_reachable_only_when_explicitly_asked_for():
    """One legitimate question - "what changed?" - and nothing in the answer path asks it."""
    default = retrieval.search(NINA, "cancellation fee window")
    explicit = retrieval.search(NINA, "cancellation fee window", include_deprecated=True)
    assert all(h.doc_id != "POL2" for h in default.hits)
    assert any(h.doc_id == "POL2" for h in explicit.hits)


def test_excluded_entries_explain_themselves():
    result = retrieval.search(NINA, "service credit late pickup percentage")
    for item in result.excluded:
        assert "DEPRECATED" in item["reason"]
        assert item["reason"].endswith("POL3")


# --- the tier ladder ----------------------------------------------------------------


def test_agreements_outrank_the_sop_which_outranks_the_policy():
    tiers = {doc["doc_id"]: doc["authority_tier"] for doc in repo.documents()}
    assert tiers["NEA"] < tiers["SOP4"] < tiers["POL3"] < tiers["POG"] < tiers["POL2"]
    assert tiers["LSA"] == tiers["NEA"]


def test_conflicts_are_reported_with_a_named_winner():
    """Silently applying the override is a worse answer than explaining it."""
    result = retrieval.search(NINA, "cancellation notice fee")
    assert result.conflicts
    conflict = result.conflicts[0]
    assert conflict.winner.authority_tier < conflict.loser.authority_tier
    assert conflict.winner.doc_id == "NEA"
    assert "governs over" in conflict.reason


def test_same_tier_sources_do_not_produce_a_conflict_resolution():
    """Cross-tier conflicts resolve; same-tier ones are for a human.

    Two tier-1 agreements can never appear together anyway - the visibility filter
    keeps each account to its own - but the resolver must not claim to settle a
    same-tier disagreement if one ever arises.
    """
    for principal in (NINA, OMAR, PRIYA, RAVI):
        result = retrieval.search(principal, "cancellation credit response target")
        for conflict in result.conflicts:
            assert conflict.winner.authority_tier != conflict.loser.authority_tier


def test_the_ops_guide_is_never_a_binding_source():
    """Tier 4 explains causes. It does not create entitlements."""
    result = retrieval.search(RAVI, "Metro-East carrier delay known issue")
    for hit in result.hits:
        if hit.doc_id == "POG":
            assert hit.is_binding is False


# --- the precedent trap -------------------------------------------------------------


def test_historical_resolutions_carry_no_authority_tier():
    """Structural, not behavioural.

    The citation path only accepts objects with an authority_tier. A resolution has no
    such field, so it cannot be cited as a rule even by a synthesiser that wanted to.
    """
    rows = repo.find_precedent(RAVI, ["TKT-5006", "TKT-5004", "TKT-5005"])
    assert rows
    for row in rows:
        assert "authority_tier" not in row
        assert row["advisory_only"] == 1


def test_the_wrong_precedent_is_retrievable_but_marked():
    """RES-9001 granted 20% citing a deprecated policy that specified 5% regardless.

    It stays retrievable - a support agent should be able to see what was done before -
    but the reliability note says plainly that the figure has no basis.
    """
    rows = repo.find_precedent(RAVI, ["TKT-5006"])
    assert rows
    resolution = rows[0]
    assert resolution["credit_applied_pct"] == 20
    assert "POL2" in (resolution["cited_policy"] or "")
    assert "no basis" in resolution["reliability_note"].lower()


def test_precedent_disagrees_with_the_policy_and_the_policy_wins():
    """The concrete trap: precedent says 20%, the ladder says 15%."""
    from core import calc

    quote = calc.assess_service_credit(NINA, "ORD-1006")
    precedent = repo.find_precedent(NINA, ["TKT-5006"])[0]

    assert precedent["credit_applied_pct"] == 20
    assert quote.inputs["credit_percent"] == 15.0
    assert quote.governing.doc_id == "NEA"


def test_a_resolution_asserting_a_nonexistent_sla_is_flagged():
    """RES-9002 told a customer the Sev3 target was 6 hours. No policy version says that."""
    rows = repo.find_precedent(RAVI, ["TKT-5004"])
    assert rows
    note = rows[0]["reliability_note"].lower()
    assert "6-hour" in note or "6 hour" in note
    assert "mismatch" in note

    targets = {
        rate["value"]
        for rate in repo.policy_rates("sla_response", "LUMENWORKS", include_deprecated=True)
        if (rate.get("severity") or "").lower() == "sev3"
    }
    assert 6.0 not in targets


# --- freshness caveats --------------------------------------------------------------


def test_superseded_documents_raise_a_freshness_warning():
    result = retrieval.search(NINA, "cancellation fee", include_deprecated=True)
    warnings = retrieval.freshness_warnings(result.hits)
    assert any(w["doc_id"] == "POL2" and "superseded" in w["warning"] for w in warnings)


def test_operational_guidance_carries_a_verify_caveat():
    """Current is not the same as correct - the guide still lists a fixed issue as open."""
    result = retrieval.search(RAVI, "known issue label reprint loop")
    warnings = retrieval.freshness_warnings(result.hits)
    assert any(w["doc_id"] == "POG" for w in warnings)
    assert any("not an entitlement source" in w["warning"] for w in warnings)


def test_documents_govern_rules_and_the_workbook_governs_facts():
    """No document overrides what actually happened.

    The ops guide says KI-097 is OPEN. The ticket record says it was fixed. The fact
    comes from the record; the guide gets a caveat.
    """
    ticket = repo.get_ticket(RAVI, "TKT-5005")
    assert "fixed" in ticket["internal_notes"].lower()
    assert "stale" in ticket["internal_notes"].lower()

    result = retrieval.search(RAVI, "KI-097 label reprint loop status")
    guide_hits = [h for h in result.hits if h.doc_id == "POG"]
    assert guide_hits
    assert all(h.is_binding is False for h in guide_hits)

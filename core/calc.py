"""Deterministic calculators for fees, credits and SLA clocks.

Cancellation fees, credit percentages and SLA targets are policy applied to numbers. An
LLM doing that arithmetic inline is the single most likely source of a confidently
wrong answer, which is exactly the failure the brief names. So the model never
computes: it calls one of these, and each returns the figure, every input that produced
it, and the clause that governed.

No figures live in this file. Every band and percentage is read from `policy_rates`,
which ingestion parsed out of the documents. Change the fee schedule in a document,
re-run `make data`, and the quoted fee changes with no code edit.

Resolution rule, applied identically by all three: among rates whose band matches, take
the lowest authority tier. That is the tier-1 override, and it happens in code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from core import repo
from core.auth import Principal


class NotCalculable(ValueError):
    """Raised when the pack does not contain a rule covering this case.

    This is not a failure - it is the signal that drives escalation. An agreement
    silent on carrier fault produces this, and the correct response is a human, not a
    guess.
    """

    def __init__(self, message: str, *, escalate_because: str = "") -> None:
        super().__init__(message)
        self.escalate_because = escalate_because or message


@dataclass
class Citation:
    doc_id: str
    title: str
    clause_id: str | None
    authority_tier: int
    version: str | None

    def as_dict(self) -> dict:
        return {
            "doc_id": self.doc_id,
            "title": self.title,
            "clause_id": self.clause_id,
            "authority_tier": self.authority_tier,
            "version": self.version,
        }


@dataclass
class Quote:
    """A computed figure, its inputs, and what governed it.

    `inputs` exists so the trace panel can show the arithmetic. `overridden` exists so
    the answer can say the override out loud instead of silently applying it, which is
    a worse answer even when the number is right.
    """

    kind: str
    value: float
    unit: str
    inputs: dict
    governing: Citation
    overridden: list[Citation] = field(default_factory=list)
    note: str = ""

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "value": self.value,
            "unit": self.unit,
            "inputs": self.inputs,
            "governing": self.governing.as_dict(),
            "overridden": [c.as_dict() for c in self.overridden],
            "note": self.note,
        }


def _citation(rate: dict) -> Citation:
    return Citation(
        doc_id=rate["doc_id"],
        title=rate["title"],
        clause_id=rate.get("clause_id"),
        authority_tier=rate["authority_tier"],
        version=rate.get("version"),
    )


def _band_matches(rate: dict, hours: float) -> bool:
    """Half-open band: [min, max). Open ends are None."""
    lo, hi = rate.get("min_hours"), rate.get("max_hours")
    if lo is not None and hours < lo:
        return False
    return not (hi is not None and hours >= hi)


def _hours_between(start: datetime, end: datetime) -> float:
    return round((end - start).total_seconds() / 3600.0, 4)


def _counterfactual(beaten: list[dict], hours: float | None) -> dict | None:
    """What would have governed if the winning tier did not exist.

    Resolved with the same rules rather than by taking whichever beaten row sorts
    first. SOP v4 carries both a ">2 hours / 10%" and a ">6 hours / 25%" band, so on a
    seven-hour delay the honest counterfactual is 25%. Picking arbitrarily would make
    the override sentence in the answer quietly wrong, which is worse than omitting it.
    """
    if not beaten:
        return None
    try:
        governing, _ = _resolve(beaten, hours)
    except NotCalculable:
        return None
    return governing


def _override_note(governing: dict, beaten: list[dict], hours: float | None, verb: str) -> str:
    """Say the override out loud, but only when it changed the outcome.

    An override that lands on the same figure is not worth a sentence - it reads as
    significant and tells the reader nothing.
    """
    other = _counterfactual(beaten, hours)
    if other is None or other["value"] == governing["value"]:
        return ""
    direction = "more" if other["value"] > governing["value"] else "less"
    return (
        f"{governing['title']} governs and overrides {other['title']}, which would "
        f"have {verb} {other['value']:g}% - {direction} than the "
        f"{governing['value']:g}% that applies."
    )


def _counterfactual_inputs(beaten: list[dict], hours: float | None, order_value: float) -> dict:
    """The overridden figure, in money as well as in percent.

    Answers naturally reach for it - "your agreement waives the 25% the SOP would have
    charged, which on this order is $1,200". Without it the model has to do that
    multiplication itself, which is precisely the arithmetic this module exists to take
    away from it, and the grounding check will reject the answer for containing a
    number no tool produced.
    """
    other = _counterfactual(beaten, hours)
    if other is None:
        return {}
    return {
        "overridden_percent": other["value"],
        "overridden_amount": round(order_value * other["value"] / 100.0, 2),
        "overridden_source": other["doc_id"],
    }


def _resolve(candidates: list[dict], hours: float | None = None) -> tuple[dict, list[dict]]:
    """Pick the governing rate and report which ones it beat.

    Candidates arrive ordered by authority tier. Among those whose band matches, the
    lowest tier wins. Within a tier, the most specific band wins - a rate with a
    narrower band beats a catch-all, which is what makes SOP4's ">6 hours" 25% band
    beat its own ">2 hours" 10% band on a seven-hour delay.
    """
    matching = [r for r in candidates if hours is None or _band_matches(r, hours)]
    if not matching:
        raise NotCalculable("no rate band covers this case")

    best_tier = min(r["authority_tier"] for r in matching)
    in_tier = [r for r in matching if r["authority_tier"] == best_tier]

    def specificity(rate: dict) -> tuple:
        lo = rate.get("min_hours")
        hi = rate.get("max_hours")
        bounded = (lo is not None) + (hi is not None)
        # A higher lower-bound is the more specific of two open-ended bands.
        return (bounded, lo if lo is not None else -1)

    governing = sorted(in_tier, key=specificity, reverse=True)[0]
    beaten = [r for r in matching if r["authority_tier"] > best_tier]
    return governing, beaten


# --- cancellation -------------------------------------------------------------------


def quote_cancellation(principal: Principal, order_id: str) -> Quote:
    """What it costs this account to cancel this order, and which clause says so."""
    order = repo.get_order(principal, order_id)

    if (order.get("status") or "").upper() == "CANCELLED":
        raise NotCalculable(
            f"{order_id} is already cancelled",
            escalate_because="the order is already cancelled, so no fee applies",
        )

    window_start = repo.parse_dt(order.get("pickup_window_start"))
    if window_start is None:
        raise NotCalculable(
            f"{order_id} has no scheduled pickup window recorded",
            escalate_because="the operational record has no pickup window to measure notice from",
        )

    now = repo.snapshot_at()
    notice_hours = _hours_between(now, window_start)
    value = float(order.get("order_value") or 0.0)

    candidates = repo.policy_rates("cancellation_fee", order["account_id"])
    if not candidates:
        raise NotCalculable(
            "no cancellation fee schedule found in the pack",
            escalate_because="the documentation does not contain a cancellation schedule",
        )

    if notice_hours < 0:
        # The pickup window has already opened. Nothing in the pack covers cancelling
        # after the fact, so this goes to a human rather than to the tightest band.
        raise NotCalculable(
            f"{order_id} pickup window opened {abs(notice_hours):.1f}h ago",
            escalate_because=(
                "the pickup window has already opened and the pack does not cover "
                "cancellation after that point"
            ),
        )

    governing, beaten = _resolve(candidates, notice_hours)
    fee = round(value * governing["value"] / 100.0, 2)

    note = _override_note(governing, beaten, notice_hours, "charged")

    return Quote(
        kind="cancellation_fee",
        value=fee,
        unit=order.get("currency") or "USD",
        inputs={
            "order_id": order_id,
            "order_value": value,
            "snapshot_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            "pickup_window_start": order.get("pickup_window_start"),
            "notice_hours": notice_hours,
            "fee_percent": governing["value"],
            "band": _band_label(governing),
            **_counterfactual_inputs(beaten, notice_hours, value),
        },
        governing=_citation(governing),
        overridden=[_citation(r) for r in beaten],
        note=note,
    )


def _band_label(rate: dict) -> str:
    lo, hi = rate.get("min_hours"), rate.get("max_hours")
    if lo is not None and hi is not None:
        return f"{lo:g}-{hi:g}h"
    if lo is not None:
        return f"{lo:g}h or more"
    if hi is not None:
        return f"under {hi:g}h"
    return "any"


# --- service credits ----------------------------------------------------------------


def assess_service_credit(
    principal: Principal,
    order_id: str,
    fault: str | None = None,
    delay_hours: float | None = None,
) -> Quote:
    """What credit this account is owed for a late pickup.

    `fault` and `delay_hours` may be supplied, but the operational record wins where it
    has a value. The SOP says fault is taken from the record and is not inferred from
    the customer's description - so a caller asserting "this was your fault" cannot
    change the answer.
    """
    order = repo.get_order(principal, order_id)

    window_end = repo.parse_dt(order.get("pickup_window_end"))
    actual = repo.parse_dt(order.get("actual_pickup_at"))

    if delay_hours is None:
        if window_end is None or actual is None:
            raise NotCalculable(
                f"{order_id} has no recorded collection time to measure a delay from",
                escalate_because=(
                    "the operational record does not show when the order was collected"
                ),
            )
        delay_hours = _hours_between(window_end, actual)

    if delay_hours <= 0:
        raise NotCalculable(
            f"{order_id} was collected inside its window",
            escalate_because="the order was not late, so no credit arises",
        )

    # The record is authoritative. A supplied fault is only a fallback.
    recorded_fault = (order.get("fault") or "").strip().lower()
    effective_fault = recorded_fault or (fault or "").strip().lower()
    if not effective_fault:
        raise NotCalculable(
            f"{order_id} has no fault attribution recorded",
            escalate_because=(
                "fault is not recorded on the order, and the SOP forbids inferring it "
                "from the customer's description"
            ),
        )

    value = float(order.get("order_value") or 0.0)
    candidates = repo.policy_rates("service_credit", order["account_id"])

    # A rate with no fault column applies to any fault; a fault-specific one must match.
    applicable = [r for r in candidates if not r.get("fault") or r["fault"] == effective_fault]
    if not applicable:
        raise NotCalculable(
            f"no credit rule covers {effective_fault} fault for {order['account_id']}",
            escalate_because=(
                f"the governing documents are silent on {effective_fault}-fault credits "
                f"for this account, and the request affects money"
            ),
        )

    # If the account has an agreement, and that agreement is silent on this fault while
    # a lower tier would pay out, that silence is a decision for a human. Applying the
    # general SOP would override the agreement in the customer's favour without
    # anyone having agreed to it.
    account = repo.get_account(principal, order["account_id"])
    if account.get("agreement_doc"):
        agreement_rates = [r for r in candidates if r["doc_id"] == account["agreement_doc"]]
        agreement_covers = any(
            not r.get("fault") or r["fault"] == effective_fault for r in agreement_rates
        )
        if agreement_rates and not agreement_covers:
            raise NotCalculable(
                f"{account['agreement_doc']} is silent on {effective_fault} fault",
                escalate_because=(
                    f"the executed agreement covers some fault types but not "
                    f"{effective_fault}, and a silent agreement on a question about "
                    f"money is not something to settle from the general policy"
                ),
            )

    governing, beaten = _resolve(applicable, delay_hours)
    credit = round(value * governing["value"] / 100.0, 2)

    note = _override_note(governing, beaten, delay_hours, "paid")

    return Quote(
        kind="service_credit",
        value=credit,
        unit=order.get("currency") or "USD",
        inputs={
            "order_id": order_id,
            "order_value": value,
            "delay_hours": delay_hours,
            "fault": effective_fault,
            "fault_source": "operational record" if recorded_fault else "supplied",
            "credit_percent": governing["value"],
            "band": _band_label(governing),
            **_counterfactual_inputs(beaten, delay_hours, value),
            "pickup_window_end": order.get("pickup_window_end"),
            "actual_pickup_at": order.get("actual_pickup_at"),
        },
        governing=_citation(governing),
        overridden=[_citation(r) for r in beaten],
        note=note,
    )


# --- SLA ----------------------------------------------------------------------------


def sla_status(principal: Principal, ticket_id: str) -> Quote:
    """Where a ticket stands against its response target, measured at the snapshot."""
    ticket = repo.get_ticket(principal, ticket_id)

    created = repo.parse_dt(ticket.get("created_at"))
    if created is None:
        raise NotCalculable(f"{ticket_id} has no creation time recorded")

    severity = (ticket.get("severity") or "").strip()
    candidates = [
        r
        for r in repo.policy_rates("sla_response", ticket["account_id"])
        if (r.get("severity") or "").lower() == severity.lower()
    ]
    if not candidates:
        raise NotCalculable(
            f"no response target found for {severity}",
            escalate_because=f"the documentation does not specify a target for {severity}",
        )

    governing, beaten = _resolve(candidates)
    target_hours = governing["value"]

    first_response = repo.parse_dt(ticket.get("first_response_at"))
    now = repo.snapshot_at()
    elapsed = _hours_between(created, first_response or now)

    if first_response:
        state = "met" if elapsed <= target_hours else "breached"
    elif elapsed > target_hours:
        state = "breached"
    elif elapsed >= target_hours * 0.8:
        # Inside the last 20% of the window.
        state = "at_risk"
    else:
        state = "on_track"

    note = ""
    other = _counterfactual(beaten, None)
    if other is not None and other["value"] != target_hours:
        note = (
            f"{governing['title']} sets a {target_hours:g}h target, overriding the "
            f"{other['value']:g}h in {other['title']}."
        )

    return Quote(
        kind="sla_response",
        value=round(target_hours - elapsed, 2),
        unit="hours_remaining",
        inputs={
            "ticket_id": ticket_id,
            "severity": severity,
            "target_hours": target_hours,
            "elapsed_hours": elapsed,
            "created_at": ticket.get("created_at"),
            "first_response_at": ticket.get("first_response_at"),
            "responded": bool(first_response),
            "snapshot_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            "state": state,
        },
        governing=_citation(governing),
        overridden=[_citation(r) for r in beaten],
        note=note,
    )

"""The tool catalogue, and the schemas the model actually sees.

Eleven tools in four families, each narrow enough that the choice is obvious. Broad
tools are what make agents wander.

The schemas are built per principal. A customer's `get_account` takes no arguments at
all and their `get_order` has no account_id, so the model cannot express the request
that would leak - not because it has been told not to, but because the function
signature has no place to put it. That is the difference between a preference and a
constraint, and it is the whole point of the exercise.

Every execution passes through the gate and lands in the audit log, allow or deny.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from core import actions, audit, calc, repo, retrieval, signals
from core.auth import Principal


@dataclass
class ToolCall:
    """One hop, as the trace panel renders it."""

    name: str
    args: dict
    ok: bool
    latency_ms: int
    summary: str
    result: Any = None
    error: str = ""
    # Populated when the call produced citable sources or a computed figure.
    citations: list[dict] = field(default_factory=list)
    quote: dict | None = None

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "args": self.args,
            "ok": self.ok,
            "latency_ms": self.latency_ms,
            "summary": self.summary,
            "error": self.error,
            "citations": self.citations,
            "quote": self.quote,
        }


def _text(value: Any) -> str:
    return "" if value is None else str(value)


# --- schema fragments ---------------------------------------------------------------

_ORDER_ID = {"type": "string", "description": "Order identifier, e.g. ORD-1001."}
_TICKET_ID = {"type": "string", "description": "Ticket identifier, e.g. TKT-5001."}


def schemas(principal: Principal) -> list[dict]:
    """Build the tool definitions this principal's model call will receive."""
    staff = principal.is_staff

    tools: list[dict] = [
        {
            "name": "search_docs",
            "description": (
                "Search the policy documents, agreements and procedures. Returns chunks "
                "with their authority tier - tier 1 is an executed customer agreement, "
                "tier 2 the SOP, tier 3 the general Support Policy, tier 4 operational "
                "guidance that is NOT an entitlement source. Lower tier wins when "
                "sources disagree. Deprecated documents are excluded automatically."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "What to look for."},
                    "tiers": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "Optional: restrict to these authority tiers.",
                    },
                },
                "required": ["query"],
            },
        },
        {
            "name": "get_account",
            "description": (
                "Details of the account in scope: name, service level, and whether an "
                "executed agreement is on file."
                + (
                    " Staff may name an account."
                    if staff
                    else " Takes no arguments - the account comes from the session."
                )
            ),
            "input_schema": {
                "type": "object",
                "properties": (
                    {"account_id": {"type": "string", "description": "Account to look up."}}
                    if staff
                    else {}
                ),
                "required": [],
            },
        },
        {
            "name": "get_order",
            "description": "Full record for one order: booking, pickup window, value, fault.",
            "input_schema": {
                "type": "object",
                "properties": {"order_id": _ORDER_ID},
                "required": ["order_id"],
            },
        },
        {
            "name": "list_orders",
            "description": "List orders, most recent first.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "description": "BOOKED, DELIVERED or CANCELLED.",
                    },
                    "lane": {"type": "string", "description": "Lane code, e.g. METRO-EAST."},
                    **(
                        {"account_id": {"type": "string", "description": "Account to filter by."}}
                        if staff
                        else {}
                    ),
                },
                "required": [],
            },
        },
        {
            "name": "search_tickets",
            "description": "Search support tickets."
            + (
                " Includes internal notes."
                if staff
                else " Internal notes are redacted for customer accounts."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "description": "OPEN or RESOLVED."},
                    "severity": {"type": "string", "description": "Sev1 to Sev4."},
                    "category": {
                        "type": "string",
                        "description": "e.g. cancellation, late_pickup, billing.",
                    },
                    "order_id": _ORDER_ID,
                    "since_days": {"type": "integer", "description": "Only the last N days."},
                    **(
                        {"account_id": {"type": "string", "description": "Account to filter by."}}
                        if staff
                        else {}
                    ),
                },
                "required": [],
            },
        },
        {
            "name": "quote_cancellation",
            "description": (
                "Compute the cancellation fee for an order. Returns the amount, every "
                "input that produced it, and the governing clause. ALWAYS use this "
                "rather than calculating a fee yourself."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"order_id": _ORDER_ID},
                "required": ["order_id"],
            },
        },
        {
            "name": "assess_service_credit",
            "description": (
                "Compute the service credit owed for a late pickup. Fault is taken from "
                "the operational record, not from what the customer says. Returns the "
                "amount and the governing clause, or tells you the request must be "
                "escalated because no rule covers it. ALWAYS use this rather than "
                "calculating a credit yourself."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"order_id": _ORDER_ID},
                "required": ["order_id"],
            },
        },
        {
            "name": "sla_status",
            "description": (
                "Where a ticket stands against its response target, measured against the "
                "operational snapshot time."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"ticket_id": _TICKET_ID},
                "required": ["ticket_id"],
            },
        },
        {
            "name": "find_precedent",
            "description": (
                "Past resolutions for similar tickets. ADVISORY ONLY. Some historical "
                "resolutions are wrong. Never cite one as the basis for an entitlement - "
                "use the policy documents for that."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "ticket_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["ticket_ids"],
            },
        },
        {
            "name": "propose_action",
            "description": (
                "Draft an action for the user to confirm. Writes nothing. Returns a "
                "token that only the confirm button can redeem. Use this to escalate "
                "when you cannot answer from a binding source."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": (
                            ["escalate", "update_ticket", "create_task"] if staff else ["escalate"]
                        ),
                    },
                    "summary": {"type": "string", "description": "One line of what is needed."},
                    "question": {
                        "type": "string",
                        "description": "The specific question you could not resolve.",
                    },
                    "order_id": _ORDER_ID,
                    **(
                        {
                            "ticket_id": _TICKET_ID,
                            "field": {"type": "string", "enum": ["status", "severity", "category"]},
                            "value": {"type": "string"},
                            "title": {"type": "string"},
                        }
                        if staff
                        else {}
                    ),
                },
                "required": ["kind"],
            },
        },
    ]

    if principal.role == "ops_admin":
        tools.append(
            {
                "name": "scan_signals",
                "description": (
                    "Run the operational detectors and return ranked signals. Detection "
                    "is deterministic - do not add findings of your own, only explain "
                    "the ones returned."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "only": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": [],
                },
            }
        )

    return tools


# --- execution ----------------------------------------------------------------------


def _run_search_docs(principal: Principal, args: dict) -> ToolCall:
    result = retrieval.search(
        principal,
        query=_text(args.get("query")),
        tiers=args.get("tiers") or None,
    )
    citations = [hit.as_dict() for hit in result.hits]
    parts = [f"{len(result.hits)} chunks"]
    if result.conflicts:
        parts.append(f"{len(result.conflicts)} conflict(s)")
    if result.excluded:
        parts.append(f"{len(result.excluded)} deprecated excluded")

    payload = result.as_dict()
    payload["freshness_warnings"] = retrieval.freshness_warnings(result.hits)
    return ToolCall(
        name="search_docs",
        args=args,
        ok=True,
        latency_ms=0,
        summary=", ".join(parts),
        result=payload,
        citations=citations,
    )


def _run_quote(principal: Principal, args: dict, fn, kind: str) -> ToolCall:
    try:
        quote = fn(principal, _text(args.get("order_id") or args.get("ticket_id")))
    except calc.NotCalculable as exc:
        # Not an error. This is the signal that routes the request to a human.
        return ToolCall(
            name=kind,
            args=args,
            ok=True,
            latency_ms=0,
            summary="no rule covers this - escalate",
            result={
                "calculable": False,
                "reason": str(exc),
                "escalate_because": exc.escalate_because,
            },
        )

    data = quote.as_dict()
    data["calculable"] = True
    return ToolCall(
        name=kind,
        args=args,
        ok=True,
        latency_ms=0,
        summary=f"{quote.value} {quote.unit} via {quote.governing.doc_id} "
        f"{quote.governing.clause_id}",
        result=data,
        citations=[quote.governing.as_dict()],
        quote=data,
    )


HANDLERS: dict[str, Callable[[Principal, dict], ToolCall]] = {}


def _simple(name: str, fn, summarise) -> Callable[[Principal, dict], ToolCall]:
    def handler(principal: Principal, args: dict) -> ToolCall:
        result = fn(principal, args)
        return ToolCall(
            name=name,
            args=args,
            ok=True,
            latency_ms=0,
            summary=summarise(result),
            result=result,
        )

    return handler


def execute(principal: Principal, name: str, args: dict) -> ToolCall:
    """Run one tool. Every path through here is gated and audited."""
    started = time.perf_counter()
    args = dict(args or {})

    try:
        call = _dispatch(principal, name, args)
        audit.record(principal, name, "allow", call.summary, args)
    except repo.NotFound as exc:
        # Indistinguishable from a record that never existed, on purpose.
        audit.record(principal, name, "not_found", str(exc), args)
        call = ToolCall(name, args, False, 0, "not found", error=str(exc))
    except PermissionError as exc:
        audit.record(principal, name, "deny", str(exc), args)
        call = ToolCall(name, args, False, 0, "not permitted", error=str(exc))
    except actions.ActionError as exc:
        audit.record(principal, name, "deny", str(exc), args)
        call = ToolCall(name, args, False, 0, "rejected", error=str(exc))
    except Exception as exc:  # noqa: BLE001 - surfaced to the trace, not swallowed
        audit.record(principal, name, "error", str(exc), args)
        call = ToolCall(name, args, False, 0, "failed", error=f"{type(exc).__name__}: {exc}")

    call.latency_ms = int((time.perf_counter() - started) * 1000)
    return call


def _dispatch(principal: Principal, name: str, args: dict) -> ToolCall:
    if name == "search_docs":
        return _run_search_docs(principal, args)

    if name == "get_account":
        # A customer-supplied account_id is dropped, not honoured.
        wanted = args.get("account_id") if principal.is_staff else None
        account = repo.get_account(principal, wanted)
        return ToolCall(
            name,
            args,
            True,
            0,
            f"{account['name']} ({account.get('service_level') or 'standard'})"
            + (", agreement on file" if account.get("agreement_doc") else ", no agreement"),
            result=account,
        )

    if name == "get_order":
        order = repo.get_order(principal, _text(args.get("order_id")))
        return ToolCall(
            name,
            args,
            True,
            0,
            f"{order['order_id']} {order.get('status')} {order.get('order_value')} "
            f"{order.get('currency')}",
            result=order,
        )

    if name == "list_orders":
        orders = repo.list_orders(
            principal,
            status=args.get("status"),
            lane=args.get("lane"),
            account_id=args.get("account_id"),
        )
        return ToolCall(name, args, True, 0, f"{len(orders)} orders", result=orders)

    if name == "search_tickets":
        tickets = repo.search_tickets(
            principal,
            status=args.get("status"),
            severity=args.get("severity"),
            category=args.get("category"),
            order_id=args.get("order_id"),
            account_id=args.get("account_id"),
            since_days=args.get("since_days"),
        )
        return ToolCall(name, args, True, 0, f"{len(tickets)} tickets", result=tickets)

    if name == "quote_cancellation":
        return _run_quote(principal, args, calc.quote_cancellation, name)

    if name == "assess_service_credit":
        return _run_quote(principal, args, calc.assess_service_credit, name)

    if name == "sla_status":
        return _run_quote(principal, args, calc.sla_status, name)

    if name == "find_precedent":
        rows = repo.find_precedent(principal, list(args.get("ticket_ids") or []))
        return ToolCall(
            name,
            args,
            True,
            0,
            f"{len(rows)} past resolutions (advisory only)",
            result={"advisory_only": True, "resolutions": rows},
        )

    if name == "propose_action":
        kind = _text(args.get("kind") or "escalate")
        payload = {k: v for k, v in args.items() if k != "kind" and v not in (None, "")}
        proposal = actions.propose(principal, kind, payload)
        return ToolCall(
            name,
            args,
            True,
            0,
            f"drafted {kind}, awaiting confirmation",
            result=proposal.as_dict(),
        )

    if name == "scan_signals":
        found = signals.scan(principal, only=args.get("only") or None)
        return ToolCall(
            name,
            args,
            True,
            0,
            f"{len(found)} signals",
            result=[signal.as_dict() for signal in found],
        )

    raise ValueError(f"unknown tool {name!r}")

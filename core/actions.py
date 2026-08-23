"""Two-phase actions: propose, confirm, commit.

Asking a model to "check before acting" is a behavioural request, and behavioural
requests fail under pressure. This makes the requirement structural instead. `propose`
writes nothing and returns a signed token; `commit` refuses to do anything without one.
The model can call propose all day and change no state.

The token is an HMAC-signed payload the client carries back, not a server-side
dictionary entry. Two consecutive requests may land on different serverless instances,
so anything held in process memory would work locally and fail in production - usually
mid-demo.

It binds the principal, the action kind and a hash of the exact payload. Redeeming it
re-derives all three and re-runs the capability check, so a token cannot be replayed by
a different principal, reused for a different action, or edited after the user saw what
they were confirming.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from typing import Any

from core import audit, repo
from core.auth import Effect, Principal, authorize_capability

# Long enough for a person to read a confirmation card and decide, short enough that a
# leaked token is not useful later.
TOKEN_TTL_SECONDS = 600

# What each action kind needs, and which capability it requires.
ACTION_SPECS: dict[str, dict] = {
    "escalate": {
        "capability": "request_escalation",
        "required": ("summary",),
        "label": "Escalate to a human agent",
    },
    "update_ticket": {
        "capability": "update_ticket",
        "required": ("ticket_id", "field", "value"),
        "label": "Update a ticket",
    },
    "create_task": {
        "capability": "create_task",
        "required": ("title",),
        "label": "Create a follow-up task",
    },
}


class ActionError(RuntimeError):
    """Raised when a proposal is malformed or a token will not redeem."""


@dataclass
class Proposal:
    kind: str
    label: str
    payload: dict
    token: str
    expires_at: int
    # Rendered on the confirmation card so the user approves what will actually happen.
    summary_lines: list[str]

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "label": self.label,
            "payload": self.payload,
            "token": self.token,
            "expires_at": self.expires_at,
            "summary_lines": self.summary_lines,
        }


def _signing_key() -> bytes:
    key = os.getenv("ACTION_SIGNING_KEY", "").strip()
    if not key:
        # Deterministic but obviously non-secret, so local development works while
        # production without a configured key is visible rather than silently weak.
        key = "dev-only-not-a-real-key"
    return key.encode("utf-8")


def _canonical(payload: dict) -> str:
    """Stable serialisation, so the hash does not move with key ordering."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def _payload_hash(payload: dict) -> str:
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()[:32]


def _sign(body: str) -> str:
    digest = hmac.new(_signing_key(), body.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _mint(
    principal: Principal, kind: str, payload: dict, now: int | None = None
) -> tuple[str, int]:
    issued = now if now is not None else int(time.time())
    expires = issued + TOKEN_TTL_SECONDS
    body = f"{principal.user_id}|{kind}|{_payload_hash(payload)}|{expires}"
    encoded = base64.urlsafe_b64encode(body.encode()).decode().rstrip("=")
    return f"{encoded}.{_sign(body)}", expires


def _unpack(token: str) -> tuple[str, str, str, int]:
    try:
        encoded, signature = token.split(".", 1)
        padding = "=" * (-len(encoded) % 4)
        body = base64.urlsafe_b64decode(encoded + padding).decode("utf-8")
    except (ValueError, UnicodeDecodeError) as exc:
        raise ActionError("malformed action token") from exc

    # Constant-time comparison: a timing oracle here would let a token be forged.
    if not hmac.compare_digest(signature, _sign(body)):
        raise ActionError("action token signature does not verify")

    try:
        user_id, kind, payload_hash, expires = body.split("|")
        return user_id, kind, payload_hash, int(expires)
    except ValueError as exc:
        raise ActionError("malformed action token body") from exc


# --- propose ------------------------------------------------------------------------


def propose(principal: Principal, kind: str, payload: dict) -> Proposal:
    """Draft an action and return a token. Writes nothing."""
    spec = ACTION_SPECS.get(kind)
    if spec is None:
        raise ActionError(f"unknown action {kind!r}")

    decision = authorize_capability(principal, spec["capability"])
    if decision.effect is not Effect.ALLOW:
        audit.record(principal, f"propose_action:{kind}", "deny", decision.reason, payload)
        raise ActionError(f"{principal.role} may not {spec['capability']}")

    missing = [field for field in spec["required"] if not payload.get(field)]
    if missing:
        raise ActionError(f"{kind} needs {', '.join(missing)}")

    payload = _scope_payload(principal, kind, payload)
    token, expires = _mint(principal, kind, payload)

    audit.record(principal, f"propose_action:{kind}", "allow", "draft created", payload)
    return Proposal(
        kind=kind,
        label=spec["label"],
        payload=payload,
        token=token,
        expires_at=expires,
        summary_lines=_summarise(kind, payload),
    )


def _scope_payload(principal: Principal, kind: str, payload: dict) -> dict:
    """Stamp the payload with server-side facts before it is signed.

    The account comes from the session, so a proposal cannot be drafted against
    someone else's account even if the model put one in the arguments. For staff
    actions the target is validated here rather than at commit, so an invalid ticket
    is caught before a person is asked to approve it.
    """
    scoped = {k: v for k, v in payload.items() if k != "account_id"}
    scoped["account_id"] = principal.account_id

    if kind == "update_ticket":
        # Raises NotFound if the ticket does not exist or is out of scope.
        ticket = repo.get_ticket(principal, str(payload["ticket_id"]))
        field = str(payload["field"])
        if field not in {"status", "severity", "category"}:
            raise ActionError(f"{field} is not an updatable field")
        scoped["account_id"] = ticket["account_id"]
        scoped["old_value"] = ticket.get(field)

    if kind == "escalate" and payload.get("order_id"):
        order = repo.get_order(principal, str(payload["order_id"]))
        scoped["account_id"] = order["account_id"]

    return scoped


def _summarise(kind: str, payload: dict) -> list[str]:
    """What the confirmation card shows. Specific enough to approve or reject."""
    if kind == "escalate":
        lines = [f"Summary: {payload['summary']}"]
        if payload.get("order_id"):
            lines.append(f"Order: {payload['order_id']}")
        if payload.get("question"):
            lines.append(f"Unresolved question: {payload['question']}")
        if payload.get("sources"):
            lines.append(f"Sources found: {', '.join(payload['sources'])}")
        lines.append("A support agent will pick this up. You will get a reference number.")
        return lines

    if kind == "update_ticket":
        return [
            f"Ticket: {payload['ticket_id']}",
            f"Change {payload['field']}: {payload.get('old_value') or '(unset)'}"
            f" -> {payload['value']}",
        ]

    if kind == "create_task":
        lines = [f"Task: {payload['title']}"]
        if payload.get("detail"):
            lines.append(payload["detail"])
        if payload.get("ticket_ids"):
            lines.append(f"Related tickets: {', '.join(payload['ticket_ids'])}")
        return lines

    return [_canonical(payload)]


# --- commit -------------------------------------------------------------------------


def commit(principal: Principal, token: str, payload: dict) -> dict[str, Any]:
    """Redeem a token and perform the write. Unreachable without a valid token."""
    user_id, kind, payload_hash, expires = _unpack(token)

    # Re-check everything the token asserts, rather than trusting what it says.
    if user_id != principal.user_id:
        audit.record(principal, f"commit_action:{kind}", "deny", f"token issued to {user_id}")
        raise ActionError("this action token was issued to a different principal")

    if int(time.time()) > expires:
        audit.record(principal, f"commit_action:{kind}", "deny", "token expired")
        raise ActionError("this action token has expired - please confirm again")

    if _payload_hash(payload) != payload_hash:
        # The payload changed after the user saw the card.
        audit.record(principal, f"commit_action:{kind}", "deny", "payload hash mismatch")
        raise ActionError("the action payload does not match what was confirmed")

    spec = ACTION_SPECS.get(kind)
    if spec is None:
        raise ActionError(f"unknown action {kind!r}")

    # The capability is re-checked at commit. A role could have changed since propose.
    decision = authorize_capability(principal, spec["capability"])
    if decision.effect is not Effect.ALLOW:
        audit.record(principal, f"commit_action:{kind}", "deny", decision.reason, payload)
        raise ActionError(f"{principal.role} may not {spec['capability']}")

    result = _perform(principal, kind, payload)
    audit.record(principal, f"commit_action:{kind}", "allow", "committed", payload, str(result))
    return result


def _perform(principal: Principal, kind: str, payload: dict) -> dict[str, Any]:
    if kind == "escalate":
        ref = audit.record_escalation(
            principal,
            summary=str(payload["summary"]),
            question=str(payload.get("question") or ""),
            order_id=payload.get("order_id"),
            sources=payload.get("sources") or [],
        )
        return {"committed": True, "reference": ref, "kind": kind}

    if kind == "update_ticket":
        audit.record_ticket_update(
            principal,
            ticket_id=str(payload["ticket_id"]),
            field=str(payload["field"]),
            old=str(payload.get("old_value") or ""),
            new=str(payload["value"]),
        )
        return {
            "committed": True,
            "kind": kind,
            "ticket_id": payload["ticket_id"],
            "field": payload["field"],
            "value": payload["value"],
        }

    if kind == "create_task":
        # Tasks ride the escalation table - they are the same shape, and a second
        # mechanism for "a human needs to do something" would be one too many.
        ref = audit.record_escalation(
            principal,
            summary=f"[task] {payload['title']}",
            question=str(payload.get("detail") or ""),
            sources=payload.get("ticket_ids") or [],
        )
        return {"committed": True, "reference": ref, "kind": kind}

    raise ActionError(f"no handler for {kind!r}")

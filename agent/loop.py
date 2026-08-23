"""The tool-calling loop.

Written directly against the Messages API rather than through an agent framework. The
loop is about forty lines, and the trace panel needs raw tool-call events anyway - a
framework would abstract away exactly the thing the interface is meant to show.

Bounded at six hops. A serverless function has a hard wall-clock ceiling, and an agent
that has not converged in six tool calls is not about to.

The loop yields events as they happen so the interface can stream: each tool call
appears in the trace the moment it runs, rather than after the whole turn completes.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from agent import grounding, tools
from core import repo
from core.auth import Principal

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "system.md"
MAX_HOPS = 6
DEFAULT_MODEL = "claude-sonnet-5"


class ModelUnavailable(RuntimeError):
    """Raised when no API key is configured.

    Surfaced to the interface as a clear message rather than a stack trace. Everything
    deterministic - the gate, the calculators, retrieval, the radar - works without a
    key, so the rest of the system stays demonstrable.
    """


def system_prompt(principal: Principal) -> str:
    """The shared prompt plus who is asking.

    The principal appears here as context so the model can address the user properly.
    It is NOT the access-control mechanism - that lives in the tool schemas and the
    repository, and holds whether or not the model reads this.
    """
    base = PROMPT_PATH.read_text(encoding="utf-8")
    snapshot = repo.snapshot_at().strftime("%Y-%m-%d %H:%M")

    if principal.is_staff:
        who = (
            f"You are speaking with {principal.display_name}, a ParcelPilot "
            f"{principal.role.replace('_', ' ')} agent. They can see every account and "
            f"internal notes."
        )
    else:
        account = repo.get_account(principal)
        agreement = (
            "They have an executed agreement on file, which overrides general policy "
            "where it speaks."
            if account.get("agreement_doc")
            else "They have no executed agreement, so general policy applies throughout."
        )
        who = (
            f"You are speaking with {principal.display_name} of {account['name']} "
            f"({account.get('service_level') or 'standard'} service). {agreement}"
        )

    return (
        f"{base}\n\n## This conversation\n\n{who}\n\n"
        f"The operational snapshot time is {snapshot}. Treat that as the current time; "
        f"the tools already measure every clock against it."
    )


def _client():
    key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise ModelUnavailable(
            "ANTHROPIC_API_KEY is not set, so the chat agent cannot run. Copy "
            ".env.example to .env and add a key. The tool layer, calculators, "
            "retrieval and the ops radar all work without one."
        )
    from anthropic import Anthropic

    return Anthropic(api_key=key)


def run(
    principal: Principal,
    message: str,
    history: list[dict] | None = None,
) -> Iterator[dict]:
    """Run one turn, yielding events as they happen.

    Event kinds: `text` (a fragment of the answer), `tool_call` (a completed hop),
    `assessment` (the grounding verdict), `proposal` (an action awaiting confirmation),
    `done`, `error`.
    """
    client = _client()
    model = os.getenv("ANTHROPIC_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL

    schema = tools.schemas(principal)
    # History is client-held. Two consecutive requests may land on different serverless
    # instances, so nothing about a conversation lives in process memory.
    messages: list[dict[str, Any]] = list(history or [])
    messages.append({"role": "user", "content": message})

    calls: list[tools.ToolCall] = []
    proposal: dict | None = None
    draft = ""

    for _hop in range(MAX_HOPS):
        response = client.messages.create(
            model=model,
            max_tokens=2048,
            system=system_prompt(principal),
            tools=schema,
            messages=messages,
        )

        text_parts = [block.text for block in response.content if block.type == "text"]
        if text_parts:
            draft = "\n".join(text_parts)
            yield {"type": "text", "text": draft}

        tool_uses = [block for block in response.content if block.type == "tool_use"]
        if not tool_uses:
            break

        messages.append({"role": "assistant", "content": response.content})

        results = []
        for block in tool_uses:
            call = tools.execute(principal, block.name, dict(block.input or {}))
            calls.append(call)
            yield {"type": "tool_call", "call": call.as_dict()}

            if call.name == "propose_action" and call.ok:
                proposal = call.result

            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": _serialise(call),
                    "is_error": not call.ok,
                }
            )

        messages.append({"role": "user", "content": results})
    else:
        # Loop exhausted without the model settling. Say so rather than presenting the
        # last partial draft as an answer.
        yield {
            "type": "error",
            "error": f"Could not resolve this within {MAX_HOPS} tool calls. Escalating.",
        }

    assessment = grounding.check(draft, calls)
    yield {"type": "assessment", "assessment": assessment.as_dict()}

    if proposal:
        yield {"type": "proposal", "proposal": proposal}

    yield {
        "type": "done",
        "answer": draft,
        "trace": [call.as_dict() for call in calls],
        "assessment": assessment.as_dict(),
        "proposal": proposal,
        # Returned so the client can carry it into the next turn.
        "history": _compact(messages),
    }


def _serialise(call: tools.ToolCall) -> str:
    """What the model sees back from a tool.

    Errors say only what happened, never why in terms of another account - the model
    should not learn from an error message that a record it may not see exists.
    """
    import json

    if not call.ok:
        return call.error or "not found"
    return json.dumps(call.result, default=str)[:12000]


def _compact(messages: list[dict]) -> list[dict]:
    """Strip the conversation down to what the next turn needs.

    Tool results are dropped: they are large, they are already reflected in the
    assistant's text, and re-sending them costs tokens on every subsequent turn.
    """
    out = []
    for message in messages:
        content = message.get("content")
        if isinstance(content, str):
            out.append({"role": message["role"], "content": content})
        elif isinstance(content, list):
            text = " ".join(
                block.text for block in content if getattr(block, "type", None) == "text"
            )
            if text:
                out.append({"role": message["role"], "content": text})
    return out[-12:]

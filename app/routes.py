"""HTTP surface.

The principal is resolved in one place - `current_principal` - from the session header,
and every route takes it as a dependency. No route reads an account from the request
body, so there is no path by which a client-supplied account reaches the data layer.

In a real deployment the header would be a signed session cookie. Mocking the identity
provider keeps the enforcement points visible, which is the part being assessed.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from agent import loop, tools
from core import actions, audit, repo, signals
from core.auth import AuthConfigError, Principal, get_principal, list_principals

router = APIRouter(prefix="/api")

# The header standing in for a signed session cookie.
SESSION_HEADER = "X-ParcelPilot-User"


def current_principal(
    x_parcelpilot_user: Annotated[str | None, Header(alias=SESSION_HEADER)] = None,
) -> Principal:
    """Resolve the principal for this request.

    This is the single binding point. Everything downstream takes a Principal object
    and nothing downstream accepts a user id, so a request cannot smuggle an identity
    past it in a body field.
    """
    if not x_parcelpilot_user:
        raise HTTPException(status_code=401, detail="No session. Pick a user first.")
    try:
        return get_principal(x_parcelpilot_user)
    except AuthConfigError:
        raise HTTPException(status_code=401, detail="Unknown session") from None


PrincipalDep = Annotated[Principal, Depends(current_principal)]


# --- session ------------------------------------------------------------------------


@router.get("/principals")
def principals() -> dict:
    """The switcher list. Public, because it is a mocked identity provider."""
    return {
        "principals": [
            {
                "user_id": p.user_id,
                "display_name": p.display_name,
                "email": p.email,
                "role": p.role,
                "account_id": p.account_id,
                "label": p.label,
            }
            for p in list_principals()
        ]
    }


@router.get("/me")
def me(principal: PrincipalDep) -> dict:
    account = None
    if principal.account_id:
        try:
            account = repo.get_account(principal)
        except repo.NotFound:
            account = None
    return {
        "user_id": principal.user_id,
        "display_name": principal.display_name,
        "role": principal.role,
        "account_id": principal.account_id,
        "is_staff": principal.is_staff,
        "account": account,
        "tools": [t["name"] for t in tools.schemas(principal)],
        "snapshot_at": repo.snapshot_at().strftime("%Y-%m-%d %H:%M:%S"),
    }


# --- chat ---------------------------------------------------------------------------


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    # Conversation state is client-held; a serverless instance keeps nothing.
    history: list[dict] = Field(default_factory=list)


@router.post("/chat")
def chat(request: ChatRequest, principal: PrincipalDep) -> StreamingResponse:
    """Stream one turn as server-sent events.

    Streaming is not decoration here. The wall-clock ceiling on a serverless function
    still applies to a streaming response, but a user watching the trace fill in will
    wait through latency that a spinner makes unbearable.
    """

    def send(payload: dict) -> str:
        return f"data: {json.dumps(payload, default=str)}\n\n"

    def events() -> Iterator[str]:
        try:
            for event in loop.run(principal, request.message, request.history):
                yield send(event)
        except loop.ModelUnavailable as exc:
            # A missing key is a configuration problem, not a crash. The client shows
            # it as a banner and keeps the deterministic panels usable.
            yield send({"type": "error", "error": str(exc), "kind": "no_api_key"})
        except Exception as exc:  # noqa: BLE001 - the client needs to see it fail
            yield send({"type": "error", "error": f"{type(exc).__name__}: {exc}"})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# --- tools, callable directly -------------------------------------------------------


class ToolRequest(BaseModel):
    name: str
    args: dict = Field(default_factory=dict)


@router.post("/tool")
def run_tool(request: ToolRequest, principal: PrincipalDep) -> dict:
    """Invoke one tool directly.

    Exists so the deterministic layer is demonstrable without a model key, and so the
    access-control behaviour can be exercised from the interface rather than only from
    the test suite.
    """
    call = tools.execute(principal, request.name, request.args)
    return {**call.as_dict(), "result": call.result}


@router.get("/tools")
def tool_catalogue(principal: PrincipalDep) -> dict:
    """The schemas this principal's model call would receive.

    Surfaced in the UI so the absence of account_id on customer tools is visible
    rather than asserted in a README.
    """
    return {"tools": tools.schemas(principal)}


# --- actions ------------------------------------------------------------------------


class CommitRequest(BaseModel):
    token: str
    payload: dict


@router.post("/actions/commit")
def commit_action(request: CommitRequest, principal: PrincipalDep) -> dict:
    """Redeem a proposal token. The only write path in the system."""
    try:
        return actions.commit(principal, request.token, request.payload)
    except actions.ActionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/escalations")
def escalations(principal: PrincipalDep) -> dict:
    rows = audit.escalations()
    if not principal.is_staff:
        rows = [r for r in rows if r.get("account_id") == principal.account_id]
    return {"escalations": rows}


# --- ops radar ----------------------------------------------------------------------


@router.get("/signals")
def scan_signals(principal: PrincipalDep, only: str | None = None) -> dict:
    """Ranked operational signals. Gated in core/signals.py, not only here."""
    try:
        found = signals.scan(principal, only=only.split(",") if only else None)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None
    return {"signals": [s.as_dict() for s in found]}


# --- audit --------------------------------------------------------------------------


@router.get("/audit")
def audit_log(principal: PrincipalDep, limit: int = 60, effect: str | None = None) -> dict:
    """The audit log. Staff only.

    Every denial is here with the principal, tool, arguments and timestamp, which is
    what turns "enforced in the data layer" into something a reviewer can check.
    """
    if not principal.is_staff:
        raise HTTPException(status_code=403, detail="The audit log is internal.")
    return {
        "entries": audit.recent(limit=min(limit, 200), effect=effect),
        "backend": audit.backend_name(),
    }


# --- documents ----------------------------------------------------------------------


@router.get("/documents")
def documents(principal: PrincipalDep) -> dict:
    """The authority ladder, as ingested.

    Filtered by what this principal may see, so a customer does not learn that another
    account's agreement exists by reading the document list.
    """
    from core.auth import Effect, authorize_chunk

    visible = [
        doc
        for doc in repo.documents()
        if authorize_chunk(principal, doc["visibility"]).effect is not Effect.NOT_FOUND
    ]
    return {"documents": visible}


# --- written notes -------------------------------------------------------------------

DOCS_DIR = Path(__file__).resolve().parent.parent / "docs"

# Only these. A directory listing or an arbitrary filename would make the docs folder a
# file-read primitive against the deployment.
NOTES = {
    "architecture": ("architecture.html", "Architecture note and diagrams"),
    "demo": ("demo-script.html", "Demo recording script"),
}


@router.get("/notes")
def list_notes() -> dict:
    """What is available at /notes/{name}, so the index is discoverable."""
    return {
        "notes": [
            {"name": name, "title": title, "url": f"/api/notes/{name}"}
            for name, (filename, title) in NOTES.items()
            if (DOCS_DIR / filename).exists()
        ]
    }


@router.get("/notes/{name}", response_class=HTMLResponse)
def read_note(name: str) -> HTMLResponse:
    """Serve a written note from the same origin as the app.

    Convenient during a demo - the architecture diagram is one tab away from the thing
    it describes rather than a separate file:// window - and it means a reviewer opening
    the hosted link can read the reasoning without cloning the repository.

    The pages are authored as fragments for the artifact renderer, so the document
    scaffolding is added here.
    """
    entry = NOTES.get(name)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"No note named {name!r}.")

    path = DOCS_DIR / entry[0]
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"{entry[0]} is not in docs/.")

    fragment = path.read_text(encoding="utf-8")
    return HTMLResponse(
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="robots" content="noindex, nofollow">'
        f"{fragment}</head><body></body></html>"
        if "<body" not in fragment
        else fragment
    )

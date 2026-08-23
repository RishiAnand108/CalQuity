"""FastAPI entrypoint.

One process serves both the API and the built front end, so the whole system is a
single deployable with one URL, no CORS and one set of environment variables.
Vercel's Python runtime looks for an instance named `app` at this path.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

# Starlette's, not FastAPI's. StaticFiles raises the base class, and FastAPI's
# subclass would not catch it.
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.routes import router

load_dotenv()

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIST = REPO_ROOT / "web" / "dist"

app = FastAPI(
    title="ParcelPilot Support Agent",
    version="0.1.0",
    description=(
        "Support agent over an authority-ranked document corpus. Access control is "
        "enforced in the tool and data layer, not in the prompt."
    ),
)


app.include_router(router)


def _module_present(name: str) -> bool:
    return (REPO_ROOT / Path(name)).exists()


def _pack_summary() -> dict[str, object]:
    """Report what actually got ingested, rather than a hand-maintained flag.

    A boolean someone remembers to flip is a boolean that eventually lies. Reading
    the databases costs a millisecond and cannot drift from the truth.
    """
    docs_db = REPO_ROOT / os.getenv("DOCS_DB_PATH", "data/docs.sqlite")
    ops_db = REPO_ROOT / os.getenv("OPS_DB_PATH", "data/ops.sqlite")
    summary: dict[str, object] = {"ingested": False}

    if not docs_db.exists() or not ops_db.exists():
        return summary

    try:
        with sqlite3.connect(f"file:{docs_db}?mode=ro", uri=True) as docs:
            summary["documents"] = docs.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            summary["chunks"] = docs.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
            summary["policy_rates"] = docs.execute("SELECT COUNT(*) FROM policy_rates").fetchone()[
                0
            ]
        with sqlite3.connect(f"file:{ops_db}?mode=ro", uri=True) as ops:
            summary["orders"] = ops.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
            summary["tickets"] = ops.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
            # The system's "now". Nothing in business logic calls datetime.now().
            summary["snapshot_at"] = ops.execute(
                "SELECT value FROM meta WHERE key = 'snapshot_at'"
            ).fetchone()[0]
        summary["ingested"] = True
    except sqlite3.Error as exc:  # a half-built database is worth surfacing, not hiding
        summary["error"] = str(exc)

    return summary


@app.get("/api/health")
def health() -> dict[str, object]:
    """Liveness probe, and an honest report of how much of the system exists.

    Deployed early, so this is the endpoint that proves the hosted link works before
    there is anything interesting behind it.
    """
    return {
        "status": "ok",
        "version": app.version,
        "frontend_built": WEB_DIST.is_dir(),
        "pack": _pack_summary(),
        # Presence of the module, not a flag to remember. See the checkpoint table
        # in the build plan section 17.
        "wired": {
            "ingest": _module_present("ingest/pdf_chunker.py"),
            "authorization_gate": _module_present("core/auth.py"),
            "repository": _module_present("core/repo.py"),
            "calculators": _module_present("core/calc.py"),
            "retrieval": _module_present("core/retrieval.py"),
            "actions": _module_present("core/actions.py"),
            "agent_loop": _module_present("agent/loop.py"),
            "ops_radar": _module_present("core/signals.py"),
        },
        "database_url_configured": bool(os.getenv("DATABASE_URL")),
    }


class _SpaFiles(StaticFiles):
    """StaticFiles that hands unknown paths back to the app, with a 404 status.

    A single-page app needs the shell returned for paths the server does not know
    about, or the client-side router never gets a chance to render. But returning it
    with a 200 would tell crawlers and link checkers that every typo is a real page,
    so the status stays 404 while the body is the app - which then renders its own
    404 screen rather than silently showing the home view.
    """

    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            # StaticFiles raises rather than returns on a miss, so the fallback has to
            # be caught rather than checked for on the response.
            if exc.status_code != 404 or path.startswith("api"):
                raise

        shell = await super().get_response("index.html", scope)
        shell.status_code = 404
        return shell


def _mount_frontend() -> None:
    """Serve the built front end from this same process.

    On Vercel, `app.frontend()` promotes the build output to the CDN rather than
    serving it through the function. Locally that method does not exist, so fall
    back to StaticFiles when a build is present.
    """
    promote = getattr(app, "frontend", None)
    if callable(promote):
        promote("/", directory=str(WEB_DIST))
        return

    if WEB_DIST.is_dir():
        app.mount("/", _SpaFiles(directory=str(WEB_DIST), html=True), name="web")


_mount_frontend()

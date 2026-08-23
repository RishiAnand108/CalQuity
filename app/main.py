"""FastAPI entrypoint.

One process serves both the API and the built front end, so the whole system is a
single deployable with one URL, no CORS and one set of environment variables.
Vercel's Python runtime looks for an instance named `app` at this path.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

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


@app.get("/api/health")
def health() -> dict[str, object]:
    """Liveness probe. Also reports which parts of the system are wired up yet.

    Deployed from day three onward, so this is the endpoint that proves the hosted
    link works before there is anything interesting behind it.
    """
    return {
        "status": "ok",
        "version": app.version,
        "frontend_built": WEB_DIST.is_dir(),
        "wired": {
            # Flipped on as each feature branch merges. See the checkpoint table in
            # the build plan §17.
            "ingest": False,
            "authorization_gate": False,
            "calculators": False,
            "retrieval": False,
            "agent_loop": False,
            "ops_radar": False,
        },
        "database_url_configured": bool(os.getenv("DATABASE_URL")),
    }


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
        app.mount("/", StaticFiles(directory=str(WEB_DIST), html=True), name="web")


_mount_frontend()

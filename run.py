"""One command to get the whole system running.

`make` is not on a default Windows install, so the Makefile targets are unavailable to
a good share of the people who will clone this. This does the same work in plain Python:
checks the prerequisites, builds whatever is missing, and serves the app.

    python run.py            # build anything missing, then serve on :8000
    python run.py --port 9000
    python run.py --skip-web # back end only, when the front end is already built
    python run.py --rebuild  # force the data and web build even if they look current
    python run.py --check    # report readiness and exit, changing nothing
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_PY = ROOT / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")

DOCS_DB = ROOT / "data" / "docs.sqlite"
OPS_DB = ROOT / "data" / "ops.sqlite"
WEB_DIST = ROOT / "web" / "dist"
NODE_MODULES = ROOT / "web" / "node_modules"
ENV_FILE = ROOT / ".env"


def python_bin() -> str:
    """Prefer the project venv, so this works whether or not it has been activated."""
    return str(VENV_PY) if VENV_PY.exists() else sys.executable


def run(cmd: list[str], label: str, cwd: Path = ROOT) -> None:
    print(f"\n> {label}")
    result = subprocess.run(cmd, cwd=cwd)
    if result.returncode != 0:
        sys.exit(f"\n{label} failed (exit {result.returncode}). Fix that before continuing.")


def have_npm() -> bool:
    return shutil.which("npm") is not None


def report() -> dict[str, bool]:
    state = {
        "venv": VENV_PY.exists(),
        "env_file": ENV_FILE.exists(),
        "databases": DOCS_DB.exists() and OPS_DB.exists(),
        "node_modules": NODE_MODULES.exists(),
        "web_dist": WEB_DIST.exists(),
    }
    print("Readiness")
    for name, ok in state.items():
        print(f"  {'ok  ' if ok else 'MISS'}  {name}")

    if not state["env_file"]:
        print(
            "\n  .env is absent. Copy .env.example to .env and add ANTHROPIC_API_KEY.\n"
            "  Without it the chat agent cannot run - everything else (the gate, the\n"
            "  calculators, retrieval, the ops radar) works regardless."
        )
    return state


def ensure_dependencies(state: dict[str, bool]) -> None:
    if not state["venv"]:
        print("\nNo .venv found. Creating one and installing dependencies.")
        run([sys.executable, "-m", "venv", str(ROOT / ".venv")], "create virtualenv")
    run(
        [python_bin(), "-m", "pip", "install", "--quiet", "-r", "requirements-dev.txt"],
        "install Python dependencies",
    )


def build_data(force: bool = False) -> None:
    if DOCS_DB.exists() and OPS_DB.exists() and not force:
        print("\n> databases already built (pass --rebuild to redo them)")
        return
    py = python_bin()
    # prepare_pack falls back to the synthetic fixture when data/pack/ is empty, so a
    # clean clone runs without the real documents.
    run([py, "-m", "ingest.prepare_pack"], "prepare the document pack")
    run([py, "-m", "ingest.workbook_loader"], "load the workbook into ops.sqlite")
    run([py, "-m", "ingest.pdf_chunker"], "chunk the documents into docs.sqlite")


def build_web(force: bool = False) -> None:
    if not have_npm():
        print(
            "\n! npm not found, so the front end cannot be built.\n"
            "  The API still works; the browser UI will not be served."
        )
        return
    if not NODE_MODULES.exists():
        run(["npm", "--prefix", "web", "install"], "install web dependencies")
    if WEB_DIST.exists() and not force:
        print("\n> web/dist already built (pass --rebuild to redo it)")
        return
    run(["npm", "--prefix", "web", "run", "build"], "build the front end")


def serve(port: int, reload: bool) -> None:
    print(f"\n{'=' * 62}")
    print(f"  ParcelPilot is serving on  http://127.0.0.1:{port}")
    print("  The API and the interface are one process - no separate front end.")
    print(f"{'=' * 62}\n")
    cmd = [
        python_bin(),
        "-m",
        "uvicorn",
        "app.main:app",
        "--port",
        str(port),
        "--host",
        "127.0.0.1",
    ]
    if reload:
        cmd.append("--reload")
    try:
        subprocess.run(cmd, cwd=ROOT)
    except KeyboardInterrupt:
        print("\nStopped.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the ParcelPilot support agent.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--check", action="store_true", help="Report readiness and exit.")
    parser.add_argument("--rebuild", action="store_true", help="Force the data and web builds.")
    parser.add_argument("--skip-web", action="store_true", help="Do not touch the front end.")
    parser.add_argument("--reload", action="store_true", help="Restart on source changes.")
    args = parser.parse_args()

    state = report()
    if args.check:
        return 0

    ensure_dependencies(state)
    build_data(force=args.rebuild)
    if not args.skip_web:
        build_web(force=args.rebuild)

    serve(args.port, args.reload)
    return 0


if __name__ == "__main__":
    sys.exit(main())

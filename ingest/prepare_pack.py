"""Ensures data/pack/ holds something ingestible before the loaders run.

If the real pack is present, this does nothing. If data/pack/ is empty, it builds and
copies in the synthetic fixture so a clean clone is runnable without the client's
documents. Either way the loaders downstream see one directory and one code path.

A Python helper rather than a shell conditional in the Makefile, because `make` picks
whatever /bin/sh it finds and multi-line conditionals do not survive the trip.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PACK_DIR = REPO_ROOT / "data" / "pack"
FIXTURE_DIR = REPO_ROOT / "fixtures" / "pack"

# Not content - just scaffolding that happens to live in the directory.
IGNORED = {"README.md", ".gitkeep"}

INGESTIBLE = {".pdf", ".md", ".xlsx", ".xlsm"}


def pack_contents(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(
        p
        for p in directory.iterdir()
        if p.is_file() and p.name not in IGNORED and p.suffix.lower() in INGESTIBLE
    )


def prepare() -> tuple[str, list[Path]]:
    PACK_DIR.mkdir(parents=True, exist_ok=True)

    existing = pack_contents(PACK_DIR)
    if existing:
        return "supplied", existing

    from fixtures.build_fixture_pack import build

    build()
    for source in pack_contents(FIXTURE_DIR):
        shutil.copy2(source, PACK_DIR / source.name)
    return "fixture", pack_contents(PACK_DIR)


def main() -> int:
    sys.path.insert(0, str(REPO_ROOT))
    origin, files = prepare()
    if origin == "supplied":
        print(f"data/pack/: {len(files)} files supplied")
    else:
        print(
            f"data/pack/: was empty - copied in the SYNTHETIC fixture pack "
            f"({len(files)} files). See fixtures/README.md."
        )
    for path in files:
        print(f"  {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

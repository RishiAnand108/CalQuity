# Data pack

The assessment source pack is **not committed**. It is CalQuity's material, and this
repository is public; republishing a client's documents is not a call this build makes.
The ingestion code that reads the pack is committed in full, as is `ingest/tiers.yaml`,
which is where the authority ranking of each document is recorded.

To run the system locally:

1. Drop the pack files into this directory (`data/pack/`).
2. Run `make data`.

That builds two read-only SQLite databases in `data/`:

- `docs.sqlite` — heading-level chunks with `authority_tier`, `status`, `version`,
  `effective_from`, `visibility`, `is_binding`, `superseded_by`.
- `ops.sqlite`  — typed tables from the workbook (accounts, orders, tickets) with real
  foreign keys, plus the `snapshot_at` constant read from the README sheet.

`snapshot_at` is the system's "now". No business-logic path calls `datetime.now()`, which
is what makes the eval suite deterministic.

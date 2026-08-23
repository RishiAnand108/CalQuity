# Fixture pack — SYNTHETIC

**Nothing in this directory is CalQuity's material.** It is a synthetic corpus written
to mirror the *shape* of the assessment pack: the same six documents at the same six
authority tiers, carrying the same kinds of contradiction — a deprecated policy that
still reads plausibly, two customer agreements that answer the same question
differently, an operations guide that has gone stale, and historical ticket resolutions
that are wrong.

It exists so the system is runnable and demonstrable end to end without republishing a
client's documents in a public repository, and so CI has something deterministic to run
against.

To use the real pack instead:

```bash
rm -f data/pack/*          # remove the fixture copy
cp /path/to/real/pack/* data/pack/
make data
```

Ingestion recognises the real files by the `match:` patterns in
[`ingest/tiers.yaml`](../ingest/tiers.yaml) and reads `.pdf` and `.md` through the same
chunker, so no code changes. Every number the system quotes is parsed from whatever is
in `data/pack/` at ingest time — the fee bands, the credit percentages, the SLA targets
and the snapshot date are all looked up at runtime, never compiled in.

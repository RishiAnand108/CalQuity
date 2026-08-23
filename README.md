# ParcelPilot Support Agent


> **Demo video** — _pinned here on submission._

A support agent over a deliberately inconsistent document corpus. Two authenticated
contexts share one tool layer; access is enforced in code rather than in the prompt;
and when sources disagree, an explicit authority ranking decides which one governs.

## The three things this build is actually about

**Authority, not similarity.** A deprecated v2 policy and the current v3 policy read
almost identically to a retriever. Ranking by similarity will cite the dead one. Every
chunk therefore carries `authority_tier`, `status`, `version` and `effective_from` in
its metadata, and conflict resolution reads those fields — it is not a prompt
instruction.

**Enforcement in the data layer.** The principal is bound to the request in middleware
and read from the session, never from a tool argument. Customer-role tool schemas
contain no `account_id` parameter at all, so the model cannot express the request that
would leak. Four enforcement points, defence in depth.

**Deterministic arithmetic.** Cancellation fees, service-credit percentages and SLA
clocks are policy applied to numbers. Pure Python calculators compute them and return
the governing clause alongside the figure. The model never does arithmetic.

## Setup

One command. It creates the virtualenv if needed, installs dependencies, builds the
databases and the front end, and serves the app on http://127.0.0.1:8000.

```bash
python run.py
```

`make` is not on a default Windows install, so `run.py` is the portable path; the
Makefile targets do the same work on Linux and macOS. Useful flags: `--check` reports
readiness and changes nothing, `--rebuild` forces the data and web builds, `--port N`
moves the server, `--reload` restarts on source changes.

For the chat agent, add a model key first:

```bash
cp .env.example .env
```

Then put an Anthropic API key in `ANTHROPIC_API_KEY`. Without one the agent cannot run,
and the app says so plainly — the tool layer, calculators, retrieval, the ops radar and
the whole test suite work regardless. `DATABASE_URL` can stay empty locally; the audit
log, escalations and ticket updates fall back to SQLite.

The source pack is not committed — see [`data/pack/README.md`](data/pack/README.md).
Drop the pack files in there before running `make data`.

```bash
make test           # unit and access-control tests
make lint           # ruff check + format check
make evals          # golden question set, prints the pass table
```

## Layout

| Path | What lives there |
| --- | --- |
| `ingest/` | PDF heading-chunker, workbook loader, `tiers.yaml` — the authority lookup |
| `core/` | `auth.py` (the gate), `repo.py` (the only module that writes SQL), `retrieval.py`, `calc.py`, `actions.py`, `signals.py` |
| `agent/` | Tool-calling loop, tool definitions, prompts, grounding check |
| `app/` | FastAPI entrypoint; serves the API and the built front end from one process |
| `web/` | Vite + React — chat, tool trace, ops radar, principal switcher |
| `evals/` | `golden.yaml` and the runner that prints the pass table |
| `tests/` | `test_access.py`, `test_calc.py`, `test_authority.py` |
| `docs/` | Architecture note, product note, AI-usage note |

## The written notes

The brief asks for three. They are separate files rather than sections of this README,
so that the first thing on this page stays the thing a reviewer needs first.

| Note | Covers |
| --- | --- |
| [Architecture](docs/architecture.md) | Agent design, tool design, document and structured-data handling, source reliability and conflict handling, and the major trade-offs |
| [Product](docs/product.md) | The additional problem chosen and how it is addressed, what I would build next, what was intentionally left out, and the single metric |
| [AI tool usage](docs/ai-usage.md) | Which tools, how they were used, and an honest account of the split |

Two more, not required but useful: the architecture note has a
[rendered version with full-size diagrams](docs/architecture.html), and
[the demo script](docs/demo-script.html) carries the verified figures for each beat. Both
are served by the running app at `/api/notes/architecture` and `/api/notes/demo`.

## The metric

**Autonomous resolution rate at a fixed entitlement-precision floor** — the share of
requests closed without a human, reported only while entitlement precision stays at or
above 98% on the golden set. Always as a pair. A deflection rate on its own rewards a
confident liar, and the fastest way to improve it is to stop escalating.

## Status

Working end to end: ingestion, the authorisation gate, the repository layer, the
calculators, retrieval, two-phase actions, the ops radar, the agent loop, the grounding
check and the full interface. 94 tests pass, access negatives at 100%.

Outstanding: the eval harness has a runner but no golden set, and there is no hosted
deployment yet. `GET /api/health` reports what is wired up by reading the modules and
databases rather than a hand-maintained flag.

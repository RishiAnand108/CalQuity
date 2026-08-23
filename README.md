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

## Status

Scaffold and CI. `GET /api/health` reports which features are wired up; that map is
flipped on branch by branch as the checkpoints in the build plan merge.

## Notes

Architecture, product and AI-tool-usage notes are in [`docs/`](docs/). The product note
names the single metric this system is judged on — autonomous resolution rate at a fixed
entitlement-precision floor — and states plainly what was left out.

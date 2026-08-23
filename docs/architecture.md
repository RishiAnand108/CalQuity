# Architecture note

> A rendered version with full-size diagrams is served by the app at
> [`/api/notes/architecture`](http://127.0.0.1:8000/api/notes/architecture) once it is
> running.

## Agent design

A direct tool-calling loop against the Messages API, roughly forty lines, bounded at six
hops. No agent framework: the loop is short enough not to need one, and the interface has
to render raw tool-call events — a framework would abstract away exactly the thing the
trace panel exists to show.

The loop yields events as they happen (`text`, `tool_call`, `assessment`, `proposal`,
`done`) so the trace fills in during the turn rather than after it. Conversation history
is client-held and returned with each turn; nothing about a conversation lives in process
memory, because two consecutive requests may land on different serverless instances.

The model's job is deliberately narrow: choose tools, and phrase the result. It does not
decide who the caller is, does not resolve conflicts between sources, does not compute
figures, and does not rate its own confidence. Each of those is a separate deterministic
component, for the same reason: anything the model decides is a thing that can go wrong
under pressure from a persuasive user.

```mermaid
flowchart TB
    B["Browser<br/>chat · tool trace · principal switcher"]
    B -->|message| A["Agent loop<br/>planner · max 6 hops · synthesiser"]
    B -->|session header| P["Resolve Principal<br/>user_id · role · account_id"]
    A -->|"tool name + args<br/>no account_id in the customer schema"| G
    P -->|"principal — never from the model"| G
    G{{"authorisation gate<br/>allow · redact · not_found"}}
    G --> R["repository"]
    G --> RT["retrieval"]
    G --> C["calculators"]
    G --> AC["actions"]
    R --> OPS[("ops.sqlite<br/>read-only")]
    RT --> DOCS[("docs.sqlite<br/>chunks · tiers · rates")]
    C --> DOCS
    AC --> NEON[("Neon Postgres<br/>audit · escalations")]
    G -.->|every decision, allow and deny| NEON
```

The principal and the model's request reach the gate along separate paths. Removing the
gate does not degrade access control — it removes it.

## Tool design

Eleven tools in four families, each narrow enough that the model's choice is unambiguous.
Broad tools are what make agents wander.

| Family | Tools | Notes |
| --- | --- | --- |
| Retrieval | `search_docs` | Hybrid lexical search, filtered by principal visibility *before* scoring |
| Structured | `get_account`, `get_order`, `list_orders`, `search_tickets`, `find_precedent` | Parameterised SQL through one repository module |
| Deterministic | `quote_cancellation`, `assess_service_credit`, `sla_status` | Pure Python; return the figure, its inputs, and the governing clause |
| Stateful | `propose_action`, `commit_action` | Propose writes nothing; commit needs a signed token |
| Internal | `scan_signals` | Ops admin only |

**Schemas are built per principal, and that is the access-control mechanism.** A
customer's `get_account` takes no arguments at all; none of their tools expose an
`account_id`. The model cannot express a cross-account request because the function
signature has nowhere to put one. This is visible in the app's Tools panel rather than
asserted in a document.

**Two-phase actions.** Asking a model to "check before acting" is a behavioural request,
and behavioural requests fail under pressure. `propose_action` returns an HMAC-signed,
single-use, TTL-bounded token binding the principal, the action kind, and a hash of the
exact payload. `commit_action` re-derives all three and re-runs the capability check. The
write path is unreachable without a token only the confirm button can redeem — the model
cannot skip the step because there is no tool that commits directly.

The token is a signed payload the client carries, not a server-side dictionary entry.
Anything held in process memory would work locally and fail in production.

## Document and structured-data handling

**Documents** are chunked at headings — the chunk is also the citation unit, so a citation
lands on "Support Policy v3 §4.1" rather than on a character range. Every chunk carries
`authority_tier`, `status`, `version`, `effective_from`, `visibility`, `is_binding` and
`superseded_by` as columns. The retriever filters and ranks on those columns. The ladder
is data, never a sentence in a prompt.

**Numbers are extracted, not hardcoded.** Fee bands, credit percentages and SLA targets
are parsed from the document tables into a `policy_rates` table at ingest, and the
calculators read that table. Change a fee schedule in a document, re-run ingest, and the
quoted fee changes with no code edit. Ingest *fails loudly* when a binding document yields
no parseable rates, because an empty rate table means the system has nothing to quote and
falling back to a compiled-in schedule is the exact failure the brief targets.

**Structured data** becomes typed SQLite tables with real foreign keys. `snapshot_at` is
read from the workbook and is the system's "now" — no business-logic path calls
`datetime.now()`, which is what makes the SLA figures identical in a test and in a demo
six weeks later. The audit log is the deliberate exception: it records when a request
actually happened.

Historical ticket resolutions load into their own table flagged `advisory_only`. They
carry no authority tier, so the citation path cannot accept one as the basis for an
entitlement even if the synthesiser tried.

## Source reliability and conflict handling

When two sources disagree, the lower tier number wins.

| Tier | Source | Governs | Handling |
| --- | --- | --- | --- |
| 1 | Executed customer agreement | That account only | Overrides general policy. Never retrievable across accounts. |
| 2 | Cancellation & Service Credit SOP v4 | Procedure and amounts | Wins over general policy on the mechanics it covers. |
| 3 | Support Policy v3 | Default entitlements, SLA | The baseline when no override exists. |
| 4 | Product Ops Guide & Known Issues | Operational reality | Explains cause and fault. Not an entitlement source. |
| 5 | Historical ticket resolutions | Nothing | Precedent only. Carries no tier, so it cannot be cited as a rule. |
| 6 | Support Policy v2 (deprecated) | Nothing | Excluded by a status filter. Retrievable only to explain what changed. |

**Two rules the tier numbers do not capture.**

*Documents govern rules; the workbook governs facts.* What a customer is owed comes from
the ladder. What actually happened — when it was booked, how late the pickup ran, who was
at fault — comes from the operational record, and no document overrides it. Where the two
disagree, the answer uses the policy and the mismatch is logged and surfaced on the radar
as a data-quality signal.

*Current is not the same as correct.* A document can be the newest of its kind and still
be stale. Where `superseded_by` is set, or a tier-4 claim is contradicted by the record,
the answer carries a freshness caveat rather than asserting the document flatly.

**Conflict is a first-class result.** When the retriever returns contradicting chunks from
different tiers, the response carries a conflict object naming both sources and the
winner, and the answer states the override out loud. Silently applying it is a worse
answer than explaining it, even when the number is identical.

Cross-tier conflicts resolve. **Same-tier conflicts do not** — two equally authoritative
sources disagreeing is routed to a human, not settled.

**The freshness trap, measured.** On the query *"cancellation fee window notice hours"*,
deprecated Support Policy v2 §4.1 scores **5.614** against the best current source at
**5.348**. Similarity ranking cites the dead policy. What prevents it is a status column,
not a better embedding — and the interface reports what it excluded and the score it would
have had, so the claim is checkable.

## Major technical trade-offs

**No embedding model or vector database.** Six documents do not need one, and the failure
this corpus is built around is the one embeddings cause: v2 and v3 read almost
identically. BM25 over heading-sized chunks plus a hard status filter is more accurate
here. It also keeps the bundle inside a serverless function limit that
`sentence-transformers` would exceed several times over by pulling in Torch. If retrieval
quality ever demanded vectors, the answer is precomputed embeddings committed at ingest,
not the model at runtime.

**Read-only SQLite for the pack, Postgres for the three tables that change.** Serverless
filesystems are ephemeral. Bundling the pack as read-only SQLite is fine; the audit log,
escalations and ticket updates would vanish, so they go to Neon. Locally, `DATABASE_URL`
is empty and they fall back to SQLite, so the system runs with no external dependency.

**Redundant enforcement.** Every row is re-checked at the gate even though the SQL
predicate already scoped it. That is wasted work by design — the point of four enforcement
points is that none of them is trusted to be the only one working.

**Escalation is tuned to over-trigger.** Escalating something answerable wastes a few
minutes of an agent's time; answering something that needed judgement can cost a customer
money. The two errors have unequal costs, so the system deliberately takes the cheaper
one. A silent agreement on a question about money escalates rather than falling back to
the general policy, even though the general policy would produce a defensible number.

**Six-hop ceiling.** A serverless function has a hard wall-clock limit and an agent that
has not converged in six tool calls is not about to. Exhausting the loop reports failure
rather than presenting the last partial draft as an answer.

## What is not built

No real authentication or SSO — the requirement is about enforcement points, and mocking
the identity provider keeps those visible. No write-back to a real ticketing system. No
re-ranker and no fine-tuning. No conversation memory across sessions, no multi-tenant
deployment, no rate limiting.

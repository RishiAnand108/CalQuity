# Product note

## The additional problem I chose

**Trust and reliability**, with **proactive issue detection** shipped as the visible
surface.

The brief offers two deep problems. I picked trust because the corpus is the argument: it
was built broken on purpose — a deprecated policy that still reads plausibly, two customer
agreements that answer the same question differently, an operations guide that has gone
stale, and historical resolutions that are confidently wrong. A system that scores well on
that corpus by accident is a system that will be wrong on the next one.

Three things address it, and none of them is a prompt instruction.

**Authority lives in the data.** Every chunk carries its tier, status, version and
effective date as columns. Conflict resolution reads those columns. Measured on this pack,
the deprecated policy out-scores every current source on a plain cancellation query —
5.614 against 5.348 — so ranking by similarity cites the dead one. A status filter
prevents it, and the interface reports what it excluded *and the score it would have had*,
which turns the claim into something a reviewer can check rather than believe.

**Arithmetic is deterministic.** Fees, credits and SLA clocks are computed in Python from
rates parsed out of the documents at ingest. The model never multiplies. This caught
itself during development: the agent wrote "25% — $1,200 on this order", the grounding
check rejected the answer because $1,200 traced to no tool output, and the fix was to
return the overridden amount from the calculator rather than to loosen the check.

**A grounding check the model does not write.** Every number in a draft must trace to a
retrieved chunk or a calculator output. What survives gets one of three states — grounded,
partial, unsupported — computed from what the tools returned. A model asked to rate its
own confidence says "high".

For the visible bonus, the **ops radar** runs six deterministic detectors: SLA breach and
at-risk, volume spike against a trailing baseline, emerging clusters, multi-account
issues, per-lane anomalies, and data-quality mismatches where a past resolution
contradicts the policy that governs it. Detection is arithmetic; the model only narrates.
A model asked whether something looks like a problem always finds one.

## What I would build next, in order

1. **Agreement change-detection.** When a document is replaced, re-run the golden set and
   report which answers moved. Today a contract amendment silently changes what customers
   are owed with nothing flagging it. This is the highest-value item and the cheapest.

2. **Corrections become eval cases.** When a human overturns an agent answer, capture the
   question, the trace and the correction as a new golden case. The eval suite then grows
   from real failures instead of from what I imagined might break.

3. **Coverage analysis.** Cluster the questions that escalate for "no binding source" and
   rank them by volume. That is the fastest route from a support agent to a documentation
   roadmap — it tells ParcelPilot which policies do not exist yet.

4. **Confidence-weighted routing.** Partial answers currently go to the customer with a
   caveat. They could instead route to a human first when the account is high-value or the
   amount is large, using the caveat as the routing signal.

5. **Real ticketing write-back**, once there is a system to write back to.

## What I intentionally left out

- **Real authentication and SSO.** The requirement is about *where* enforcement happens.
  Mocking the identity provider keeps the interesting part — schemas without an
  `account_id`, an injected account predicate, a gate on every row — visible instead of
  buried behind a login.
- **A vector database and any embedding model.** Six documents do not justify one, and the
  specific failure here is the one embeddings cause. This is a decision, not an omission.
- **A re-ranker and any fine-tuning.** Same reasoning at a smaller scale.
- **Conversation memory across sessions.** History is client-held for the current turn
  only.
- **Multi-tenant deployment and rate limiting.**
- **Write-back to a real ticketing system.** Escalations land in a table a human can work.

**Still outstanding rather than decided against**: the eval harness is written as a runner
but the golden set is not, and there is no hosted deployment yet. Both are gaps, not
choices, and I would rather say so than present them as scope decisions.

**And one substitution worth stating plainly**: the assessment source pack was never on
the build machine, so the corpus is a synthetic pack carrying the same six tiers and the
same contradictions, clearly marked in `fixtures/README.md`. Ingestion reads `.pdf` and
`.md` through one path — the real documents drop into `data/pack/` and are picked up with
no code change. Fabricating volume silently would undercut the entire trust argument the
submission makes everywhere else.

## The metric

**Autonomous resolution rate at a fixed entitlement-precision floor.**

The share of requests closed without a human, measured *only while entitlement precision
stays at or above 98% on the golden set*. Reported as a pair, never as the first number
alone.

Deflection rate on its own rewards a confident liar: the fastest way to improve it is to
stop escalating, and a support agent that answers everything scores perfectly right up
until it costs a customer money. Pairing it with a precision floor makes it impossible to
game in the direction that would actually hurt ParcelPilot — the only way to move the
headline number is to make the system genuinely able to answer more questions correctly.

The floor is the part that matters. If precision drops below it, the resolution rate is
not reported at all, because at that point it is measuring the wrong thing.

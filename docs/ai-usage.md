# AI tool usage

## What I used

**Claude Code** (Anthropic, Opus 5) — as the primary implementation tool, run from the
desktop app against this repository. It is the only AI coding tool used on this project.

The application itself calls the **Anthropic Messages API** at runtime for the agent
loop; that is a product dependency rather than a development tool, and it is documented
in the architecture note.

## How I used it

I wrote the build plan first — the scope decision, the four-layer architecture, the
authority ladder, the tool catalogue, the enforcement points, the escalation policy and
the metric — and used Claude Code to implement against it. The architectural decisions
in this submission are the plan's; the code that realises them is largely the tool's,
written under direction and reviewed as it landed.

In practice that meant:

**Implementation.** Ingestion, the authorisation gate, the repository layer, the
calculators, retrieval, the two-phase action system, the signal detectors, the agent
loop, the grounding check, the FastAPI surface and the React interface. Delivered feature
by feature, each one on a branch, squash-merged once green.

**Tests.** The access-control negatives, the calculator expectations and the authority
ladder cases. The calculator expectations were worked out by hand against the fixture
documents rather than recorded from a program run — a test that records whatever the code
produced passes just as happily when the code is wrong.

**Verification.** This is where it was most useful, and it is worth being specific,
because the interesting output was not code:

- Running the demo questions end to end surfaced two grounding-check false positives that
  no amount of reading would have found. Band boundaries like "4 hours or more" were
  excluded from the set of grounded values, so correct answers were being downgraded to
  `unsupported`.
- The same run caught the model computing `25% × $4,800 = $1,200` itself. The check was
  right to reject it. The fix was to return the overridden amount from the calculator so
  the model never has to multiply — a design change prompted by an empirical result.
- Comparing local and remote after a push conflict found that merging a stale branch into
  `main` had rewritten an import from `UTC` to `timezone` while leaving the usage as
  `UTC`. Every audit write would have raised `NameError`, and since every tool call
  writes an audit entry, the whole application was broken on the pushed tree. Confirmed
  by executing that tree, not inferred from lint output.

**Documentation.** The architecture note, this note, the product note and the demo script,
drafted by the tool and edited by me.

## What I did not delegate

The build plan and every architectural decision in it: choosing both chatbot contexts,
ranking authority in metadata rather than in the prompt, enforcing access at four points
in the data layer, refusing an embedding model for a six-document corpus, splitting
actions into propose and commit, tuning escalation toward the cheaper error, and choosing
the metric.

Reviewing what landed, including the decision to keep the synthetic fixture pack clearly
marked rather than quietly presenting it as the real corpus.

## An honest note on the split

The great majority of the lines in this repository were written by Claude Code. I do not
think that is worth disguising, and the interesting question is what remained mine: the
decisions the tool would not have made unprompted. Several of them are counter-intuitive
and would read as omissions to someone who assumed the defaults — no vector database, no
agent framework, redundant enforcement, deliberately over-triggering escalation. Each is
argued in the architecture note.

The one thing I would highlight as a genuine collaboration rather than delegation is the
verification loop above. Running the system against its own demo script produced findings
that changed the design, and that is a different mode of working from asking a model to
write a module.

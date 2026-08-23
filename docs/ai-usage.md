# AI tool usage

## What I used

I used multiple AI tools during the development of this project, with different roles at different stages:

- **ChatGPT** — used during the planning and architecture stage to help structure the project, break the requirements into components, and develop the initial implementation plan.
- **Claude Code (free tier)** — used to review and improve the architecture, refine implementation decisions, investigate issues, and assist with development.
- **Antigravity** — used as the primary coding/implementation assistant for turning the planned architecture and features into working code.

The application itself calls the **Anthropic Messages API** at runtime for the agent loop. This is a product dependency rather than a development tool and is documented separately in the architecture note.

## How I used them

I did not start by asking an AI tool to independently design and build the entire application. I first developed the overall structure and implementation plan, including the scope, four-layer architecture, authority ladder, tool catalogue, enforcement points, escalation policy, and evaluation metric.

I then used AI tools iteratively to turn that plan into a working system.

**Planning and architecture.** ChatGPT was used to help structure the project and develop the initial build plan. I made the final architectural choices, including the use of two chatbot contexts, metadata-based authority ranking, multiple access-control enforcement points, a deliberately simple retrieval approach for the six-document corpus, two-phase actions, and the escalation policy.

**Architecture refinement.** I used Claude Code on the free tier to challenge, improve, and refine parts of the initial architecture and implementation approach. This included identifying weaknesses and helping translate the design decisions into concrete system components.

**Implementation.** Antigravity was used extensively for coding the application from the resulting structure and plan. This included ingestion, the authorization gate, repository layer, calculators, retrieval, the two-phase action system, signal detectors, agent loop, grounding check, FastAPI surface, React interface, and associated tests.

The code was developed feature by feature, with the implementation reviewed and verified as it landed.

**Tests.** I defined the important test expectations, particularly for access-control negatives, calculator behaviour, and authority-ladder cases. The calculator expectations were worked out manually against the fixture documents rather than simply recording whatever the implementation produced. This was important because a test that records the program's own output can pass even when the implementation is wrong.

**Verification.** This was one of the most valuable parts of using the AI tools. I ran the system against the demo scenarios and investigated the actual behaviour rather than relying only on generated code or static inspection.

For example:

- The end-to-end demo run exposed two grounding-check false positives. Boundary values such as "4 hours or more" were not being recognised as grounded values, so correct answers were incorrectly downgraded to `unsupported`.
- The same run caught the model independently computing `25% × $4,800 = $1,200`. The grounding check correctly rejected this because the amount had not come from an approved calculator. Instead of weakening the check, I changed the design so the calculator returns the overridden amount directly, meaning the model does not need to perform the multiplication itself.
- Comparing the local and pushed trees after a merge conflict exposed an import regression where `UTC` had been changed to `timezone` while the code still referenced `UTC`. Because every tool call writes an audit entry, this would have caused a `NameError` throughout the application. I confirmed the problem by executing the affected tree rather than relying only on linting.

These findings resulted in changes to the implementation and, in some cases, to the design itself.

**Documentation.** The architecture note, AI usage note, product note, and demo script were produced with AI assistance and then reviewed and edited by me.

## What I did not delegate

The important architectural decisions were mine.

I decided:

- which chatbot contexts the system should support;
- how authority should be represented and ranked;
- where authorization should be enforced;
- why an embedding/vector database was unnecessary for a six-document corpus;
- why actions should be separated into proposal and commit phases;
- how escalation should work;
- which failure mode should be treated as the cheaper error;
- what metric should be used to evaluate the system;
- and how the synthetic fixture corpus should be represented and disclosed.

I also reviewed the resulting implementation and made decisions based on observed system behaviour.

## An honest note on the split

A substantial portion of the repository was produced with AI coding assistance, particularly through Antigravity and Claude Code. I do not think that is useful to disguise.

The contribution I want to make clear is that **AI assistance was primarily used to accelerate implementation, while the system structure, architectural trade-offs, verification process, and final engineering decisions remained under my direction**.

The most important part of the collaboration was not simply generating code. It was the verification loop: I ran the system against real demo scenarios, investigated failures, and used those observations to change the implementation and, where necessary, the design.

That distinction matters because several of the final decisions were deliberately non-default — for example, using no vector database, enforcing authorization redundantly, and deliberately over-triggering escalation. These were engineering choices made for the constraints of this project rather than defaults generated by the coding tools.
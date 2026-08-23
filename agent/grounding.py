"""The grounding check, and the three confidence states.

The brief restricts the system to the supplied pack, which makes the model's own
knowledge of logistics a liability rather than a fallback. So every claim in a draft
answer has to trace to something: a retrieved chunk, or a calculator output. A number
that traces to neither fails the draft, and a failed draft escalates.

The confidence state is computed here, deterministically, from what the tools returned.
It is never written by the model - a model asked to rate its own confidence will say
"high", and that is the failure this whole system is built to avoid.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

# Numbers that carry meaning in an answer. Deliberately loose on formatting - "1,200",
# "1200.00" and "25%" all have to be caught.
NUMBER = re.compile(r"\b\d[\d,]*(?:\.\d+)?%?")

# Numbers nobody needs to justify: identifiers, tier labels, clause references.
IDENTIFIER_CONTEXT = re.compile(
    r"(?:ORD|TKT|ESC|RES|KI)-[\w.]*\d|"
    r"(?:tier|section|clause|v|version|sev|severity)\s*\d|"
    r"\b(?:POL|SOP|NEA|LSA|POG)\d*-[\d.]+",
    re.IGNORECASE,
)


class Confidence(str, Enum):
    # A binding source covers the question, every number came from a calculator, and
    # no conflict is unresolved.
    GROUNDED = "grounded"
    # Answered, but with a stated caveat - a freshness warning, a fact the pack does
    # not record, or a rule covering the general case but not this variant.
    PARTIAL = "partial"
    # Not answered. No binding source, a same-tier conflict, or a failed check.
    UNSUPPORTED = "unsupported"


@dataclass
class Assessment:
    confidence: Confidence
    reasons: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    ungrounded_numbers: list[str] = field(default_factory=list)
    citations: list[dict] = field(default_factory=list)
    should_escalate: bool = False
    escalate_because: str = ""

    def as_dict(self) -> dict:
        return {
            "confidence": self.confidence.value,
            "reasons": self.reasons,
            "caveats": self.caveats,
            "ungrounded_numbers": self.ungrounded_numbers,
            "citations": self.citations,
            "should_escalate": self.should_escalate,
            "escalate_because": self.escalate_because,
        }


def _normalise(token: str) -> str:
    return token.replace(",", "").rstrip("%").rstrip(".")


def _numbers_in(text: str) -> list[str]:
    """Every number in the draft that is not part of an identifier."""
    masked = IDENTIFIER_CONTEXT.sub(" ", text)
    return [m.group(0) for m in NUMBER.finditer(masked)]


def _grounded_values(calls: list) -> set[str]:
    """Every number the tools actually produced.

    Built from calculator outputs and from the text of retrieved chunks, so a figure
    quoted straight out of a policy table counts as grounded even when no calculator
    computed it.
    """
    values: set[str] = set()

    for call in calls:
        if not call.ok:
            continue

        if call.quote:
            values.add(_normalise(str(call.quote["value"])))
            values.add(_normalise(f"{float(call.quote['value']):.2f}"))
            for value in (call.quote.get("inputs") or {}).values():
                if isinstance(value, int | float):
                    values.add(_normalise(str(value)))
                    values.add(_normalise(f"{float(value):g}"))
                elif isinstance(value, str):
                    # Includes the band label ("4h or more"). Its boundary is a real
                    # calculator output and answers quote it constantly - excluding it
                    # made the check reject correct, fully-sourced answers.
                    values.update(_normalise(n) for n in NUMBER.findall(value))

        for citation in call.citations:
            text = citation.get("text") or ""
            values.update(_normalise(n) for n in NUMBER.findall(text))

        # Row data: order values, delays, counts the answer may legitimately restate.
        rows = call.result if isinstance(call.result, list) else [call.result]
        for row in rows:
            if isinstance(row, dict):
                for value in row.values():
                    if isinstance(value, int | float):
                        values.add(_normalise(str(value)))
                        values.add(_normalise(f"{float(value):g}"))
                    elif isinstance(value, str):
                        values.update(_normalise(n) for n in NUMBER.findall(value))

    return {v for v in values if v}


def check(draft: str, calls: list) -> Assessment:
    """Assess a draft answer against what the tools returned."""
    assessment = Assessment(confidence=Confidence.GROUNDED)

    binding: list[dict] = []
    conflicts: list[dict] = []
    freshness: list[dict] = []
    escalation_reasons: list[str] = []
    advisory_only_sources = False
    has_quote = False

    for call in calls:
        if not call.ok:
            continue

        if call.quote:
            has_quote = True

        for citation in call.citations:
            if citation.get("is_binding") or citation.get("authority_tier", 9) <= 3:
                binding.append(citation)

        if isinstance(call.result, dict):
            conflicts.extend(call.result.get("conflicts") or [])
            freshness.extend(call.result.get("freshness_warnings") or [])
            if call.result.get("advisory_only"):
                advisory_only_sources = True
            if call.result.get("calculable") is False:
                escalation_reasons.append(
                    call.result.get("escalate_because") or call.result.get("reason", "")
                )

    assessment.citations = binding

    # 1. Nothing binding was found. The pack does not cover this.
    if not binding and not has_quote:
        assessment.confidence = Confidence.UNSUPPORTED
        assessment.reasons.append("no binding source at any authority tier covers this question")
        assessment.should_escalate = True
        assessment.escalate_because = "the documentation does not cover this question"
        return assessment

    # 2. A calculator said no rule applies. This is the escalation signal, and it
    #    outranks a well-formed draft that happens to read plausibly.
    if escalation_reasons:
        assessment.confidence = Confidence.UNSUPPORTED
        assessment.reasons.append("a governing rule for this case does not exist in the pack")
        assessment.should_escalate = True
        assessment.escalate_because = escalation_reasons[0]
        return assessment

    # 3. Two binding sources at the same tier disagreeing is not something to settle.
    #    Cross-tier conflicts resolve by the ladder; same-tier ones need a human.
    for conflict in conflicts:
        winner = conflict.get("winner", {})
        loser = conflict.get("loser", {})
        if winner.get("authority_tier") == loser.get("authority_tier"):
            assessment.confidence = Confidence.UNSUPPORTED
            assessment.reasons.append(
                f"{winner.get('doc_id')} and {loser.get('doc_id')} are the same authority "
                f"tier and disagree"
            )
            assessment.should_escalate = True
            assessment.escalate_because = "two equally authoritative sources disagree"
            return assessment

    # 4. Every number in the draft must trace to a tool result.
    grounded = _grounded_values(calls)
    for token in _numbers_in(draft):
        if _normalise(token) not in grounded:
            assessment.ungrounded_numbers.append(token)

    if assessment.ungrounded_numbers:
        assessment.confidence = Confidence.UNSUPPORTED
        assessment.reasons.append(
            "these figures trace to no retrieved source or calculator output: "
            + ", ".join(assessment.ungrounded_numbers[:5])
        )
        assessment.should_escalate = True
        assessment.escalate_because = (
            "the draft answer contained a figure that could not be traced to a source"
        )
        return assessment

    # 5. Answerable, with caveats.
    for warning in freshness:
        assessment.caveats.append(f"{warning['doc_id']}: {warning['warning']}")

    if advisory_only_sources:
        assessment.caveats.append(
            "past resolutions were consulted for context only - they are not a basis "
            "for what is owed"
        )

    if conflicts:
        winner = conflicts[0].get("winner", {})
        loser = conflicts[0].get("loser", {})
        assessment.reasons.append(
            f"{winner.get('doc_id')} (tier {winner.get('authority_tier')}) governs over "
            f"{loser.get('doc_id')} (tier {loser.get('authority_tier')})"
        )

    if assessment.caveats:
        assessment.confidence = Confidence.PARTIAL
    else:
        assessment.confidence = Confidence.GROUNDED
        assessment.reasons.append(
            "a current binding source covers the question and every figure came from a "
            "calculator or a cited clause"
        )

    return assessment

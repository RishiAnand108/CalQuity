"""Retrieval over the document pack: BM25, filtered by authority and by principal.

Two deliberate decisions.

**No embeddings.** Six documents do not need a vector database, and the failure this
corpus is built around is precisely the one embeddings cause: a deprecated v2 policy and
the current v3 embed almost identically, so cosine distance will happily rank the dead
one first. Lexical scoring over heading-sized chunks plus a hard status filter is both
more accurate here and small enough to deploy in a serverless bundle - sentence-
transformers would drag in Torch and blow the function size limit several times over.

**Visibility is a pre-filter, not a post-filter.** Chunks the principal may not see are
removed from the corpus before scoring, so another account's agreement cannot surface
even as an unranked near-miss. Filtering after scoring would leave the fragment sitting
in memory next to the answer, one bug away from a citation snippet.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from rank_bm25 import BM25Okapi

from core import repo
from core.auth import Effect, Principal, authorize_chunk

TOKEN = re.compile(r"[a-z0-9]+")

# Terms the corpus uses interchangeably. Cheap, and it saves a retrieval miss when a
# customer says "cancel my booking" and the policy says "cancellation notice".
SYNONYMS = {
    "cancel": ["cancellation", "cancelling"],
    "cancelling": ["cancellation", "cancel"],
    "refund": ["credit", "fee"],
    "late": ["delay", "delayed"],
    "delay": ["late", "delayed"],
    "compensation": ["credit"],
    "sla": ["response", "target", "severity"],
    "charge": ["fee"],
    "cost": ["fee"],
}


@dataclass
class Hit:
    chunk_id: str
    doc_id: str
    title: str
    section: str
    clause_id: str | None
    page: int
    text: str
    authority_tier: int
    status: str
    version: str | None
    effective_from: str | None
    is_binding: bool
    superseded_by: str | None
    visibility: str
    score: float

    def as_dict(self, snippet: int = 320) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "title": self.title,
            "section": self.section,
            "clause_id": self.clause_id,
            "page": self.page,
            "authority_tier": self.authority_tier,
            "status": self.status,
            "version": self.version,
            "is_binding": self.is_binding,
            "superseded_by": self.superseded_by,
            "score": round(self.score, 3),
            "text": self.text[:snippet] + ("..." if len(self.text) > snippet else ""),
        }


@dataclass
class Conflict:
    """A contradiction between tiers, reported rather than silently resolved.

    Explaining the override is a better answer than applying it quietly, and it is the
    single most demonstrable moment in the system.
    """

    winner: Hit
    loser: Hit
    reason: str

    def as_dict(self) -> dict:
        return {
            "winner": self.winner.as_dict(160),
            "loser": self.loser.as_dict(160),
            "reason": self.reason,
        }


@dataclass
class Result:
    hits: list[Hit] = field(default_factory=list)
    conflicts: list[Conflict] = field(default_factory=list)
    excluded: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "hits": [h.as_dict() for h in self.hits],
            "conflicts": [c.as_dict() for c in self.conflicts],
            "excluded": self.excluded,
        }


def tokenize(text: str) -> list[str]:
    return TOKEN.findall(text.lower())


def expand(query: str) -> list[str]:
    tokens = tokenize(query)
    out = list(tokens)
    for token in tokens:
        out.extend(SYNONYMS.get(token, []))
    return out


@lru_cache(maxsize=1)
def _corpus() -> tuple[list[dict], BM25Okapi]:
    """Load every chunk once and build the index.

    Cached for the process. On a serverless instance that means one build per cold
    start, which for thirty chunks is immaterial.
    """
    with repo.connect_docs() as conn:
        rows = conn.execute(
            "SELECT c.chunk_id, c.doc_id, c.section, c.clause_id, c.page, c.text,"
            "       d.title, d.authority_tier, d.status, d.version, d.effective_from,"
            "       d.is_binding, d.superseded_by, d.visibility"
            " FROM chunks c JOIN documents d ON d.doc_id = c.doc_id"
            " ORDER BY c.doc_id, c.ord"
        ).fetchall()

    chunks = [dict(row) for row in rows]
    # The index is built over the section heading plus the body, so a query naming a
    # topic matches the heading even when the body phrases it differently.
    index = BM25Okapi([tokenize(f"{c['section']} {c['text']}") for c in chunks])
    return chunks, index


def reset_cache() -> None:
    """Drop the cached index. Used by tests that rebuild the pack."""
    _corpus.cache_clear()


def search(
    principal: Principal,
    query: str,
    tiers: list[int] | None = None,
    include_deprecated: bool = False,
    limit: int = 6,
) -> Result:
    """Retrieve chunks this principal may see, ranked by relevance then authority.

    `include_deprecated` exists for one legitimate question - "what changed between v2
    and v3" - and defaults to off. Nothing in the answer path turns it on.
    """
    chunks, index = _corpus()
    scores = index.get_scores(expand(query))

    result = Result()
    candidates: list[Hit] = []

    for chunk, score in zip(chunks, scores, strict=False):
        # 1. Access control, before scoring is used for anything.
        decision = authorize_chunk(principal, chunk["visibility"])
        if decision.effect is Effect.NOT_FOUND:
            continue

        # 2. Deprecated documents are excluded by status, not by hoping the ranker
        #    prefers the newer one. v2 and v3 are near-identical text.
        if chunk["status"] == "DEPRECATED" and not include_deprecated:
            if score > 0:
                result.excluded.append(
                    {
                        "doc_id": chunk["doc_id"],
                        "title": chunk["title"],
                        "section": chunk["section"],
                        "reason": f"status DEPRECATED, superseded by {chunk['superseded_by']}",
                        "would_have_scored": round(float(score), 3),
                    }
                )
            continue

        if tiers and chunk["authority_tier"] not in tiers:
            continue
        if score <= 0:
            continue

        candidates.append(
            Hit(
                chunk_id=chunk["chunk_id"],
                doc_id=chunk["doc_id"],
                title=chunk["title"],
                section=chunk["section"],
                clause_id=chunk["clause_id"],
                page=chunk["page"],
                text=chunk["text"],
                authority_tier=chunk["authority_tier"],
                status=chunk["status"],
                version=chunk["version"],
                effective_from=chunk["effective_from"],
                is_binding=bool(chunk["is_binding"]),
                superseded_by=chunk["superseded_by"],
                visibility=chunk["visibility"],
                score=float(score),
            )
        )

    # Relevance first, then authority as the tie-break. Ordering by tier alone would
    # return the agreement for every question regardless of topic.
    candidates.sort(key=lambda h: (-h.score, h.authority_tier))
    result.hits = candidates[:limit]
    result.conflicts = detect_conflicts(result.hits)
    return result


TOPIC_MARKERS = {
    "cancellation": ("cancel",),
    "service_credit": ("credit",),
    "sla": ("response target", "first response", "severity"),
}


def _topic(hit: Hit) -> str | None:
    haystack = f"{hit.section} {hit.text}".lower()
    for topic, markers in TOPIC_MARKERS.items():
        if any(marker in haystack for marker in markers):
            return topic
    return None


def detect_conflicts(hits: list[Hit]) -> list[Conflict]:
    """Find cross-tier contradictions among the returned chunks.

    Only cross-tier pairs resolve. Two binding sources at the same tier disagreeing is
    not something this system settles - that case is routed to escalation by
    agent/grounding.py rather than decided here.
    """
    conflicts: list[Conflict] = []
    by_topic: dict[str, list[Hit]] = {}
    for hit in hits:
        topic = _topic(hit)
        if topic and hit.is_binding:
            by_topic.setdefault(topic, []).append(hit)

    for topic, group in by_topic.items():
        if len(group) < 2:
            continue
        ranked = sorted(group, key=lambda h: h.authority_tier)
        winner = ranked[0]
        for loser in ranked[1:]:
            if loser.authority_tier == winner.authority_tier:
                continue
            conflicts.append(
                Conflict(
                    winner=winner,
                    loser=loser,
                    reason=(
                        f"Both cover {topic.replace('_', ' ')}. {winner.title} is tier "
                        f"{winner.authority_tier} and governs over {loser.title} at "
                        f"tier {loser.authority_tier}."
                    ),
                )
            )
    return conflicts


def freshness_warnings(hits: list[Hit]) -> list[dict]:
    """Flag sources that are current but may still be stale.

    Being the newest of its kind does not make a document correct. Where superseded_by
    is set, or a non-binding operational claim is contradicted by the record, the
    answer carries a caveat instead of asserting the document flatly.
    """
    warnings = []
    for hit in hits:
        if hit.superseded_by:
            warnings.append(
                {
                    "doc_id": hit.doc_id,
                    "section": hit.section,
                    "warning": f"superseded by {hit.superseded_by}",
                }
            )
        elif not hit.is_binding and hit.authority_tier == 4:
            warnings.append(
                {
                    "doc_id": hit.doc_id,
                    "section": hit.section,
                    "warning": (
                        "operational guidance, not an entitlement source - verify against "
                        "the current record before relying on it"
                    ),
                }
            )
    return warnings

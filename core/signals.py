"""Deterministic detectors for the ops radar.

The discipline that makes this credible: detection is arithmetic, and the model only
narrates. Every count, ratio and threshold below is computed in Python from the
workbook. Nothing here asks a model whether something looks like a problem, because a
model asked that question will always find one.

Every clock reads the workbook snapshot, so the radar shows the same signals today as
it will during the demo.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import timedelta

from core import calc, repo
from core.auth import Effect, Principal, authorize_capability
from core.calc import NotCalculable

STOPWORDS = {
    "the",
    "a",
    "an",
    "and",
    "or",
    "of",
    "to",
    "for",
    "on",
    "in",
    "is",
    "was",
    "we",
    "our",
    "my",
    "it",
    "this",
    "that",
    "with",
    "at",
    "by",
    "again",
    "not",
    "has",
    "have",
    "been",
    "are",
    "be",
    "please",
    "query",
    "there",
    "their",
}
WORD = re.compile(r"[a-z][a-z-]{2,}")


@dataclass
class Signal:
    detector: str
    severity: str  # critical | high | medium | low
    title: str
    detail: str
    accounts: list[str] = field(default_factory=list)
    tickets: list[str] = field(default_factory=list)
    orders: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    recency_days: float = 0.0
    # Filled in by the narrator, which is the only place a model touches the radar.
    why_it_matters: str = ""

    @property
    def rank(self) -> float:
        """severity x accounts affected x recency, as the plan specifies."""
        weight = {"critical": 4.0, "high": 3.0, "medium": 2.0, "low": 1.0}[self.severity]
        breadth = 1.0 + 0.5 * max(0, len(self.accounts) - 1)
        recency = 1.0 / (1.0 + self.recency_days / 7.0)
        return round(weight * breadth * recency, 4)

    def as_dict(self) -> dict:
        return {
            "detector": self.detector,
            "severity": self.severity,
            "title": self.title,
            "detail": self.detail,
            "accounts": self.accounts,
            "tickets": self.tickets,
            "orders": self.orders,
            "metrics": self.metrics,
            "rank": self.rank,
            "why_it_matters": self.why_it_matters,
        }


def _age_days(when: str | None) -> float:
    parsed = repo.parse_dt(when)
    if parsed is None:
        return 999.0
    return round((repo.snapshot_at() - parsed).total_seconds() / 86400.0, 2)


# --- 1. SLA breach and at-risk ------------------------------------------------------


def detect_sla(principal: Principal) -> list[Signal]:
    """Open tickets past their response target, or inside the last 20% of the window.

    The target comes from the ladder, so an enterprise account with a 1-hour clause
    breaches sooner than the published 2-hour default. That is the point.
    """
    signals: list[Signal] = []
    for ticket in repo.search_tickets(principal, status="OPEN", limit=100):
        try:
            quote = calc.sla_status(principal, ticket["ticket_id"])
        except (NotCalculable, repo.NotFound):
            continue

        state = quote.inputs["state"]
        if state not in ("breached", "at_risk"):
            continue

        elapsed = quote.inputs["elapsed_hours"]
        target = quote.inputs["target_hours"]
        signals.append(
            Signal(
                detector="sla",
                severity="critical" if state == "breached" else "high",
                title=(
                    f"{ticket['ticket_id']} {ticket['severity']} "
                    f"{'past due' if state == 'breached' else 'approaching its target'}"
                ),
                detail=(
                    f"{elapsed:g}h elapsed against a {target:g}h target "
                    f"({quote.governing.doc_id} {quote.governing.clause_id})."
                ),
                accounts=[ticket["account_id"]],
                tickets=[ticket["ticket_id"]],
                metrics={
                    "elapsed_hours": elapsed,
                    "target_hours": target,
                    "state": state,
                    "governing": quote.governing.doc_id,
                },
                recency_days=_age_days(ticket.get("created_at")),
            )
        )
    return signals


# --- 2. Volume spike ----------------------------------------------------------------


def detect_volume_spike(
    principal: Principal, window_days: int = 7, ratio: float = 1.6, minimum: int = 6
) -> list[Signal]:
    """Rolling window against the trailing baseline, per category.

    A ratio alone fires on noise when counts are small, so a minimum absolute count
    has to clear too.
    """
    now = repo.snapshot_at()
    window_start = now - timedelta(days=window_days)
    baseline_start = now - timedelta(days=window_days * 4)

    recent: Counter = Counter()
    baseline: Counter = Counter()
    recent_tickets: dict[str, list[str]] = defaultdict(list)
    accounts: dict[str, set] = defaultdict(set)

    for ticket in repo.search_tickets(principal, limit=100):
        created = repo.parse_dt(ticket.get("created_at"))
        category = ticket.get("category") or "uncategorised"
        if created is None:
            continue
        if created >= window_start:
            recent[category] += 1
            recent_tickets[category].append(ticket["ticket_id"])
            accounts[category].add(ticket["account_id"])
        elif created >= baseline_start:
            baseline[category] += 1

    signals: list[Signal] = []
    baseline_windows = 3  # the trailing period covers three windows of the same length
    for category, count in recent.items():
        if count < minimum:
            continue
        expected = baseline[category] / baseline_windows
        if expected <= 0:
            # Nothing comparable before. Only interesting if the volume is substantial.
            if count < minimum * 2:
                continue
            observed_ratio = float("inf")
        else:
            observed_ratio = count / expected
            if observed_ratio < ratio:
                continue

        signals.append(
            Signal(
                detector="volume_spike",
                severity="high" if observed_ratio >= ratio * 1.5 else "medium",
                title=(
                    f"{category.replace('_', ' ').title()} tickets up in the last "
                    f"{window_days} days"
                ),
                detail=(
                    f"{count} in the window against a trailing average of "
                    f"{expected:.1f} per comparable period."
                ),
                accounts=sorted(accounts[category]),
                tickets=sorted(recent_tickets[category])[:8],
                metrics={
                    "window_count": count,
                    "baseline_per_window": round(expected, 2),
                    "ratio": round(observed_ratio, 2) if expected > 0 else None,
                },
                recency_days=0.0,
            )
        )
    return signals


# --- 3. Emerging cluster ------------------------------------------------------------


def detect_clusters(principal: Principal, window_days: int = 7, minimum: int = 4) -> list[Signal]:
    """Group recent ticket subjects by shared vocabulary.

    Lexical rather than embedded, for the same reason retrieval is: it keeps the
    dependency tree small enough to deploy, and on subject lines of this length it
    finds the same groupings.
    """
    now = repo.snapshot_at()
    cutoff = now - timedelta(days=window_days)
    previous_cutoff = now - timedelta(days=window_days * 2)

    current: dict[str, list[dict]] = defaultdict(list)
    previous: Counter = Counter()

    for ticket in repo.search_tickets(principal, limit=100):
        created = repo.parse_dt(ticket.get("created_at"))
        if created is None:
            continue
        words = [
            w for w in WORD.findall((ticket.get("subject") or "").lower()) if w not in STOPWORDS
        ]
        if not words:
            continue
        key = " ".join(sorted(set(words))[:3])
        if created >= cutoff:
            current[key].append(ticket)
        elif created >= previous_cutoff:
            previous[key] += 1

    signals: list[Signal] = []
    for key, tickets in current.items():
        if len(tickets) < minimum:
            continue
        # "Emerging" means it was not there last window. A steady-state group is
        # normal operation, not a signal.
        if previous[key] >= len(tickets) * 0.6:
            continue
        accounts = sorted({t["account_id"] for t in tickets})
        signals.append(
            Signal(
                detector="cluster",
                severity="high" if len(accounts) > 1 else "medium",
                title=f"New cluster: {tickets[0].get('subject') or key}",
                detail=(
                    f"{len(tickets)} tickets sharing this shape in the last "
                    f"{window_days} days, against {previous[key]} in the window before."
                ),
                accounts=accounts,
                tickets=sorted(t["ticket_id"] for t in tickets)[:8],
                metrics={
                    "size": len(tickets),
                    "previous_window": previous[key],
                    "terms": key,
                },
                recency_days=min(_age_days(t.get("created_at")) for t in tickets),
            )
        )
    return signals


# --- 4. Multi-account issue ---------------------------------------------------------


def detect_multi_account_issues(principal: Principal) -> list[Signal]:
    """The same known issue hitting more than one account.

    One account with a problem is a support case. Two is a product problem, and it
    stops being something the support queue should absorb quietly.
    """
    by_issue: dict[str, list[dict]] = defaultdict(list)
    for ticket in repo.search_tickets(principal, limit=100):
        issue = (ticket.get("known_issue") or "").strip()
        if issue:
            by_issue[issue].append(ticket)

    signals: list[Signal] = []
    for issue, tickets in by_issue.items():
        accounts = sorted({t["account_id"] for t in tickets})
        if len(accounts) < 2:
            continue
        signals.append(
            Signal(
                detector="multi_account",
                severity="critical" if len(accounts) >= 3 else "high",
                title=f"{issue} is affecting {len(accounts)} accounts",
                detail=f"{len(tickets)} tickets across {', '.join(accounts)}.",
                accounts=accounts,
                tickets=sorted(t["ticket_id"] for t in tickets)[:8],
                metrics={"known_issue": issue, "ticket_count": len(tickets)},
                recency_days=min(_age_days(t.get("created_at")) for t in tickets),
            )
        )
    return signals


# --- 5. Order anomaly by lane -------------------------------------------------------


def detect_lane_anomalies(principal: Principal, deviation: float = 1.5) -> list[Signal]:
    """Cancellation and late-pickup rate per lane, against the fleet-wide rate.

    Compared against the other lanes rather than against a fixed threshold, so a
    seasonal wobble affecting everything does not light up the whole board.
    """
    orders = repo.list_orders(principal, limit=100)
    if not orders:
        return []

    stats: dict[str, dict] = defaultdict(
        lambda: {"total": 0, "late": 0, "cancelled": 0, "orders": [], "accounts": set()}
    )
    for order in orders:
        lane = order.get("lane") or "unknown"
        entry = stats[lane]
        entry["total"] += 1
        entry["accounts"].add(order["account_id"])

        if (order.get("status") or "").upper() == "CANCELLED":
            entry["cancelled"] += 1
            continue

        window_end = repo.parse_dt(order.get("pickup_window_end"))
        actual = repo.parse_dt(order.get("actual_pickup_at"))
        if window_end and actual and actual > window_end:
            entry["late"] += 1
            entry["orders"].append(order["order_id"])

    total_orders = sum(s["total"] for s in stats.values())
    total_late = sum(s["late"] for s in stats.values())
    fleet_rate = total_late / total_orders if total_orders else 0.0

    signals: list[Signal] = []
    for lane, entry in stats.items():
        if entry["total"] < 5 or fleet_rate <= 0:
            continue
        lane_rate = entry["late"] / entry["total"]
        if lane_rate < fleet_rate * deviation:
            continue
        signals.append(
            Signal(
                detector="lane_anomaly",
                severity="high" if lane_rate >= fleet_rate * 2 else "medium",
                title=f"{lane} lane running late at {lane_rate:.0%}",
                detail=(
                    f"{entry['late']} of {entry['total']} orders collected late, "
                    f"against {fleet_rate:.0%} across all lanes."
                ),
                accounts=sorted(entry["accounts"]),
                orders=sorted(entry["orders"])[:8],
                metrics={
                    "lane": lane,
                    "late": entry["late"],
                    "total": entry["total"],
                    "lane_rate": round(lane_rate, 3),
                    "fleet_rate": round(fleet_rate, 3),
                },
                recency_days=1.0,
            )
        )
    return signals


# --- 6. Data quality ----------------------------------------------------------------


def detect_data_quality(principal: Principal) -> list[Signal]:
    """Where a past resolution contradicts the policy that governs it.

    The plan calls this out specifically: a document/data mismatch is a signal, not
    something to reconcile silently. A resolution citing an SLA no policy version
    specifies is how a wrong number becomes precedent.
    """
    if not principal.is_staff:
        return []

    tickets = repo.search_tickets(principal, limit=100)
    resolutions = repo.find_precedent(principal, [t["ticket_id"] for t in tickets], limit=50)

    signals: list[Signal] = []
    for resolution in resolutions:
        note = (resolution.get("reliability_note") or "").lower()
        if not note or note == "correct.":
            continue
        wrong = any(word in note for word in ("no basis", "mismatch", "deprecated", "incorrect"))
        if not wrong:
            continue
        signals.append(
            Signal(
                detector="data_quality",
                severity="medium",
                title=f"{resolution['resolution_id']} contradicts the governing policy",
                detail=resolution.get("reliability_note") or "",
                accounts=[resolution["account_id"]] if resolution.get("account_id") else [],
                tickets=[resolution["ticket_id"]] if resolution.get("ticket_id") else [],
                metrics={
                    "cited_policy": resolution.get("cited_policy"),
                    "credit_applied_pct": resolution.get("credit_applied_pct"),
                },
                recency_days=_age_days(resolution.get("resolved_at")),
            )
        )
    return signals


DETECTORS = {
    "sla": detect_sla,
    "volume_spike": detect_volume_spike,
    "cluster": detect_clusters,
    "multi_account": detect_multi_account_issues,
    "lane_anomaly": detect_lane_anomalies,
    "data_quality": detect_data_quality,
}


def scan(principal: Principal, only: list[str] | None = None) -> list[Signal]:
    """Run every detector and rank the results.

    Ranked by severity x accounts affected x recency. The ordering is arithmetic; the
    model is never asked which signal matters more.
    """
    # Enforced here rather than only at the route, so the radar cannot be reached by
    # any other caller that forgets to check.
    decision = authorize_capability(principal, "scan_signals")
    if decision.effect is not Effect.ALLOW:
        raise PermissionError(decision.reason)

    signals: list[Signal] = []
    for name, detector in DETECTORS.items():
        if only and name not in only:
            continue
        signals.extend(detector(principal))
    return sorted(signals, key=lambda s: s.rank, reverse=True)

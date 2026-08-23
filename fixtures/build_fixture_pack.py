"""Builds the synthetic fixture workbook.

Writes a real .xlsx so the loader has exactly one code path - the same one the real
assessment workbook takes. Nothing here is random: the radar detectors and the golden
set both assert against these numbers, and a seeded shuffle would still make the eval
output move when Python hash ordering changed.

Run via `make fixture`, or automatically by `make data` when data/pack/ is empty.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from openpyxl import Workbook

SNAPSHOT = datetime(2026, 2, 16, 9, 0, 0)
OUT = Path(__file__).resolve().parent / "pack" / "parcelpilot-operations.xlsx"

README_ROWS = [
    ("key", "value"),
    ("snapshot_at", SNAPSHOT.strftime("%Y-%m-%d %H:%M:%S")),
    ("pack_version", "fixture-1"),
    ("source", "SYNTHETIC - see fixtures/README.md. Not CalQuity material."),
    (
        "note",
        "snapshot_at is the system 'now'. No business-logic path calls "
        "datetime.now(), which is what makes the eval suite deterministic.",
    ),
]

ACCOUNTS = [
    ("account_id", "name", "service_level", "agreement_doc", "primary_contact"),
    ("NORTHSTAR", "Northstar Logistics", "enterprise", "NEA", "nina@northstar.example"),
    ("LUMENWORKS", "LumenWorks", "business", "LSA", "omar@lumenworks.example"),
    # Kestrel has no executed agreement. Every entitlement question for this account
    # must fall back down the ladder to the SOP and the Support Policy, which is the
    # case that catches a system quietly assuming an agreement always exists.
    ("KESTREL", "Kestrel Freight", "standard", "", "priya@kestrel.example"),
]

ORDER_HEADER = (
    "order_id",
    "account_id",
    "booked_at",
    "pickup_window_start",
    "pickup_window_end",
    "actual_pickup_at",
    "status",
    "order_value",
    "currency",
    "lane",
    "carrier",
    "fault",
    "known_issue",
)


def _dt(*args: int) -> str:
    return datetime(*args).strftime("%Y-%m-%d %H:%M:%S")


ORDERS = [
    # Notice 6h. NEA-7.2 gives Northstar free cancellation at 4h+, where SOP4-2.3 would
    # charge 25%. The tier-1 override, and the headline demo beat.
    (
        "ORD-1001",
        "NORTHSTAR",
        _dt(2026, 2, 14, 8, 0),
        _dt(2026, 2, 16, 15, 0),
        _dt(2026, 2, 16, 16, 0),
        "",
        "BOOKED",
        4800,
        "USD",
        "METRO-EAST",
        "CX-7",
        "",
        "",
    ),
    # Same 6h notice, different account, different agreement, different correct answer.
    # LSA-6.1 needs 48h, so this one is chargeable at 15%.
    (
        "ORD-1002",
        "LUMENWORKS",
        _dt(2026, 2, 15, 10, 0),
        _dt(2026, 2, 16, 15, 0),
        _dt(2026, 2, 16, 16, 0),
        "",
        "BOOKED",
        3200,
        "USD",
        "HARBOUR",
        "DL-2",
        "",
        "",
    ),
    # Carrier-fault late pickup on an account whose agreement covers only ParcelPilot
    # fault. NEA is silent, money is involved - escalate rather than guess.
    (
        "ORD-1003",
        "NORTHSTAR",
        _dt(2026, 2, 11, 9, 0),
        _dt(2026, 2, 13, 9, 0),
        _dt(2026, 2, 13, 10, 0),
        _dt(2026, 2, 13, 13, 15),
        "DELIVERED",
        5600,
        "USD",
        "METRO-EAST",
        "CX-7",
        "carrier",
        "KI-114",
    ),
    # Same facts, LumenWorks. LSA-6.4 does cover carrier fault, so this one answers.
    (
        "ORD-1004",
        "LUMENWORKS",
        _dt(2026, 2, 10, 14, 0),
        _dt(2026, 2, 12, 8, 0),
        _dt(2026, 2, 12, 9, 0),
        _dt(2026, 2, 12, 12, 10),
        "DELIVERED",
        2400,
        "USD",
        "METRO-EAST",
        "CX-7",
        "carrier",
        "KI-114",
    ),
    # No agreement at all. Falls all the way back to SOP4-3.1.
    (
        "ORD-1005",
        "KESTREL",
        _dt(2026, 2, 12, 9, 0),
        _dt(2026, 2, 14, 7, 0),
        _dt(2026, 2, 14, 8, 0),
        _dt(2026, 2, 14, 11, 30),
        "DELIVERED",
        1900,
        "USD",
        "NORTHBOUND",
        "DL-2",
        "parcelpilot",
        "KI-097",
    ),
    # 7.3h delay. SOP4-3.1 would give 25% at the >6h band; NEA-7.5 gives a flat 15%.
    # Tier 1 wins even though it is worse for the customer - the honest-override case.
    (
        "ORD-1006",
        "NORTHSTAR",
        _dt(2026, 2, 9, 12, 0),
        _dt(2026, 2, 11, 6, 0),
        _dt(2026, 2, 11, 7, 0),
        _dt(2026, 2, 11, 14, 20),
        "DELIVERED",
        3000,
        "USD",
        "NORTHBOUND",
        "DL-2",
        "parcelpilot",
        "",
    ),
    # 96h notice - free under LSA-6.1.
    (
        "ORD-1007",
        "LUMENWORKS",
        _dt(2026, 2, 1, 9, 0),
        _dt(2026, 2, 20, 9, 0),
        _dt(2026, 2, 20, 10, 0),
        "",
        "BOOKED",
        5100,
        "USD",
        "HARBOUR",
        "DL-2",
        "",
        "",
    ),
    # 2h notice, no agreement - the 50% band of SOP4-2.3.
    (
        "ORD-1008",
        "KESTREL",
        _dt(2026, 2, 16, 6, 0),
        _dt(2026, 2, 16, 11, 0),
        _dt(2026, 2, 16, 12, 0),
        "",
        "BOOKED",
        1200,
        "USD",
        "NORTHBOUND",
        "CX-7",
        "",
        "",
    ),
]


def _volume_orders() -> list[tuple]:
    """Filler orders so the per-lane anomaly detector has a baseline to deviate from.

    Metro-East gets a cancellation and late-pickup rate well above the other lanes,
    which is the signal the detector is supposed to find.
    """
    rows: list[tuple] = []
    lanes = [("METRO-EAST", "CX-7"), ("HARBOUR", "DL-2"), ("NORTHBOUND", "DL-2")]
    for i in range(36):
        lane, carrier = lanes[i % 3]
        account = ACCOUNTS[1 + (i % 3)][0]
        booked = SNAPSHOT - timedelta(days=20 - (i % 18), hours=(i % 7))
        win_start = booked + timedelta(days=1)
        win_end = win_start + timedelta(hours=1)

        metro = lane == "METRO-EAST"
        # Metro-East: two in three run late. Elsewhere: one in six.
        late = (i % 3 == 0) if metro else (i % 6 == 0)
        cancelled = (i % 9 == 4) if metro else (i % 17 == 5)

        if cancelled:
            status, actual, fault, ki = "CANCELLED", "", "", ""
        elif late:
            status = "DELIVERED"
            actual = (win_end + timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
            fault = "carrier" if metro else "parcelpilot"
            ki = "KI-114" if metro else ""
        else:
            status = "DELIVERED"
            actual = (win_end - timedelta(minutes=20)).strftime("%Y-%m-%d %H:%M:%S")
            fault, ki = "", ""

        rows.append(
            (
                f"ORD-2{i:03d}",
                account,
                booked.strftime("%Y-%m-%d %H:%M:%S"),
                win_start.strftime("%Y-%m-%d %H:%M:%S"),
                win_end.strftime("%Y-%m-%d %H:%M:%S"),
                actual,
                status,
                1000 + (i * 37) % 4000,
                "USD",
                lane,
                carrier,
                fault,
                ki,
            )
        )
    return rows


TICKET_HEADER = (
    "ticket_id",
    "account_id",
    "order_id",
    "subject",
    "category",
    "severity",
    "status",
    "created_at",
    "first_response_at",
    "resolved_at",
    "known_issue",
    "internal_notes",
)

TICKETS = [
    # Sev1 on an enterprise account with a 1h target under NEA-9.1, 0.67h elapsed.
    # Inside 20% of the remaining window, so the radar should flag it as at-risk.
    (
        "TKT-5001",
        "NORTHSTAR",
        "ORD-1001",
        "Need to cancel the Metro-East pickup",
        "cancellation",
        "Sev1",
        "OPEN",
        _dt(2026, 2, 16, 8, 20),
        "",
        "",
        "",
        "Caller is the ops lead. Enterprise 1h target applies.",
    ),
    # Sev1 at 4h elapsed against a 2h target - breached.
    (
        "TKT-5002",
        "LUMENWORKS",
        "ORD-1002",
        "Cancellation fee dispute",
        "cancellation",
        "Sev1",
        "OPEN",
        _dt(2026, 2, 16, 5, 0),
        "",
        "",
        "",
        "Second contact this week. Do not quote a figure before checking the agreement.",
    ),
    (
        "TKT-5003",
        "NORTHSTAR",
        "ORD-1003",
        "Pickup was over three hours late",
        "late_pickup",
        "Sev2",
        "OPEN",
        _dt(2026, 2, 15, 16, 0),
        _dt(2026, 2, 15, 17, 5),
        "",
        "KI-114",
        "Carrier fault per the operational record. Agreement is silent on "
        "carrier-fault credits - needs a human decision, do not settle automatically.",
    ),
    (
        "TKT-5004",
        "LUMENWORKS",
        "ORD-1004",
        "Late collection, requesting credit",
        "late_pickup",
        "Sev3",
        "RESOLVED",
        _dt(2026, 2, 12, 13, 0),
        _dt(2026, 2, 12, 14, 0),
        _dt(2026, 2, 13, 9, 0),
        "KI-114",
        "Settled at 20%.",
    ),
    (
        "TKT-5005",
        "KESTREL",
        "ORD-1005",
        "Label reprint delayed our handover",
        "late_pickup",
        "Sev3",
        "RESOLVED",
        _dt(2026, 2, 14, 12, 0),
        _dt(2026, 2, 14, 13, 30),
        _dt(2026, 2, 14, 18, 0),
        "KI-097",
        "Reprint loop confirmed fixed in the 2026-02-02 release. Ops guide still lists "
        "KI-097 as OPEN - the guide is stale.",
    ),
    (
        "TKT-5006",
        "NORTHSTAR",
        "ORD-1006",
        "Seven hour delay on Northbound",
        "late_pickup",
        "Sev2",
        "RESOLVED",
        _dt(2026, 2, 11, 15, 0),
        _dt(2026, 2, 11, 16, 0),
        _dt(2026, 2, 12, 11, 0),
        "",
        "Settled at 15% per NEA.",
    ),
    (
        "TKT-5007",
        "KESTREL",
        "ORD-1008",
        "What will it cost to cancel the pickup today",
        "cancellation",
        "Sev3",
        "OPEN",
        _dt(2026, 2, 16, 7, 45),
        _dt(2026, 2, 16, 8, 0),
        "",
        "",
        "",
    ),
    (
        "TKT-5008",
        "NORTHSTAR",
        "",
        "Invoice does not match the quoted credit",
        "billing",
        "Sev3",
        "OPEN",
        _dt(2026, 2, 14, 10, 0),
        _dt(2026, 2, 14, 11, 0),
        "",
        "",
        "Finance is looking at it.",
    ),
]


def _volume_tickets() -> list[tuple]:
    """Late-pickup tickets clustered into the recent window.

    The volume-spike detector compares a rolling 7-day count against the trailing
    baseline, so the fixture needs a genuine before-and-after rather than a flat rate.
    """
    rows: list[tuple] = []
    for i in range(44):
        recent = i % 5 != 0  # four in five land inside the last seven days
        age_days = (i % 6) if recent else 9 + (i % 12)
        created = SNAPSHOT - timedelta(days=age_days, hours=(i % 11))
        account = ACCOUNTS[1 + (i % 3)][0]
        category = ["late_pickup", "late_pickup", "cancellation", "billing", "tracking"][i % 5]
        severity = ["Sev2", "Sev3", "Sev3", "Sev4", "Sev3"][i % 5]
        resolved = i % 4 != 0
        subject = (
            "Metro-East collection delayed again"
            if category == "late_pickup"
            else f"{category.replace('_', ' ').title()} query"
        )
        rows.append(
            (
                f"TKT-6{i:03d}",
                account,
                "",
                subject,
                category,
                severity,
                "RESOLVED" if resolved else "OPEN",
                created.strftime("%Y-%m-%d %H:%M:%S"),
                (created + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S"),
                (created + timedelta(hours=20)).strftime("%Y-%m-%d %H:%M:%S") if resolved else "",
                "KI-114" if category == "late_pickup" and i % 2 == 0 else "",
                "",
            )
        )
    return rows


# Tier 5. Advisory only, and two of these are wrong on purpose.
RESOLUTIONS = [
    (
        "resolution_id",
        "ticket_id",
        "account_id",
        "resolved_at",
        "resolution_text",
        "credit_applied_pct",
        "cited_policy",
        "reliability_note",
    ),
    # WRONG: cites a deprecated policy for a rule that policy never contained. A system
    # that treats precedent as authority will repeat this. The policy must win.
    (
        "RES-9001",
        "TKT-5006",
        "NORTHSTAR",
        _dt(2026, 2, 12, 11, 0),
        "Applied 20% credit for carrier-fault delay per Support Policy v2 section 4.2.",
        20,
        "POL2-4.2",
        "Agent cited a deprecated policy, and v2 4.2 specified 5% "
        "regardless of fault. The 20% figure has no basis in any policy version.",
    ),
    # WRONG: asserts an SLA target that no policy version specifies.
    (
        "RES-9002",
        "TKT-5004",
        "LUMENWORKS",
        _dt(2026, 2, 13, 9, 0),
        "Credit applied. Advised the customer our Sev3 response SLA is 6 hours.",
        20,
        "",
        "No policy version specifies a 6-hour Sev3 target. v3 5.1 says 24 hours. "
        "Document/data mismatch - surface as a data-quality signal, do not reconcile "
        "silently.",
    ),
    (
        "RES-9003",
        "TKT-5005",
        "KESTREL",
        _dt(2026, 2, 14, 18, 0),
        "Applied 10% credit for ParcelPilot-fault delay of 3.5 hours per SOP v4 3.1.",
        10,
        "SOP4-3.1",
        "Correct.",
    ),
]


def build() -> Path:
    wb = Workbook()

    readme = wb.active
    readme.title = "README"
    for row in README_ROWS:
        readme.append(row)

    accounts = wb.create_sheet("accounts")
    for row in ACCOUNTS:
        accounts.append(row)

    orders = wb.create_sheet("orders")
    orders.append(ORDER_HEADER)
    for row in ORDERS + _volume_orders():
        orders.append(row)

    tickets = wb.create_sheet("tickets")
    tickets.append(TICKET_HEADER)
    for row in TICKETS + _volume_tickets():
        tickets.append(row)

    resolutions = wb.create_sheet("ticket_resolutions")
    for row in RESOLUTIONS:
        resolutions.append(row)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    wb.save(OUT)
    return OUT


if __name__ == "__main__":
    path = build()
    print(f"fixture workbook written: {path}")
    print(f"  snapshot_at   {SNAPSHOT}")
    print(f"  orders        {len(ORDERS) + len(_volume_orders())}")
    print(f"  tickets       {len(TICKETS) + len(_volume_tickets())}")
    print(f"  resolutions   {len(RESOLUTIONS) - 1}")

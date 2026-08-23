# Product Ops Guide & Known Issues
Version: 2026-01
Effective: 2026-01-12
Status: CURRENT
Visibility: INTERNAL

## 1. How to use this guide
This guide explains operational causes and records fault attribution for known issues. It
is not an entitlement source. Nothing is owed to a customer because this guide says so;
what is owed comes from the agreement, the SOP and the Support Policy, in that order.

## 2. Fault attribution
Fault for a late pickup is recorded on the order at the time of the exception. Carrier
fault covers vehicle, driver and depot failures on the carrier's side. ParcelPilot fault
covers dispatch, routing and platform failures. Where the operational record and a
customer's account differ, the operational record stands.

Clause: POG-2

## 3. Known issue KI-114 — Metro-East lane carrier delays
Carrier CX-7 on the Metro-East lane has shown repeated collection delays of 2–4 hours
since 2026-01-05. Root cause is depot handover at the carrier's Metro-East facility.
Fault: carrier. Status: OPEN.

Clause: POG-3

## 4. Known issue KI-097 — Label reprint loop
Orders re-labelled twice within an hour could enter a reprint loop, delaying handover.
Fault: ParcelPilot. Status: OPEN.

Clause: POG-4

## 5. Known issue KI-121 — Weekend pickup window drift
Scheduled pickup windows on Saturdays could drift by up to 45 minutes. Fault:
ParcelPilot. Status: MITIGATED 2026-01-28.

Clause: POG-5

# Release plan and backlog

The gates are those of [the integration specification](../INTEGRATION_SPEC.md) §16. Work follows its §17
order: domain gaps, then delivery, then AI and the two smaller services, then journeys and the Control
Tower, then design, security, evaluation, deployment and documents. Each work package ends with
`make lint`, `make test` (and `make e2e` for screens), a row in [VALIDATION_REPORT.md](VALIDATION_REPORT.md)
and updated status files.

## Gates

| Gate | State | Blocking items |
|---|---|---|
| G0 baseline and matrix | done 24 Dec | — |
| G1 TextileFlow paths with approvals; real AI verified | done in part 24 Dec | Order, stock, procurement, finance and schedule paths work with approvals; the AI paths ran with the local model (`make e2e-ai` 3 passed on 25 Dec, evaluations). Missing: catalogue import (TF-03), RAG over uploaded documents (TF-31), more bounded workflows (TF-33) |
| G2 VisionQC inference, review, edge buffering, evaluation | done in part 24 Dec | Real inference, review, replay client with an offline queue, evaluation. Real dataset blocked on licence consent (VQ-02); the edge client sends over HTTP, not MQTT |
| G3 FactoryTrack tracking, simulation, AGV comparison | done in part 24 Dec | Tracking, lineage, transport tasks, simulation with three dispatch rules; nothing actuated. Missing: QR labels (FT-03), product passport (FT-08) |
| G4 Journeys A–G on real services and durable messaging | done in part 24 Dec | `make journeys` 7 of 7; each journey lists the steps the platform cannot do |
| G5 Control Tower | done 24 Dec | — (no notifications; see KNOWN_LIMITATIONS) |
| G6 Design system and screenshots | done 24 Dec | — (light mode only; no screen-reader pass) |
| G7 Security and privacy | done in part 24 Dec | Dependency advisories need the owner's permission to send the dependency list out |
| G8 Quantitative evaluations | done 25 Dec | — ([summary](EVALUATIONS.md), with what was not measured) |
| G9 Deployment | done in part 25 Dec | Fresh local setup, outage, restart, persistence and restore recorded (validation report, WP19). Blocked: Compose (no Docker here) and remote CI (needs a push, which needs permission) |
| G10 Documents and demo | done in part 25 Dec | Documents rewritten and links checked; the second review's P2 findings fixed, its five P3 and the first review's open findings listed in [AUDIT_REPORT.md](../AUDIT_REPORT.md) |

## Work packages, in order

| WP | Content | Gate | Depends on |
|---|---|---|---|
| WP1 | Quarantine disposition in TextileFlow (release, supplier return, write-off), two people; supplier returns; fix rework-then-cancel (audit P2-2, P2-3) | G1 | — |
| WP2 | Goods receipt registration posting to the ledger, with quality inspection hold for received fabric | G1 | WP1 |
| WP3 | Procurement: shortages with incoming supplier orders and safety stock; weighted supplier ranking; requisition drafts with approval | G1 | WP2 |
| WP4 | Production scheduling with OR-Tools, FIFO and EDD baselines, infeasibility report, approval and release | G1 | — |
| WP5 | Copilot with typed tools across the three services; provenance; refusal; write proposals only as approval requests | G1, G5 | WP3, WP4 |
| WP6 | FactoryTrack movement observations posted once to TextileFlow's ledger; posting status shown in FactoryTrack | G3, G4 | WP2 |
| WP7 | VisionQC rejection posts quarantine to TextileFlow's ledger once; affected orders | G4 | WP1, WP6 |
| WP8 | Dead letters: table, reason, replay by an authorised person; backlog, age, lag metrics; jitter | G4 | — |
| WP9 | MQTT broker (pure-Python, inside `.venv`) and FactoryTrack device ingestion over MQTT; VisionQC edge publishing | G2, G3 | WP8 |
| WP10 | Transport tasks and virtual fleet records with the task state machine; manual and optimised dispatch in the simulation | G3 | — |
| WP11 | VisionQC: heartbeat, reinspection, PR-AUC and robustness sweep | G2 | — |
| WP12 | Genealogy: split, merge, consume, produce with conservation checks | G3 | WP6 |
| WP13 | Reconciliation report across services | G4 | WP6, WP7 |
| WP14 | Journeys A–G as automated tests with trace ids; crash and duplicate tests | G4 | WP1–WP13 |
| WP15 | Control Tower: overview KPIs with provenance, timeline, alert inbox, health page, unified approvals | G5 | WP8, WP13 |
| WP16 | Design tokens of §7, shared components, screenshot matrix, axe checks | G6 | WP15 |
| WP17 | Threat model, second-tenant isolation tests, secret scan, licences, headers, production-mode refusal of defaults | G7 | — |
| WP18 | Evaluations: extraction on unseen layouts, RAG, agents, ML, vision, logistics, API latency | G8 | WP4, WP5 |
| WP19 | Compose for all services (syntax only here), runbook, README, user guides, case study, pilot plan, ROI, learning guide, portfolio | G9, G10 | all |

## Backlog of known defects

| ID | Severity | Item | Source |
|---|---|---|---|
| B-1 | P2 | Rework then cancel keeps finished goods | AUDIT_REPORT P2-2 |
| B-2 | P2 | One warehouse operator can move stock out of quarantine | AUDIT_REPORT P2-3 |
| B-3 | P2 | A rejection of an unknown batch holds nothing and alerts no one | AUDIT_REPORT P2-5 |
| B-4 | P2 | One person releases a hold; the quality manual asks for two | AUDIT_REPORT P2-7 |
| B-5 | P2 | No alert or screen for dead events | AUDIT_REPORT P2-4 |
| B-6 | P3 | Seven minor findings | AUDIT_REPORT |

## Owner decisions needed (not blocking other work)

1. Whether to download AITEX or MVTec AD after reading their licences (VQ-02). Until then VisionQC is evaluated on generated images only.
2. Whether to push `dev` (needed for a remote CI run, G9) and how `main` should relate to it.
3. Whether to install Docker (needed to validate Compose, G9).

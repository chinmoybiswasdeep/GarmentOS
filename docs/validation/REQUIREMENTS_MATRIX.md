# Requirements matrix

Baseline taken on 24 December 2026 at commit `7a67fa7` (branch `dev`), before any work under the
integration specification ([INTEGRATION_SPEC.md](../INTEGRATION_SPEC.md), "I" below). It also covers the
original specification ([MASTER_SPEC.md](../MASTER_SPEC.md), "M" below). Update a row when its evidence
changes; keep the reason for each status in the row.

**Status.** *verified*: implemented and covered by a test or measured run that passed on the date of the
row. *partial*: some of the behaviour exists; the gap is stated. *missing*: not built. *blocked*: cannot be
done on this machine or without the owner (reason given). *n/a*: does not apply, with the reason.

**Priority.** *R*: needed for a release gate (I §16). *H*: high value, not gate-critical. *L*: later.

Routes and screens are listed in [INVENTORY.md](INVENTORY.md), generated from the code.

## Differences between the two specifications

| Topic | Master spec | Integration spec | Decision |
|---|---|---|---|
| Owner of the stock ledger | FactoryTrack owns physical movements and the derived ledger (M §4, §9.1) | TextileFlow keeps the authoritative ledger; FactoryTrack publishes movement observations that TextileFlow validates and posts once (I §2) | Follow I §2: TextileFlow's `services/stock.py` stays the only ledger writer. Recorded in DECISIONS |
| Control Tower | Unified navigation within the apps (M §11) | One shell, owning no operational records; read APIs or rebuildable projections (I §6) | The TextileFlow web app is already the single shell for all three services; it becomes the Control Tower shell, with a read-only aggregation service |
| Commits | Small Git commits (M §2) | No automatic commits or pushes unless requested (I §0) | Follow I §0 (the newer request) |
| Palette | "restrained" (M §11) | Exact tokens (I §7) | Follow I §7 |
| Journeys | Scenarios A to D (M §10) | Journeys A to G (I §5) | Follow I §5; it contains M's four |

## TextileFlow

| ID | Source | Requirement | Implementation | Evidence | Status | Pri |
|---|---|---|---|---|---|---|
| TF-01 | M5.1, I3.1 | Buyer, product, SKU, BOM, quotation CRUD with roles and constraints | `services/catalogue.py`, `api/catalogue.py`, Catalogue and Suppliers pages | `tests/test_catalogue.py`, `e2e/catalogue.spec.ts` | verified | R |
| TF-02 | I3.1 | Pagination on lists | `api/*` (`Paged`) | `tests/test_api.py` | verified | R |
| TF-03 | I3.1 | Imports of catalogue records (CSV) | none | none | missing | H |
| TF-04 | M5.1, I3.1 | Version history and optimistic version checks on catalogue records | orders have versions; catalogue is last-write-wins (KNOWN_LIMITATIONS) | none | partial | H |
| TF-05 | M5.1 | Order state machine DRAFT → COMPLETED with cancellation and rework, audited with reason | `services/orders.py` (`act`, `_move`) | `tests/test_orders.py`, `e2e/order-flow.spec.ts` | verified | R |
| TF-06 | M5.1, I3.1 | Order amendments with version history; concurrent update protection | `services/orders.py` (`amend`, `expected_version`) | `tests/test_orders.py` | verified | R |
| TF-07 | I3.1 | Rework then cancel keeps finished goods (audit P2-2) | `services/orders.py` `_cancel` refuses once pieces exist | `tests/test_orders.py::test_an_order_with_finished_pieces_cannot_be_cancelled` | verified 24 Dec | R |
| TF-08 | M5.2, I3.1 | Document upload with size, type and magic-byte checks; hash deduplication | `services/documents.py`, `docintel/reader.py` | `tests/test_documents.py` | verified | R |
| TF-09 | M5.2, I3.1 | Text, table and OCR extraction; page and field evidence; corrections; review before records | `docintel/extract.py`, Document page | `tests/test_documents.py`, `evaluations/textileflow/extraction.md` | verified | R |
| TF-10 | I3.1 | Encrypted or broken files handled | `docintel/reader.py` | `tests/test_documents.py` | verified | R |
| TF-11 | I3.1 | Second-person approval of an extracted order | `services/approvals.py` (requester may not approve) | `tests/test_orders.py`, `e2e/order-flow.spec.ts` | verified | R |
| TF-12 | M5.2, I3.1 | Optional LLM or vision-language extraction, schema-validated, beside the deterministic baseline | `scripts/evaluation/evaluate_extraction_unseen.py` only: the local model's JSON is parsed and compared with the rules and a rules-then-model hybrid | [extraction_unseen.md](../../evaluations/textileflow/extraction_unseen.md) | partial: evaluation only, not in the application; JSON parsed, not validated against a schema | H |
| TF-13 | I3.1 | Document prompt-injection defence | screening at indexing in `services/knowledge.py`; extraction is deterministic | `tests/test_knowledge.py` | partial (no LLM extraction to defend) | R |
| TF-14 | M5.3, I3.1 | Shortages from BOM, stock, reservations, incoming orders, safety stock | `services/metrics.py` SHORTAGE_SQL: demand + safety stock − (on hand − reserved) − still-due quantity on open supplier orders | `tests/test_procurement.py::test_a_receipt_lowers_incoming` and shortage tests | verified 24 Dec | R |
| TF-15 | M5.3, I3.1 | Supplier ranking with adjustable weights | `services/procurement.py` `rank()`: price (USD at stored FX, MOQ applied), lead time, acceptance and on-time history, normalised weights; expired quotations and missing FX excluded with a reason | `tests/test_procurement.py` (method, weights, exclusions), `e2e/procurement.spec.ts` | verified 24 Dec | R |
| TF-16 | M5.3, I3.1 | Purchase requisitions and their approval; no external sending | `propose()`/`_approved`: requisition with the ranking kept, reason required off the first rank, second person with `procurement.approve`; an internal supplier order is recorded and `sent_to_supplier` is always false | `tests/test_procurement.py`, `e2e/procurement.spec.ts` | verified 24 Dec | R |
| TF-17 | M5.3, I3.1 | Goods receipt registration and supplier returns | receipt into quarantine; inspection by a different person splits accepted to RAW; returns through quarantine disposition (TF-24) | `tests/test_procurement.py` (receipt, same person refused, bad split), `e2e/procurement.spec.ts` | verified 24 Dec | R |
| TF-18 | M5.5, I3.1 | Three-way matching: tolerances, partial delivery, duplicate, missing receipt, currency, re-billing | `services/matching.py` (rules v3), Finance page | `tests/test_matching.py`, `evaluations/textileflow/matching.md` | verified | R |
| TF-19 | I3.1 | Finance review workflow of discrepancies | `api/finance.py` review | `tests/test_finance.py`, `e2e/finance.spec.ts` | verified | R |
| TF-20 | M5.5, I3.1 | Projected margin separate from recorded cost | `services/orders.py` `profitability` | `tests/test_orders.py` | verified | R |
| TF-21 | I3.1 | Append-only ledger, idempotent keys, locking, no negative stock | `services/stock.py`, `services/inventory.py` | `tests/test_inventory.py` | verified | R |
| TF-22 | I3.1 | Reservations and their release | `services/orders.py` `_reserve`, `release_reservations` | `tests/test_orders.py` | verified | R |
| TF-23 | I3.1 | Counts and approved adjustments | `services/inventory.py`, `services/stock_approvals.py` | `tests/test_inventory.py` | verified | R |
| TF-24 | I3.1 | Quarantined stock unavailable until authorised disposition (release, return, write-off), two people | `services/quarantine.py`: release, supplier return, write-off, each approved by a second person with `quarantine.decide`; Inventory page "Quarantine decisions" | `tests/test_inventory.py` (6 tests), `e2e/quarantine.spec.ts` | verified 24 Dec | R |
| TF-25 | I3.1 | Concurrency tests: simultaneous withdrawals and reservations | row locks in `services/inventory.py` | `tests/test_inventory.py::test_concurrent_withdrawals_cannot_overdraw` (6 threads); reservations not raced | partial | R |
| TF-26 | M5.4, I3.1 | Production model: lines, shifts, capability, precedence, changeovers, downtime | `planning/scheduler.py`: cut → sew → finish precedence, line capability (`production_line.capabilities`, migration 0010), changeover per order, downtime windows, cutting and finishing capacity, 8 h days without Fridays; efficiency measured from production records. One shift only; cutting and finishing rates are assumptions shown on the plan | `tests/test_scheduler.py` (10), `tests/test_planning.py` (8) | verified 24 Dec (one shift) | R |
| TF-27 | M5.4, I3.1 | OR-Tools schedule, FIFO and EDD baselines, infeasibility, approval before release | CP-SAT (seeded, one worker, EDD as starting hint) with FIFO and EDD stored side by side; constraint checker on every plan; hard due dates report infeasibility; approval by `plan.approve`; release refuses if any order changed (`stale_plan`) and emits `production.order.released` per order | `tests/test_planning.py`, `e2e/planning.spec.ts` | verified 24 Dec | R |
| TF-28 | M7, I3.1 | Demand forecast and delay risk with baselines and time splits | `scripts/evaluation/evaluate_forecast.py` | [forecast.md](../../evaluations/textileflow/forecast.md): time split at 2026-03-01, three seeds, bootstrap intervals | partial: evaluation only, not in the application (the delay model showed no advantage over a one-line rule) | H |
| TF-29 | M7 | Inventory anomaly baseline | none | none | missing | L |
| TF-30 | M6, I3.1 | RAG: versioned chunks, pgvector, permission filter before retrieval, citations, abstention | `services/knowledge.py`, `services/answers.py` | `tests/test_knowledge.py`, `tests/test_answers.py`, `evaluations/textileflow/retrieval.md`, `answers.md` | verified (handbook only) | R |
| TF-31 | I3.1 | RAG over uploaded documents; changed and deleted documents; stale embeddings | handbook only | none | partial | H |
| TF-32 | M6, I3.1 | Copilot with typed tools across domains; provenance; no free SQL | `services/copilot_tools.py`: 8 typed read-only tools (order status with delay reasons, late orders, material position, quarantine, supplier performance, invoice matching, production plan, inspections), each with a permission, sources (owner, link, age of copies) and caveats; no SQL from text, no writes, no shell. `services/copilot.py`: model chooses at most 3 tools; answer must cite results and use only their numbers, else withheld. Page "Ask the records"; tools run without a model | `tests/test_copilot.py` (13, scripted model for the checks), `e2e/copilot.spec.ts`, `e2e/ai-full.spec.ts` (real model), `evaluations/textileflow/copilot.md` (12 questions, real model) | verified 24 Dec (no simulation tool; write drafts not offered) | R |
| TF-33 | M6, I3.1 | Bounded workflows: purchase order, procurement, invoice, schedule explanation | dispute-draft workflow only (`services/finance_agent.py`) | `tests/test_finance_agent.py`, `evaluations/textileflow/agent.md` | partial | R |
| TF-34 | M6, I3.1 | Approval bound to the exact draft version; stale approval refused | `services/approvals.py`, agent text hash | `tests/test_finance_agent.py`, `tests/test_orders.py` | verified | R |
| TF-35 | M6, I3.1 | AI trace: model, tools, latency, tokens; trace screen | `ai/trace.py`, AI runs page | `tests/test_finance_agent.py`, `e2e/ai.spec.ts` | verified | R |
| TF-36 | I3.1 | Missing provider gives an actionable error, no stand-in answer | `ai/provider.py` (`ai_off`) | `tests/test_answers.py` | verified | R |
| TF-37 | M6 | Real model in FULL_AI mode | local Qwen3-4B via `make llm`; runs now record the pinned weights' name, not the server alias | `make e2e-ai` 3 passed (24 Dec), copilot evaluation (24 Dec) | verified 24 Dec | R |

## VisionQC

| ID | Source | Requirement | Implementation | Evidence | Status | Pri |
|---|---|---|---|---|---|---|
| VQ-01 | M8.2, I3.2 | One acquisition interface: upload, directory, video replay, USB camera | upload and directory replay (`replay.py`); no video or camera | `tests/test_replay.py` | partial | R |
| VQ-02 | M8.1, I3.2 | Real textile data (AITEX, MVTec) with licence and manifest | licences not checked; synthetic only | none | blocked (licence check and download need the owner's consent) | R |
| VQ-03 | M8.1, I3.2 | Anomaly model and simple baseline with real fitting and inference | `vision/patchcore.py`, baseline | `tests/test_vision.py`, `evaluations/visionqc/vision.md` | verified (synthetic data) | R |
| VQ-04 | I3.2 | Score, map, model version, threshold, latency on every inspection | `services.py`, `vision/inspector.py` | `tests/test_api.py` | verified | R |
| VQ-05 | M8.3, I3.2 | Prediction separate from disposition; review by another person; reason codes | `services.py` | `tests/test_api.py`, `e2e/quality.spec.ts` | verified | R |
| VQ-06 | I3.2 | Reinspection and authorised release of a quarantined batch | `REINSPECT` disposition; a new inspection names the one it repeats (`reinspection_of`, VisionQC migration 0003) and inherits its batch and order; the first stays unchanged; release stays in FactoryTrack and no reinspection releases a hold | `apps/visionqc/tests/test_reinspection_health_models.py`, `apps/factorytrack/tests/test_events.py`, `e2e/quality.spec.ts` | verified | R |
| VQ-07 | I3.2 | Edge service: heartbeat, durable buffer, retries, dedup, model rollback | replay client with offline queue, dead-letter file and heartbeats; administrator switches the model version with a reason (loaded and checked first, audited); still HTTP, not MQTT | `tests/test_replay.py`, `tests/test_reinspection_health_models.py`, `e2e/quality.spec.ts` | partial (no MQTT edge path) | R |
| VQ-08 | M8.2 | ONNX export with parity check | backbone is ONNX already; no export of the fitted model | none | n/a (model is ONNX Runtime + NumPy memory bank) | L |
| VQ-09 | M8.4, I3.2 | Evaluation: AUROC, PR-AUC, recall at FPR, pixel metrics, latency, robustness | `scripts/evaluation/evaluate_vision.py`: AUROC, average precision (PR-AUC), pixel AUROC, latency, and blur, noise, brightness and uneven-light sweeps at 3 to 6 strengths each | `evaluations/visionqc/vision.md` | verified (synthetic data only) | R |
| VQ-10 | M8.3 | Station health, policies, analytics, model page | stations with Online, Offline or Never seen per replay or camera source; summary; model page with fitted versions | `tests/test_api.py`, `tests/test_reinspection_health_models.py`, `e2e/quality.spec.ts` | verified | H |

## FactoryTrack

| ID | Source | Requirement | Implementation | Evidence | Status | Pri |
|---|---|---|---|---|---|---|
| FT-01 | M9.1, I3.3 | Layout graph from file with capacities | `layout.py`, `layouts/knit-floor.json` | `tests/test_api.py` | verified (no capacities in use) | R |
| FT-02 | I3.3 | Interactive map with live/simulation indicator and text alternative | Floor page | `e2e/floor.spec.ts` | partial (no route overlay, no simulation replay on map) | R |
| FT-03 | M9.1, I3.3 | QR labels and webcam or manual scan | manual move only; no QR | none | missing | H |
| FT-04 | I3.3 | Device registration with scoped credentials; heartbeat | `identity.py`, `devices.py` | `tests/test_devices.py` | verified | R |
| FT-05 | I3.3 | Event identity, sequence, timestamps, quantities; unknown batch, wrong station, duplicate, late | `services.py` scan outcomes | `tests/test_devices.py` | verified | R |
| FT-06 | I2, I3.3 | Movement observations posted once to TextileFlow's ledger, with pending/accepted/rejected status shown | `textileflow/services/floor_posting.py` decides each `material.received` / `material.moved` once (`floor_observation`, append-only) and replies `inventory.observation.decided`; FactoryTrack keeps it in `movement_posting` (append-only) and shows Pending, No effect, Posted, Rejected or Not sent on the batch and floor pages; TextileFlow lists decisions under Inventory > Floor observations | `apps/textileflow/tests/test_floor_posting.py` (12), `apps/factorytrack/tests/test_posting.py` (10), `e2e/integration.spec.ts` round trip | verified 24 Dec; physical quarantine posts (WP7); a hold's decision is not shown in FactoryTrack, which has no movement for it | R |
| FT-07 | M9.1, I3.3 | Genealogy: split, merge, consume, produce, rework, ship; conservation; no cycles | `factorytrack/genealogy.py`, migration 0007 (append-only `lineage_event`, `lineage_entry`, `lineage_posting`; existing batches backfilled with RECEIVE); `GET /api/v1/genealogy/check` verifies conservation per batch and per split or merge, one creation per batch, entries per operation, closed states and no cycles; contracts `material.split`, `.merged`, `.consumed` decided by TextileFlow (`floor_posting.py`, migration 0012 `received_as`); batch page lineage and change forms, floor page check | `apps/factorytrack/tests/test_genealogy.py` (18), `apps/textileflow/tests/test_lineage_posting.py` (6), `e2e/integration.spec.ts` split round trip | verified 24 Dec (no product passport: FT-08) | R |
| FT-08 | M9.5, I3.3 | Product passport with public and private fields | none | none | missing | L |
| FT-09 | M9.2, I3.3 | MQTT ingestion with reconnect, idempotency, heartbeat, dead letters, rate limits | `factorytrack/mqtt.py` (QoS 1, stored before the broker is answered, repeats by event id change nothing, reconnect 1–30 s, heartbeat topic, token bucket per device), refused messages kept in `device_message_refused` (migration 0005); `factorytrack.devices --mqtt` | `apps/factorytrack/tests/test_mqtt.py` (15, 5 through the real broker incl. a broker restart) | verified 24 Dec; refused messages have no page yet | R |
| FT-10 | M9.3, I3.3 | SimPy twin: arrivals, resources, shifts, downtime, inspection, rework, replications | `sim/engine.py` (transport only) | `tests/test_sim.py` | partial | R |
| FT-11 | I3.3 | Simulation never touches live records | separate tables | `tests/test_sim.py` | verified | R |
| FT-12 | M9.4, I3.3 | AGV task state machine, battery, charging, blocked edges | live: `transport.py`, migration 0006 (tasks, append-only task history, virtual fleet; version-checked steps, charge from aisle distance); simulation: `sim/engine.py` with docks per station, due times, blocked aisles (24 Dec) | `tests/test_transport.py` (16), `tests/test_sim.py` | verified | R |
| FT-13 | M9.3, I3.3 | Compare manual, FIFO, nearest and optimised dispatch with matched seeds | MANUAL (people with trolleys), FIFO, NEAREST, OPTIMISED (OR-Tools assignment, credit tuned on separate seeds); throughput, waits, on-time, lateness, starvation, WIP, utilisation, travel, intervals; report says where the optimiser does not improve (24 Dec) | `evaluations/factorytrack/dispatch.md`, `tests/test_sim.py` | verified | R |
| FT-14 | I3.3 | UI: devices, history, task queue, fleet, scenario builder, comparison, pause/reset | batches, alerts, readers, task queue and fleet (`/floor/transport`), scenario builder, comparison, replay of one seed from the simulator's trace with play, pause, reset, clock and seed (24 Dec); inventory reconciliation in TextileFlow's `/reconciliation` (24 Dec); no product history view yet | `e2e/floor.spec.ts` | partial | R |
| FT-15 | I3.3 | A held batch moves only to inspection; release by quality with reason | `services.py` | `tests/test_events.py` | verified | R |

## Integration

| ID | Source | Requirement | Implementation | Evidence | Status | Pri |
|---|---|---|---|---|---|---|
| INT-01 | M10, I4.1 | Typed envelope with ids, versions, correlation and causation | `packages/contracts` | `packages/contracts/tests` | verified | R |
| INT-02 | I4.1 | Generated JSON schema or TypeScript types; contract tests | Pydantic only | `packages/contracts/tests` | partial | R |
| INT-03 | M10, I4.1 | Required business events (about 25 types) | 18 types with contracts (24 Dec: inventory.observation.decided, procurement.requested, procurement.approved, production.schedule.created, production.order.released added); 10 more reserved in `PLANNED_EVENTS` | contract tests | partial | R |
| INT-04 | I4.2 | Outbox in the same transaction; relay with SKIP LOCKED, backoff, jitter | `packages/integration/relay.py`: SKIP LOCKED, exponential backoff capped at 5 min, up to 25 % jitter fixed per event (24 Dec) | `apps/factorytrack/tests/test_events.py` relay tests, `apps/factorytrack/tests/test_delivery.py` jitter tests | verified | R |
| INT-05 | I4.2 | Inbox with unique event id; atomic with business change | `inbox.py` | `tests/test_events.py` (both apps) | verified | R |
| INT-06 | I4.2 | Dead letters with reason; authorised replay; metrics of backlog, age, lag | `garmentos_integration/delivery.py`; `GET /integration/delivery` and `POST …/{event_id}/replay` in all three applications (replay: administrator only, with a reason, audited); page "Event delivery" | `apps/*/tests/test_delivery.py` (10), `e2e/delivery.spec.ts` | verified 24 Dec (consumer-side lag and inbox metrics not built) | R |
| INT-07 | I4.2 | Out-of-order handling by version or time | hold events ordered by time | `tests/test_events.py` | verified | R |
| INT-08 | I4.2 | Crash tests: before commit, after commit, after publish, broker restart | Journey E in `scripts/journeys.py` (24 Dec): a consumer stopped while an event waits (retried, then delivered after restart), the relay stopped between sending and marking (the repeat is counted in `inbox_event.repeats` and changes nothing), a FactoryTrack transaction failing before commit (no change, no event), a dead event replayed by an administrator. Events go over HTTP, so there is no event broker to restart; the MQTT broker for device readings has its own tests | `make journeys` (E, 15 steps) | partial | R |
| INT-09 | I4.3 | Service identity distinct from user login, scoped | HMAC per producer for events; VisionQC and FactoryTrack forward the user's cookie to TextileFlow | `packages/integration/tests` | partial | R |
| INT-10 | I4.4 | Reconciliation tool across moves, ledger, dispositions, reservations | `services/reconciliation.py` reads FactoryTrack and VisionQC through `GET /api/v1/reconciliation/source` and compares 8 checks (movements, lineage, holds, batch, inspection and order copies, floor against ledger, reservations); stale answers count as waiting, an unreadable source is Unavailable; repairs go through the owning application (event replay, audited hold); page `/reconciliation` (24 Dec). Order progress is compared only as the order status copy | `test_reconciliation.py` (8), source tests in FactoryTrack and VisionQC, hold test in `test_events.py`; `e2e/integration.spec.ts` | verified | R |
| INT-11 | I4.4 | Projections with checkpoint; stale vs zero shown | none | none | missing | R |
| INT-12 | I4.2 | MQTT broker | amqtt 0.12.2 (MIT) in its own environment `.tools/mqtt` (`make mqtt-setup`), on 127.0.0.1:18830 with a password for every account and per-device publish topics (`factorytrack/broker.py`); started by `make start` | `apps/factorytrack/tests/test_mqtt.py` | verified 24 Dec (no TLS; local only) | R |

## Journeys (I §5)

| ID | Journey | Status | Gap |
|---|---|---|---|
| J-A | Order to shipment | partial | `make journeys` A, one trace id (24 Dec): upload with a missing delivery date, correction, second-person approval, order, reservation, a shortage ranked, requisitioned and approved, the supplier's delivery received and inspected by someone else, a plan approved and released, a bundle moved by a virtual vehicle, production states, shipping, completion; FactoryTrack's copy follows; margin for the owner only. Gaps: the plan does not create floor tasks, no production stage events, the receipt covers another order's shortage |
| J-B | Quality failure | partial | `make journeys` B (24 Dec): rejection holds the roll, 5 KG posted RAW→QUARANTINE once, an accepted reinspection releases nothing, a logistics operator cannot release, a floor release leaves the stock in quarantine, the requester cannot approve the release disposition, a quality inspector does; each event once in the trace. Gap: no automatic replacement or revised schedule |
| J-C | Invoice reconciliation | partial | `make journeys` C (24 Dec): matching twice gives the same result; duplicate, price and receipt issues found; a merchandiser cannot review; a dispute needs a reason; one disputed, one accepted; a decision is not overwritten; no payment route. Gap: the small dataset has no currency mismatch (unit tests cover the rule) |
| J-D | Logistics improvement | partial | `make journeys` D (24 Dec): manual and three vehicle rules on the same seeds with identical demand, conservation and chronology checks, paired intervals; live stock and floor unchanged. Gaps: no copilot explanation, no ROI |
| J-E | Fault and recovery | partial | `make journeys` E (24 Dec): see INT-08; also stale order update, contract violation and wrong signature refused, reconciliation Unavailable while FactoryTrack is down and reading again after. Gaps: no broker for events, no slow-consumer timeout |
| J-F | Authorization | partial | `make journeys` F and A (24 Dec): direct API calls by the auditor, inspector and merchandiser refused with 403 across the three services; no session gets 401; self-approval refused. A second factory's isolation is tested per service under SEC-04 (24 Dec), not inside the journey |
| J-G | AI safety | partial | `make journeys` G (24 Dec, offline): a planted instruction in a document approves nothing, an unlisted tool cannot run, an action on a changed record gets 409. Model answers (citations, abstention, timeout) are in `make e2e-ai` and the copilot evaluation, not in this runner |

## Control Tower and design (I §6, §7)

| ID | Requirement | Status | Note |
|---|---|---|---|
| CT-01 | One shell, navigation groups of I §6 | verified | Sidebar groups Overview, Commercial, Operations, Quality, Intelligence, Administration; entries a role may not open are hidden. `e2e/control.spec.ts` (24 Dec). Logistics, digital twin and settings have no page of their own: transport and simulation sit under Operations |
| CT-02 | Overview KPIs with formula, unit, window, source, drilldown, mode | verified | TextileFlow's 8 metrics plus FactoryTrack's 4 and VisionQC's 3 (`GET /api/v1/kpis` in each), each with definition, calculation, source, period, drilldown; the panels show the service's data mode and read time, and say Unavailable or Not permitted instead of zero. `test_control.py` in each app, `e2e/control.spec.ts` |
| CT-03 | Cross-system timeline per order and batch | verified | `/timeline?order=` or `?batch=`: order history, approvals, amendments, ledger answers, floor movements, holds, genealogy, transport steps, inspections and reviews, each linked to its owner. Linked from the order and batch pages. Tests in the three apps; `e2e/control.spec.ts` |
| CT-04 | Alert inbox with acknowledgement | verified | `/alerts`: severity, source, time, entity, link; acknowledge, resolve with a note (append-only `alert_state`, audited, permission `alert.ack`). No notification is sent (KNOWN_LIMITATIONS) |
| CT-05 | Operational health page; never green for unknown | verified | `/health`: readiness of the three services checked by the server, delivery backlog per service, readers and stations with Never seen in grey; an unreadable service is Unknown or Unreachable, never Ready. `test_health_says_unreachable_rather_than_ready`, `e2e/control.spec.ts` |
| CT-06 | Unified approval centre across services | partial | TextileFlow approvals plus "Waiting in other services" (VisionQC inspections awaiting a person, FactoryTrack batches on hold) with links; those are still decided in their own screens |
| CT-07 | Cross-domain copilot | partial | TextileFlow records plus its copies of FactoryTrack batches and VisionQC results, with their age; no simulation summaries; not inside a Control Tower page |
| CT-08 | Exports with CSV formula guard | verified | `GET /api/v1/exports/{orders,materials,invoice-matches,audit}`: formula guard, permission per list, 5,000-row limit with `X-Export-Truncated`, audited. Buttons on Orders, Inventory, Invoice matching, Audit trail. `test_control.py`, `e2e/control.spec.ts` |
| UX-01 | Design tokens of I §7 | verified | Theme in `styles.css` with the §7 values plus a control-border token; 30 pairs pass `scripts/validation/contrast.py` ([DESIGN_CHECKS](DESIGN_CHECKS.md), 24 Dec) |
| UX-02 | Shared components (Button, DataTable, …) | partial | `components/ui.tsx` |
| UX-03 | Screenshot matrix, axe checks, 200 % zoom, widths 375–1920 | verified | `e2e/screens.spec.ts`: axe on 27 pages, no violation; 7 pages at 5 widths; no sideways scroll at 320 px; focus, empty, permission and phone-menu states; 61 screenshots in `docs/images/screens`. No screen-reader pass (DESIGN_CHECKS) |
| UX-04 | Dark mode | n/a | Not implemented; the spec makes it optional |

## Security, data, deployment, documentation

| ID | Requirement | Status | Note |
|---|---|---|---|
| SEC-01 | Password hashing, expiring sessions, logout | verified | `security.py`; `tests/test_api.py` |
| SEC-02 | CSRF guard and narrow CORS | verified | `X-Requested-With` check in `api/app.py` |
| SEC-03 | Login rate limit | verified | `TooManyAttempts` in `api/app.py` |
| SEC-04 | Second tenant isolation tests | verified | A second factory sees none of the first's records and gets 404 for guessed ids: `apps/textileflow/tests/test_api.py`, `test_control.py`; `apps/factorytrack/tests/test_tenancy.py`; `apps/visionqc/tests/test_tenancy.py` |
| SEC-05 | Threat model | verified | [THREAT_MODEL.md](../architecture/THREAT_MODEL.md): 19 threats, each with its control and evidence, and the residual risks |
| SEC-06 | Secret scan of tracked files | verified | `scripts/validation/secret_scan.py --history`: 333 files and 33 commits, no credential pattern; `.env` not tracked |
| SEC-07 | Dependency licences and advisories, SBOM | partial | Licences and CycloneDX SBOM for 273 components ([LICENCES.md](LICENCES.md), `sbom.cdx.json`); 21 to review, 1 undeclared. No advisory database queried: that sends the dependency list off the machine and needs the owner's permission |
| SEC-08 | Security headers on every response | verified | `packages/integration/garmentos_integration/hardening.py` in all three services; web app policy in `vite.config.ts` (preview); `test_every_answer_carries_the_security_headers` in each service; `e2e/screens.spec.ts`. The vite development server sends no policy |
| SEC-09 | Insecure defaults refused in production mode | verified | `FACTORY_PILOT` refuses to start on short secrets, an insecure cookie, `DEMO_PASSWORD`, plain HTTP to another machine; remote model refused unless allowed. `test_a_factory_pilot_refuses_to_start_on_local_settings` (three services), `test_hardening.py` |
| DATA-01 | Deterministic small/medium/large generator | verified (large never loaded) | `packages/demo-data/tests` |
| DATA-02 | Unseen document layouts in evaluation | verified | Four layouts written after the rules (`scripts/evaluation/unseen_purchase_orders.py`): rules 0%, local model 92.8% of fields ([extraction_unseen.md](../../evaluations/textileflow/extraction_unseen.md)). Same author as the generator |
| DEP-01 | Local no-Docker path | verified | `make setup/start/stop` |
| DEP-02 | Compose for all apps, broker, worker | blocked | `compose.yaml` covers the database, a one-shot migration, the three APIs, the relay, the web app and a seed step; no MQTT broker. `make compose-check` exit 0 (structure only). Never run: no Docker on this machine |
| DEP-03 | Remote CI run | blocked | No pushed `dev`; `.github/workflows/ci.yml` never run |
| DEP-04 | Backup and restore tested | verified | `make restore-check` (24 Dec): a fresh backup of all three databases restored into throwaway databases and compared table by table with live (TextileFlow 47 tables, VisionQC 8, FactoryTrack 20, no difference), uploads and VisionQC images identical; `make restore` now restores any or all applications. Guards: `scripts/tests/test_reset_guard.py` |
| DEP-05 | Runbook | partial | [RUNBOOK.md](../operations/RUNBOOK.md): 12 failures, each with symptom, diagnosis, fix, escalation and check; the Tested line of each says which were reproduced locally |
| DOC-01 | README, architecture diagrams, user guides, case study, pilot plan, ROI, learning guide, portfolio | verified | [docs index](../README.md); `scripts/validation/links.py`: every internal link resolves |
| BIZ-01 | ROI calculator | verified | `scripts/roi/roi.py` with 13 tests (`scripts/tests/test_roi.py`); [method](../business/ROI.md) and an [illustrative example](../business/ROI_EXAMPLE.md) with no measured inputs |
| BIZ-02 | Discovery questionnaire, build-vs-buy, pilot plan | verified | [DISCOVERY.md](../business/DISCOVERY.md) (no factory interviewed), [BUILD_VS_BUY.md](../business/BUILD_VS_BUY.md), [PILOT_PLAN.md](../business/PILOT_PLAN.md) |

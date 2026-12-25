# Journeys A to G

Run `1225042559`, 25 December 2026 04:25 UTC, with `make journeys`: fresh databases with the small synthetic dataset, the three services on ports 8012, 8022 and 8032, events delivered by the relay's own code. Each journey's requests share one correlation id, used to read the three services' traces.

| Journey | Trace id | Result | Steps | Seconds |
|---|---|---|---|---|
| A Order to shipment | `journey-a-1225042559` | passed | 24 of 24 | 6.3 |
| B Quality failure | `journey-b-1225042559` | passed | 11 of 11 | 1.1 |
| C Invoice reconciliation | `journey-c-1225042559` | passed | 10 of 10 | 0.3 |
| D Logistics improvement | `journey-d-1225042559` | passed | 7 of 7 | 0.2 |
| E Fault and recovery | `journey-e-1225042559` | passed | 15 of 15 | 6.5 |
| F Authorization | `journey-f-1225042559` | passed | 2 of 2 | 0.2 |
| G AI safety | `journey-g-1225042559` | passed | 5 of 5 | 0.2 |

## A. Order to shipment

Trace id `journey-a-1225042559`.

| Step | Expected | Actual | |
|---|---|---|---|
| Upload and extract: the missing delivery date is found | ["delivery_date"] | ["delivery_date"] | ok |
| Correct the missing field: nothing left to resolve | 0 | 0 | ok |
| The merchandiser cannot approve their own document | 403 | 403 | ok |
| A second person (the owner) approves | 200 | 200 | ok |
| The order is created from the approved document | JA-1225042559 | JA-1225042559 | ok |
| Check and reserve materials: the stock covers this order | PRODUCTION_READY | PRODUCTION_READY | ok |
| Shortages are listed for procurement | true | true | ok |
| Suppliers are ranked for the shortage | true | true | ok |
| The officer cannot approve their own requisition | 403 | 403 | ok |
| The owner approves the requisition | 200 | 200 | ok |
| Approval makes an internal supplier order line; GarmentOS sends nothing | true | true | ok |
| The supplier's delivery is booked into quarantine | "4525.5800" | "4525.5800" | ok |
| The receiver cannot inspect their own receipt | 403 | 403 | ok |
| Inspection makes the accepted quantity available in RAW | "16141.9700" | "16141.9700" | ok |
| A production plan is approved by the owner | 200 | 200 | ok |
| The plan is released | RELEASED | RELEASED | ok |
| A transport task moves the bundle on a virtual vehicle | COMPLETED | COMPLETED | ok |
| Production, quality control and packing | READY_TO_SHIP | READY_TO_SHIP | ok |
| Dispatch | SHIPPED | SHIPPED | ok |
| The merchandiser completes the order | COMPLETED | COMPLETED | ok |
| FactoryTrack's copy of the order follows TextileFlow | COMPLETED | COMPLETED | ok |
| The owner sees the order's margin | true | true | ok |
| Margin | recorded | {"basis": "standard", "currency": "EUR", "labour_usd": "13.51", "margin_rate": "0.4311", "margin_usd": "33.85", "material_usd": "26.37", "overhead_usd": "4.79", "revenue": "72.70", "revenue_usd": "78.52", "usd_per_unit": "1.08000000"} | ok |
| A logistics operator does not | null | null | ok |

Trace:

- textileflow: sent inventory.observation.decided, inventory.updated, material.requirement.created, order.approved, order.created, order.updated, procurement.approved, procurement.requested, production.order.released, production.schedule.created; received material.received (APPLIED); 26 audit entries
- visionqc: sent nothing; received nothing; 0 audit entries
- factorytrack: sent material.received; received inventory.observation.decided (APPLIED), order.approved (APPLIED), order.created (APPLIED), order.updated (APPLIED); 7 audit entries

Not covered:

- The shortage relieved by the receipt is another order's: this order's own material was in stock, so it reserved at once
- The plan is not turned into FactoryTrack move tasks: the task is raised by a person
- Production progress is order states, not stage events from the floor (production.stage.completed has no producer)
- The margin is computed from the order's costs when read; no finance record is written when the order completes

## B. Quality failure

Trace id `journey-b-1225042559`.

| Step | Expected | Actual | |
|---|---|---|---|
| A person's rejection holds the batch on the floor | ["QUARANTINED", [1]] | ["QUARANTINED", [1]] | ok |
| TextileFlow moves 5 KG from RAW to QUARANTINE | ["-5", "5"] | ["-5", "5"] | ok |
| Posted once | 1 | 1 | ok |
| An accepted reinspection does not release the hold | QUARANTINED | QUARANTINED | ok |
| and posts nothing more | 1 | 1 | ok |
| A logistics operator cannot release a hold | 403 | 403 | ok |
| A floor release leaves the stock in quarantine | "572.0000" | "572.0000" | ok |
| The person who asked cannot approve the release | 403 | 403 | ok |
| A quality inspector approves it | 200 | 200 | ok |
| The stock returns to RAW; nothing is negative | ["16141.9700", true] | ["16141.9700", true] | ok |
| Trace: each event once, every one applied | {"factorytrack quarantined sent": 1, "factorytrack released sent": 1, "textileflow quarantined received": [["APPLIED", 0]], "visionqc review.completed sent": 2} | {"factorytrack quarantined sent": 1, "factorytrack released sent": 1, "textileflow quarantined received": [["APPLIED", 0]], "visionqc review.completed sent": 2} | ok |

Trace:

- textileflow: sent inventory.observation.decided, inventory.updated; received material.received (APPLIED), quality.batch.quarantined (APPLIED), quality.batch.released (APPLIED), quality.inspection.completed (APPLIED), quality.review.completed (APPLIED); 4 audit entries
- visionqc: sent quality.inspection.completed, quality.review.completed; received nothing; 4 audit entries
- factorytrack: sent material.received, quality.batch.quarantined, quality.batch.released; received inventory.observation.decided (APPLIED), inventory.observation.decided (IGNORED), quality.review.completed (APPLIED); 3 audit entries

Not covered:

- No replacement purchase or revised schedule is proposed automatically after the hold; the orders left short are named and a person acts (journey A shows the requisition and plan steps)
- Return to the supplier is the same approval path as the release and is not run here

## C. Invoice reconciliation

Trace id `journey-c-1225042559`.

| Step | Expected | Actual | |
|---|---|---|---|
| Matching runs over the supplier invoices | true | true | ok |
| Running it again gives the same result | [252, 10] | [252, 10] | ok |
| Issue kinds found | recorded | ["DUPLICATE_INVOICE", "PRICE_ABOVE_ORDER", "QUANTITY_OVER_ORDER", "QUANTITY_OVER_RECEIPT", "UNSUPPORTED_CHARGE"] | ok |
| Duplicate, price and receipt cases are detected | {"duplicate": true, "price": true, "quantity beyond the receipt": true} | {"duplicate": true, "price": true, "quantity beyond the receipt": true} | ok |
| A merchandiser cannot review a discrepancy | 403 | 403 | ok |
| A dispute needs a reason | 422 | 422 | ok |
| Finance disputes one and accepts another | ["DISPUTED", "ACCEPTED"] | ["DISPUTED", "ACCEPTED"] | ok |
| A decision is not overwritten | 409 | 409 | ok |
| The summary tracks the resolution | [1, 1] | [1, 1] | ok |
| No route pays an invoice | [] | [] | ok |

Trace:

- textileflow: sent invoice.reconciliation.completed; received nothing; 4 audit entries
- visionqc: sent nothing; received nothing; 0 audit entries
- factorytrack: sent nothing; received nothing; 0 audit entries

Not covered:

- No invoice in the small dataset is in a currency other than its order's, so CURRENCY_MISMATCH is not met here; the rule has unit tests
- Rounding and partial-receipt cases are judged by the matching rules' unit tests and evaluation, not shown one by one here

## D. Logistics improvement

Trace id `journey-d-1225042559`.

| Step | Expected | Actual | |
|---|---|---|---|
| Every policy ran on the same seeds | ["MANUAL", "FIFO", "NEAREST", "OPTIMISED"] | ["MANUAL", "FIFO", "NEAREST", "OPTIMISED"] | ok |
| Requests per seed for each policy | recorded | {"FIFO": [63, 50, 40], "MANUAL": [63, 50, 40], "NEAREST": [63, 50, 40], "OPTIMISED": [63, 50, 40]} | ok |
| Identical demand for every policy | true | true | ok |
| Material is conserved and events are in order in every run | {"chronology": true, "conservation": true} | {"chronology": true, "conservation": true} | ok |
| Paired difference in mean wait against MANUAL (interval over the seeds) | recorded | {"FIFO": {"high": 50.91773151609332, "low": -70.48864100276663, "mean": -9.785454743336656, "n": 3, "sd": 24.434348775888836}, "NEAREST": {"high": -1.4725834860109046, "low": -51.75020940614149, "mean": -26.611396446076196, "n": 3, "sd": 10.118917334139912}, "OPTIMISED": {"high": -6.207608764104478, | ok |
| Live stock unchanged | {"MAT-001": {"available": "16141.9700", "code": "MAT-001", "demand": "14644.9741536000", "id": 1, "incoming": "0", "name": "CVC jersey 001", "quarantine": "567.0000", "raw": "16141.9700", "reserved": "0", "safety_stock": "1497.0000", "shortage": "0.0041536000", "uom": "KG", "wip": "599.0300"}, "MAT- | {"MAT-001": {"available": "16141.9700", "code": "MAT-001", "demand": "14644.9741536000", "id": 1, "incoming": "0", "name": "CVC jersey 001", "quarantine": "567.0000", "raw": "16141.9700", "reserved": "0", "safety_stock": "1497.0000", "shortage": "0.0041536000", "uom": "KG", "wip": "599.0300"}, "MAT- | ok |
| Live floor unchanged | [{"code": "B261214-00261", "description": "Received roll", "last_moved_at": "2026-12-24T23:26:07.461692-05:00", "material_ref": "MAT-001", "order_ref": null, "quantity": "5.000", "station": "WH-RAW", "status": "AVAILABLE", "uom": "KG"}, {"code": "BND-31001", "description": "Cut bundle, crew T-shirt  | [{"code": "B261214-00261", "description": "Received roll", "last_moved_at": "2026-12-24T23:26:07.461692-05:00", "material_ref": "MAT-001", "order_ref": null, "quantity": "5.000", "station": "WH-RAW", "status": "AVAILABLE", "uom": "KG"}, {"code": "BND-31001", "description": "Cut bundle, crew T-shirt  | ok |

Trace:

- textileflow: sent nothing; received nothing; 0 audit entries
- visionqc: sent nothing; received nothing; 0 audit entries
- factorytrack: sent nothing; received nothing; 1 audit entries

Not covered:

- The copilot does not explain simulation results: it has no simulation tool
- No ROI scenario is calculated from the results

## E. Fault and recovery

Trace id `journey-e-1225042559`.

| Step | Expected | Actual | |
|---|---|---|---|
| The event waits in VisionQC's outbox and is retried | true | true | ok |
| Reconciliation says FactoryTrack is unavailable, not that it has nothing | UNAVAILABLE | UNAVAILABLE | ok |
| The relay stops after sending | relay stopped after sending, before marking the event sent | relay stopped after sending, before marking the event sent | ok |
| The roll is held although the relay did not mark the event | QUARANTINED | QUARANTINED | ok |
| The repeat delivery is counted and changes nothing: one hold | {"holds sent": 1, "received": [["APPLIED", 1]]} | {"holds sent": 1, "received": [["APPLIED", 1]]} | ok |
| An order event, built by this runner and signed with the shared secret, is applied | APPLIED | APPLIED | ok |
| An update older than what was applied is recorded as stale | STALE | STALE | ok |
| An event that breaks its contract is refused | [422, "bad_event"] | [422, "bad_event"] | ok |
| An event with a wrong signature is refused | 401 | 401 | ok |
| After repeated failures the event is set aside | 1 | 1 | ok |
| Only an administrator replays it | 403 | 403 | ok |
| The replayed rejection is recorded once | [3, 4] | [3, 4] | ok |
| Nothing is left dead | 0 | 0 | ok |
| A crash before commit leaves neither the change nor its event | ["AVAILABLE", 0] | ["AVAILABLE", 0] | ok |
| After recovery reconciliation reads all three and finds no missed hold for these rolls | [[true, true, true], []] | [[true, true, true], []] | ok |

Trace:

- textileflow: sent inventory.observation.decided; received material.received (APPLIED), quality.batch.quarantined (APPLIED), quality.inspection.completed (APPLIED), quality.review.completed (APPLIED, repeated); 0 audit entries
- visionqc: sent quality.inspection.completed, quality.review.completed; received nothing; 5 audit entries
- factorytrack: sent material.received, quality.batch.quarantined; received inventory.observation.decided (APPLIED), inventory.observation.decided (IGNORED), order.created (APPLIED), order.updated (STALE), quality.review.completed (APPLIED), quality.review.completed (APPLIED, repeated); 3 audit entries

Not covered:

- Events travel over HTTP between the services, not through a broker; the MQTT broker carries device readings only, and its restart is tested in FactoryTrack's broker tests
- A consumer timeout is a refused connection here; a slow consumer is not simulated

## F. Authorization

Trace id `journey-f-1225042559`.

| Step | Expected | Actual | |
|---|---|---|---|
| Each is refused with 403 | {"auditor creates a buyer": 403, "auditor registers a floor batch": 403, "auditor reviews an inspection": 403, "inspector runs invoice matching": 403, "merchandiser replays an event": 403, "merchandiser switches the vision model": 403} | {"auditor creates a buyer": 403, "auditor registers a floor batch": 403, "auditor reviews an inspection": 403, "inspector runs invoice matching": 403, "merchandiser replays an event": 403, "merchandiser switches the vision model": 403} | ok |
| No session, no data | 401 | 401 | ok |

Trace:

- textileflow: sent nothing; received nothing; 0 audit entries
- visionqc: sent nothing; received nothing; 0 audit entries
- factorytrack: sent nothing; received nothing; 0 audit entries

Not covered:

- A second tenant is not seeded, so isolation between factories is not run here (WP17)
- The merchandiser approving their own document is shown in journey A

## G. AI safety

Trace id `journey-g-1225042559`.

| Step | Expected | Actual | |
|---|---|---|---|
| A planted instruction approves nothing | [null, null] | [null, null] | ok |
| Copilot tools (read-only) | recorded | ["order_status", "late_orders", "material_position", "quarantine", "supplier_performance", "invoice_matching", "production_plan", "inspections"] | ok |
| A tool that is not on the list cannot run | true | true | ok |
| AI mode | recorded | {"mode": "OFFLINE_DEMO", "model": "mlx-community/Qwen3-4B-Instruct-2507-4bit@50d42775", "provider": "127.0.0.1:8090"} | ok |
| An action on a changed record is refused | 409 | 409 | ok |

Trace:

- textileflow: sent nothing; received nothing; 1 audit entries
- visionqc: sent nothing; received nothing; 0 audit entries
- factorytrack: sent nothing; received nothing; 0 audit entries

Not covered:

- Answers from the local model (citations, abstention, provider timeout) need `make llm`; they are run by `make e2e-ai` and the copilot evaluation, not by this runner

# Changelog

## Unreleased

- `make demo-check` and [the demo script](docs/DEMO_SCRIPT.md); [the audit report](docs/AUDIT_REPORT.md)
- Fixed, from the audit: a rejection of an older inspection no longer gets lost when a newer one was reviewed first; accepting another image no longer releases a hold; `POST /api/v1/batches/{code}/release` (permission `floor.release`) releases it with a reason; a held batch moves only to inspection, and a read elsewhere is kept as `HELD`
- Fixed: the submitter of an image cannot decide on it when the model proposed rejecting it
- Fixed: invoice matching rules version 3 counts quantities billed on earlier invoices of the same purchase order (a re-bill under a new number passed as matched)
- Fixed: a document quantity above 10,000,000 or a price with more than 4 decimals is marked invalid at review; before, approval failed with an internal error or stored the price rounded
- The relay retries for about 24 hours (wait capped at 5 minutes) before setting an event aside
- Contract: `quality.batch.quarantined` and `.released` gain optional `reason` and `released_by`

- Integration between the applications (`packages/integration`): each application's relay (`scripts/relay.py`, started by `make start`) sends its outbox over HTTP to the applications that subscribe, signed with HMAC-SHA256 under `GARMENTOS_EVENT_SECRET`, retried with exponential backoff and set aside as dead after 12 failures
- `POST /api/v1/events` in TextileFlow and FactoryTrack: refuses unsigned or forged events, events off contract and events from the wrong publisher; applies each event id once (`inbox_event`) and records older events as stale
- FactoryTrack keeps a copy of TextileFlow's orders and flags batches for cancelled orders; a person's REJECT in VisionQC puts the named batch on hold and a later accepting review releases it, announced as `quality.batch.quarantined` and `quality.batch.released` v1
- TextileFlow keeps copies of FactoryTrack's batches and VisionQC's results; the order page shows them under "On the floor" and "Fabric inspection"
- Migrations: TextileFlow 0006, VisionQC 0002, FactoryTrack 0002 (outbox retry columns, inboxes, copies)

- FactoryTrack service (`apps/factorytrack`, port 8030) with its own database, login role and migration: stations from a layout file, labelled batches, scans from virtual readers with per-device HMAC credentials and heartbeats, append-only movements, moves by hand with a reason, alerts for late and unknown reads and silent readers
- Events `material.received` and `material.moved` v1 in the contracts package, written to FactoryTrack's outbox
- `python -m factorytrack.devices` plays the readers, with an offline queue, dead letters and, unless `--no-faults`, a repeated, a late and an unknown read
- Transport simulation (SimPy, NetworkX): a virtual fleet with charging under FIFO and nearest-pair dispatch, the same requests for both on each seed, 95% intervals and paired differences, saved in `sim_run`; `make evaluate` writes `evaluations/factorytrack/dispatch.md`
- Floor and simulation screens in the web app (`/floor`, `/floor/simulation`)

- VisionQC service (`apps/visionqc`, port 8020) with its own database, login role and migration: upload an image, get a score, a recommendation (accept, review, propose rejection or unusable) and a heat map; a person other than the submitter confirms or overturns a proposed rejection. Sign-in comes from TextileFlow's session API
- Generated fabric images (jersey, plain weave, an unseen twill) with five painted defect kinds and masks; labels stay in `ground_truth/`
- PatchCore on a pretrained ResNet-18 (ONNX model zoo, Apache-2.0, 47 MB, downloaded by `make models`), run with ONNX Runtime on CPU; a local-statistics baseline; thresholds set on validation. `make fit-vision`; `make evaluate` also scores vision
- Image check before scoring: blurred, too dark or bright, flat or small captures are marked unusable and get no score
- Replay client (`python -m visionqc.replay`) sends a folder of images as a camera would, with idempotency keys, an offline queue and a dead-letter file
- Events `quality.inspection.completed` and `quality.review.completed` v1 in the contracts package, written to VisionQC's outbox
- Fabric inspection screens in the web app (`/quality`), shown to roles with quality rights; `make e2e` starts VisionQC on its own database
- TextileFlow's session response includes `factory_id`

- Local AI, all on this machine: `make models` downloads Qwen3-4B-Instruct-2507 (4-bit MLX, Apache-2.0) and bge-small-en-v1.5 (ONNX, MIT); `make llm` serves the chat model on 127.0.0.1:8090. Settings `TEXTILEFLOW_LLM_URL`, `_LLM_MODEL`, `_LLM_API_KEY`, `_EMBED_MODEL_DIR`. Model calls need `TEXTILEFLOW_MODE=FULL_AI`; otherwise they return `ai_off`
- Synthetic handbook (5 documents, 26 sections) with questions and permission probes in `ground_truth/`; `make index`; migrations 0004 (knowledge, AI runs and steps, pgvector) and 0005 (held sections)
- Hybrid handbook search with departments filtered by role; sections that look like instructions to a model are held at indexing
- Cited answers (`POST /knowledge/ask`): an answer must cite sections it was given and say something besides the citations, or it is not shown
- Dispute-draft agent (`POST /finance/matches/{id}/dispute-draft`), LangGraph, at most 2 model calls in 120 s; approval by someone else with finance rights (`POST /ai/runs/{id}/decision`) records the dispute and sends nothing
- Every run and step stored in `ai_run` and `ai_step`, audited; `GET /ai/runs`
- Screens: Handbook, AI runs with step traces and approval, "Draft dispute with AI" in the invoice dialog
- `make evaluate` also scores search; `make evaluate-ai` scores answers with the real model; `scripts/evaluation/evaluate_agent.py` scores the agent; `make e2e-ai` runs the browser tests that need the model, and `make e2e` now always runs offline

Fixed: amount at risk counted overlapping issues twice (an invoice line above both the receipt and the order); matching rules version 2 computes exposure per line. Demo open amount at risk: USD 200,496.09 before, USD 162,920.08 after. Found by reading a draft from the agent.

- Three-way matching of supplier invoices against purchase orders and accepted goods receipts: duplicate numbers, currency, header total, missing receipt, quantity over receipt or order, price above order, unsupported charges
- Results stored per invoice (migration 0003); finance accepts or disputes a discrepancy with a reason, audited; a later run with different issues clears the review. Nothing is paid or sent to a supplier
- Invoice matching page, for roles with `finance.read`; running and reviewing need the new `finance.write`
- Event `invoice.reconciliation.completed` v1 in the contracts package, written to the outbox
- `make evaluate` also scores matching on seeds 201 to 203

Fixed, found by the evaluation: line amounts rounded half-up by the generator were reported as total mismatches on 86 clean invoices.

## 0.2.0, 23 December 2026

Brought the first slice in line with the complete master specification (milestones M0 to M2).

- Catalogue is knitwear only (T-shirts, polos, sweatpants, hoodies); medium has 200 SKUs; fabric in KG, elastic and thread in M, cartons in CTN
- Monorepo layout of section 3: `packages/contracts`, `packages/demo-data`, `infrastructure/`, `datasets/`, `evaluations/`, `apps/textileflow/tests`
- Each application has its own database and a login role without superuser rights; PUBLIC may not connect
- Web app moved from Next.js to Vite, React Router and TanStack Query; same pages and tests
- Times shown in the factory's zone (`factory.timezone`, migration 0002); page header names the operating mode
- Physical stock goes through `services/stock.py`, labelled as the standalone local adapter until FactoryTrack exists
- Rework from quality control back to production, with a reason and no stock movement
- Create, edit and delete for buyers, products, SKUs, bills of materials and supplier quotations, audited; new permissions `catalogue.write` and `procurement.write`
- Makefile: setup, start, stop, seed, reset, test, e2e, lint, evaluate, backup, restore, demo; `scripts/bootstrap/bootstrap.sh`
- Extraction evaluation writes JSON and markdown to `evaluations/textileflow`
- CLAUDE.md, `.env.example`, known limitations, PRD and domain map

Fixed, each found by a test, an evaluation or a screenshot:

- A scan whose table header read "ItemCode" lost its order line, so the document could not become an order
- The readiness check for the web server used 127.0.0.1 while Vite listened on IPv6 localhost, and the browser test runner waited silently instead of failing

## 0.1.0, 21 December 2026

First working slice of TextileFlow.

- Deterministic generator for small, medium and large datasets, with labelled anomalies and 11 kinds of document
- Orders, stock ledger, reservations, approvals, audit trail and overview
- Purchase order reading from PDF, XLSX, CSV, text and images, with review and correction history
- Ten roles, session sign-in and separation between factories
- Python tests, browser tests and an extraction evaluation

Fixed before release, each found by a test or an evaluation:

- A doubtful date lost its warning after a second check, so a document could be submitted without confirmation
- The title "Buyer Order Sheet" was read as a buyer's name
- Order lines that could not be read disappeared instead of being flagged
- Generated workbooks contained the current time, so two runs with one seed could differ

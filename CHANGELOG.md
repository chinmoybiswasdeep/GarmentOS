# Changelog

## Unreleased

- Fixes from the second independent review (25 Dec, [AUDIT_REPORT](docs/AUDIT_REPORT.md#second-review-25-december-2026)): a part split from a roll already in quarantine is not quarantined again (TextileFlow migration 0015, `floor_batch.quarantined_by`); a hold at a production station is taken from the named order's WIP, or refused; alert marks cover one occurrence and need the alert in the caller's inbox; VisionQC refuses images whose header hides their size; floor-hold ledger keys name the factory; quarantine cannot be adjusted, only disposed; the copilot finds held batches; reset and restore guards check the administrator connection, every service's mode and restores beside the live data; order pages show floor and quality copies only to roles their owners allow; each service process gets only its own settings, never the PostgreSQL superuser
- An unreachable database answers 503 `database_unavailable` with the correlation id in all three services (was 500)
- Documents: README rewritten from what runs today; [docs index](docs/README.md); [deployment](docs/operations/DEPLOYMENT.md) (local and Compose, settings, upgrade and rollback, backups); [runbook](docs/operations/RUNBOOK.md) for twelve failures; [data dictionary](docs/architecture/DATA_DICTIONARY.md) generated from the models (`scripts/validation/data_dictionary.py`); [release checklist](docs/validation/RELEASE_CHECKLIST.md) with a proposed `v0.1.0`; user guides for each part of the web app (`docs/guides`); architecture diagram and code map brought up to date
- Business documents: [discovery questionnaire and workflows](docs/business/DISCOVERY.md) (no factory interviewed), [build or buy](docs/business/BUILD_VS_BUY.md), [pilot plan](docs/business/PILOT_PLAN.md), [ROI method](docs/business/ROI.md) and `scripts/roi/roi.py` (cash, capacity and revenue kept apart; no finite payback when net cash is not positive; scenarios and ±20% sensitivity; 13 tests) with an [illustrative example](docs/business/ROI_EXAMPLE.md)
- Portfolio documents in `docs/portfolio`: three timed demos, case study, CV lines, interview questions on the code, study guide
- Compose for the whole platform: one Python image for the three APIs and the relay, a one-shot migration service, a seed step, health checks on `/ready`, ports on 127.0.0.1 only, secrets required from `.env`; profiles `full` and `textileflow`. `make compose-check` checks it without Docker. Never run here (no Docker). The old TextileFlow-only API Dockerfile is removed
- CI job `images`: Compose check, `docker compose config`, image builds (never run remotely)
- `scripts/validation/links.py`: every relative link and heading anchor in the Markdown files resolves
- `GARMENTOS_PG_PORT` lets a second copy of the project run its own PostgreSQL beside the demo (default 54329)
- Evaluations: purchase orders in four layouts written after the rules, read by the rules, the local model and both (`make evaluate-ai`); delay risk and weekly demand against simple baselines on a time split over three seeds (`make evaluate`); start-up, latency, concurrent load, event lag and backlog on throwaway databases (`make evaluate-systems`); [summary of every evaluation](docs/validation/EVALUATIONS.md)

- Security headers on every API answer in the three services (`nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cross-Origin-Resource-Policy`, `Permissions-Policy`; JSON answers also `Content-Security-Policy: default-src 'none'` and `Cache-Control: no-store`; HSTS behind HTTPS). The built web app sends its own policy, allowing only its own scripts, styles and frames. Stored PDFs may be framed by the app only
- `FACTORY_PILOT` mode in all three services refuses to start on secrets under 32 characters, an insecure cookie, a set `DEMO_PASSWORD` or plain HTTP to another machine, and names each. New settings `VISIONQC_MODE`, `FACTORYTRACK_MODE`, `TEXTILEFLOW_ALLOW_REMOTE_LLM`
- TextileFlow refuses a model server on another machine unless `TEXTILEFLOW_ALLOW_REMOTE_LLM=true`, at start-up and at each call
- VisionQC refuses images above 10,000 px a side or 40 million pixels from their header, before decoding
- Second-factory tests in FactoryTrack and VisionQC (lists, guessed ids, figures, timeline, reconciliation source)
- `scripts/validation/secret_scan.py` (files and, with `--history`, every commit), `scripts/validation/licences.py` (licence list and CycloneDX SBOM), [threat model](docs/architecture/THREAT_MODEL.md)
- `make restore` restores any or all of the three applications (`APP=`), with VisionQC's images; `make restore-check` backs up, restores into throwaway databases and compares every table and file with live. Restoring into another application's live database is refused

- Visual identity of the integration specification, section 7: warm canvas, petrol-teal primary, dark slate sidebar, semantic status colours, 6 px controls and 8 px panels, larger page and section titles, tabular figures; tokens only in `styles.css` (SVG maps and charts use them too, no hex in components). Control borders use a darker token than dividers so inputs and buttons have a 3:1 edge
- `scripts/validation/contrast.py`: WCAG contrast of the 30 colour pairs the components use, read from the theme; all pass
- `e2e/screens.spec.ts`: axe-core accessibility rules (WCAG 2.2 A and AA) on 27 pages, seven pages at 375 to 1920 px, no sideways scroll at 320 px, keyboard focus, empty, permission-refused and phone-menu states; with `E2E_SHOTS` it writes the screenshot matrix (`docs/images/screens`)
- Floor map stations are named starting with what they show ("CUT 2 batches, Cutting"), so speech input can use the visible text; distance labels have a halo so they read over the aisle lines
- A permission refusal no longer offers "Try again"; it suggests asking an administrator. Export buttons are shown only to people who may download that list
- The sidebar keeps its colour on long pages and fits all six groups on a 900 px-high screen
- Dev dependency: @axe-core/playwright 4.14.1 (MPL-2.0)

- Control Tower pages in the web app: the sidebar is grouped (Overview, Commercial, Operations, Quality, Intelligence, Administration); the overview adds FactoryTrack's and VisionQC's key figures, each with its definition, data mode and read time, and says Unavailable or Not permitted rather than showing zero; **Timeline** (`/timeline?order=` or `?batch=`) lists what happened to an order or batch in each application, oldest first, with links to each record; **Alerts** (`/alerts`) gathers set-aside events, floor alerts, ledger rejections, overdue orders and quality backlogs, most severe first, to acknowledge or resolve with a note; **Health** (`/health`) shows each service's readiness, delivery backlog and every reader and station, with anything not checked shown as unknown; Approvals adds what waits in the other services
- API: `GET /api/v1/kpis` and `GET /api/v1/timeline` in FactoryTrack and VisionQC; in TextileFlow `GET /api/v1/control/timeline`, `/control/alerts`, `/control/health`, `POST /api/v1/control/alerts/state` (new permission `alert.ack`) and `GET /api/v1/exports/{orders|materials|invoice-matches|audit}`
- TextileFlow migration 0014: `alert_state`, append-only, the record of who acknowledged or resolved an alert
- CSV exports on Orders, Inventory, Invoice matching and Audit trail: a cell a spreadsheet would run as a formula gets a leading apostrophe; each export needs the permission of its screen, stops at 5,000 rows and says so, and is audited
- Browser tests save full-page pictures when `E2E_SHOTS` names a folder (`e2e/control.spec.ts`)

- `make journeys` (`scripts/journeys.py`): journeys A to G through the three services' APIs on fresh databases (ports 8012, 8022, 8032), one correlation id per journey, expected and actual for every step, written to `docs/validation/JOURNEYS.md`. The runner delivers events with the relay's own code, so journey E stops FactoryTrack while an event waits, stops the relay between sending and marking, fails a transaction before commit, and lets an event go dead before an administrator replays it
- Trace: `GET /api/v1/integration/trace/{correlation_id}` in each service (permission `integration.read`) lists the events sent and received under one correlation id, with outcomes and repeats, and the audit entries. TextileFlow migration 0013 and FactoryTrack migration 0008 add `inbox_event.correlation_id` and `repeats`; a repeated delivery is now counted, still applied never again
- FactoryTrack records TextileFlow's answer to a hold or release as IGNORED (it was NO_MATCH, which read as a lost reference)
- `make reset` refuses unless every application database is this project's local PostgreSQL and the mode is not FACTORY_PILOT
- `scripts/dev.py`: the browser tests and the journeys share one setup of isolated databases (`isolated`)

- Reconciliation (`/reconciliation`; `GET /api/v1/integration/reconciliation`, permission `integration.read`): TextileFlow reads FactoryTrack's and VisionQC's records through their new `GET /api/v1/reconciliation/source` routes, as the signed-in person, and compares eight things: floor movements and lineage changes against the ledger's answers, rejections against holds on the floor and in the ledger, TextileFlow's copies of batches, inspection decisions and orders, raw material labelled on the floor against the ledger, and reservations against free raw stock. Answers newer than 10 minutes count as waiting; a source that cannot be read is shown as Unavailable, never as zero. Each discrepancy says what to do, in the application that owns the record. The page changes nothing
- FactoryTrack: a person with quality rights can hold a batch for a rejection the floor missed (`POST /api/v1/batches/{code}/hold`, with the inspection and a reason), the compensating step for a lost or misapplied review. It is audited and sent as `quality.batch.quarantined`; a batch already on hold records the extra inspection. The reconciliation report links each missed hold to the batch page with the inspection filled in
- FactoryTrack's demo rolls in the raw store now name MAT-011 and MAT-003, materials both the small and medium TextileFlow datasets hold in raw stock; MAT-005 and MAT-009 had none, which the reconciliation reported. Existing demo databases keep the old rows

- Material genealogy (FactoryTrack migration 0007, `factorytrack/genealogy.py`): split a batch into new labels, merge like batches, use batches at a production station with or without labelling what was made, record rework scrap, ship from dispatch. Every change is an append-only lineage event with IN and OUT quantities; a batch's quantity is always its lines' total. `GET /api/v1/genealogy/check` verifies conservation, one creation per batch, the entries each operation allows, closed states and the absence of cycles. Batches that are gone take states SPLIT, MERGED, CONSUMED or SHIPPED; a scan of their label is kept as GONE and moves nothing; a move by hand or a transport task for them is refused
- Contracts `material.split`, `material.merged`, `material.consumed` v1; `inventory.observation.decided` gains optional `lineage_id`. TextileFlow decides them (split and merge change no stock: the ledger keeps material by location; use is covered only for an order in production) and FactoryTrack shows the answer on each line (`lineage_posting`)
- TextileFlow migration 0012: `floor_batch.received_as`, so a hold on a part split from a received roll finds the roll's goods receipt and quarantines the part's quantity
- Batch page: "Made from and became", the quantity line by line with TextileFlow's answers, and forms for each change; floor page: the genealogy check and the latest changes

- Reinspection (VisionQC migration 0003): a reviewer can answer "Inspect again first" (`REINSPECT`), which emits no event and leaves any hold in place; a rejected or reopened item can be inspected again from its page, and the new inspection names the one it repeats (`reinspection_of`), takes its batch and order, and leaves the first unchanged. `quality.review.completed` gains optional `reinspection_of`. An accepted reinspection does not release a hold in FactoryTrack
- Station health: replay clients and cameras report with `POST /api/v1/stations/{code}/heartbeat`; stations show Online, Offline (nothing for 2 minutes, `VISIONQC_DEVICE_ONLINE_SECONDS`) or Never seen. The replay client sends one before and after each run
- Model versions: `GET /api/v1/models` lists fitted versions and how many inspections each scored; an administrator (new permission `quality.model`) switches the version in use with a reason, after it loads; the switch is audited and inspections keep the version that scored them
- Vision evaluation: blur, noise, brightness and uneven light at several strengths, with defects caught and good images proposed for rejection at each
- Browser tests use their own copy of the model folder (`.data/visionqc-e2e-models`), so switching versions in a test does not change the demo's model

- Transport tasks and a virtual fleet (`/floor/transport`, `/api/v1/transport/...`, FactoryTrack migration 0006): a task goes QUEUED, ASSIGNED, PICKUP, IN_TRANSIT, DELIVERED, COMPLETED or is cancelled with a reason before loading; every step names the next state and the record version, so a repeated or skipped step is refused; history is append-only and audited. Dispatch by a person (MANUAL) or to the nearest idle vehicle with the charge for the job and the trip to the charger. Vehicles are virtual: charge and position change only when a step is reported. New permission `floor.transport`
- Transport simulation engine `transport-sim-2`: MANUAL (people with trolleys) and OPTIMISED (OR-Tools linear sum assignment with a credit for waiting) besides FIFO and NEAREST; docks per station, due times, lateness, starvation, work in progress and distance measures; replay of one seed on the floor map from the simulator's trace (`GET /api/v1/simulations/{id}/trace`), with play, pause, reset, clock and seed. Runs of the older engine show their figures but cannot be replayed
- Fixed: saved simulations now keep the policy order (`order`); PostgreSQL's JSONB reorders object keys, so the page could take the wrong policy as the baseline
- `make lint` runs mypy without its incremental cache, which twice reported a module missing after files were added
- Dependency: FactoryTrack now uses OR-Tools (already used by TextileFlow)

- Device readings over MQTT (FactoryTrack migration 0005): `make mqtt-setup` installs the amqtt broker (MIT) into `.tools/mqtt`, and `make start` then runs it on 127.0.0.1:18830 with the ingestion worker (`python -m factorytrack.mqtt`). Each reader logs in with its own credential and may publish only under its own topic; reads are stored before the broker is answered, a repeated event id changes nothing, and messages that change nothing are kept with the reason. `python -m factorytrack.devices --mqtt mqtt://127.0.0.1:18830` sends the virtual readers' scans this way
- Dependency: paho-mqtt 2.2 (EPL-2.0 or BSD-3-Clause), the MQTT client
- Event delivery (`/delivery`; `GET /api/v1/integration/delivery` and `POST /api/v1/integration/delivery/{event_id}/replay` in TextileFlow, VisionQC and FactoryTrack): events waiting, being retried and set aside, the oldest waiting, and the time from writing an event to its delivery; an administrator can put a set-aside event back in the queue, with a reason that is audited. Permissions `integration.read` (owner, administrator, auditor) and `integration.replay` (administrator)
- The relay lengthens each retry wait by up to 25 %, fixed per event, so events that failed together do not retry together
- A physical hold moves stock: when FactoryTrack holds a received roll after a person rejected its inspection, TextileFlow moves the roll's quantity from RAW or WIP to QUARANTINE once, attributed to FactoryTrack, and names the orders whose reserved material is now short. It refuses, with the reason, when no goods receipt carries the batch, the ledger holds less, or the unit differs. A release on the floor leaves the stock in quarantine until a disposition is approved
- Contract: `quality.batch.quarantined` and `.released` gain optional `material_ref`, `quantity`, `uom` and `station_kind`; `inventory.observation.decided` also answers holds and releases and gains `affected_orders`
- Floor observations decided by the stock owner (TextileFlow migration 0011, FactoryTrack migration 0004): TextileFlow judges each `material.received` and `material.moved` once against its receipts, orders and ledger locations, stores the decision (`floor_observation`, append-only) and answers with `inventory.observation.decided`; FactoryTrack keeps the answer (`movement_posting`, append-only) and shows Pending, No effect, Posted, Rejected or Not sent on each movement. Rejections, with what to do, are listed under Inventory > Floor observations. No floor observation changes the ledger yet; physical quarantine will be the one that does
- Contract: `inventory.observation.decided` v1; `material.received` and `material.moved` gain optional `movement_id`, `material_ref`, `station_kind`, `from_kind` and `to_kind`
- FactoryTrack's demo batches use TextileFlow's material codes (MAT-005, MAT-009, MAT-002, MAT-012) instead of codes TextileFlow did not know; batch registration has a Material field
- "Ask the records" (`/copilot`, `api/copilot.py`): eight read-only tools (order status with the facts that put delivery at risk, late orders, material position, quarantine, supplier performance, invoice matching, production plan, inspections), each limited to the roles that may read its records and returning its sources and caveats; they run without a model. In FULL_AI mode the local model chooses up to three tools and writes the answer, which is withheld unless it cites the results and every number in it comes from them
- AI runs record the pinned local model's name (`TEXTILEFLOW_LLM_NAME` for other servers) instead of the server alias `default_model`
- `scripts/evaluation/evaluate_copilot.py` and [its report](evaluations/textileflow/copilot.md)
- Production planning (`/planning`, `api/planning.py`, `services/planning.py`, `planning/scheduler.py`, migration 0010): every approved order planned three ways (OR-Tools CP-SAT, earliest due date, first in first out) through cutting, sewing on a capable line and finishing, with changeovers, downtime and supplier arrival dates; each plan checked against every constraint and stored with its inputs; approval by `plan.approve`; release refused if an order changed since planning, and announced as `production.order.released`. Nothing starts production by itself
- Procurement (`/procurement`, migration 0009): shortages count quantities still due on open supplier orders; supplier ranking by price, lead time, acceptance and on-time history with adjustable weights; requisitions approved by a second person create an internal supplier order that GarmentOS never sends; goods receipts go to quarantine until a different person records the inspection
- Quarantine disposition (migration 0008): release, supplier return or write-off, each approved by a second person; transfers out of quarantine are refused
- Fixed, from the audit: an order with finished pieces cannot be cancelled (P2-2); stock leaves quarantine only through an approved disposition (P2-3); only the requester and those who may decide can comment on an approval (P3-2)
- Contracts: `procurement.requested`, `procurement.approved`, `production.schedule.created`, `production.order.released` v1
- Dependency: OR-Tools 9.15 (Apache-2.0)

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

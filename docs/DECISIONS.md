# Decisions

The complete specification is in [MASTER_SPEC.md](MASTER_SPEC.md). The first slice was built from a partial copy (sections 6 to 24 of an earlier numbering), so some early choices were assumptions. The table below records each choice, what the master specification says, and whether the code now matches it.

## Stack

| Choice | Reason | Matches the master spec |
|---|---|---|
| Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2.1, Alembic, pytest | Named in section 3 | Yes |
| React 19, TypeScript, Vite 8, Tailwind 4, React Router 8, TanStack Query 5 | Named in section 3. The first slice used Next.js; it was migrated on 23 December 2026 with the same pages and tests | Yes |
| PostgreSQL 16 with pgvector | Named in section 3. pgvector is installed but unused until retrieval (M3) | Yes |
| One database and one non-superuser login role per application | Section 3 allows separate schemas or databases with ownership permissions. Separate databases make "no direct cross-application writes" a permission, not a convention | Yes |
| Monorepo layout of section 3 | Created as the folders are needed. Empty placeholder folders for unbuilt applications are not committed | Partly: VisionQC, FactoryTrack and Control Tower folders do not exist yet |
| uv workspace and `uv.lock`; npm with `package-lock.json` | Reproducible installs (section 2) | Yes |
| Makefile over `scripts/dev.py` | Section 12 lists the commands. Python holds the logic, so it also runs where `make` is missing | Yes |

## Build or buy

| Need | Chosen | Rejected | Reason |
|---|---|---|---|
| Local PostgreSQL without Docker | Binaries from the `pixeltable-pgserver` wheel, run by `scripts/dev.py` | Docker, Homebrew | Neither was installed on the development machine. Nothing outside the project folder changes. Compose uses the official `pgvector/pgvector:pg16` image instead |
| PDF text and tables | pdfplumber | Paid document APIs | Local, and reads digital files correctly |
| OCR | RapidOCR (ONNX Runtime), optional extra | Tesseract, cloud OCR | Installs with pip and keeps documents on the machine. It often drops spaces, so a person confirms scanned values |
| Password hashing | Argon2 (argon2-cffi) | Custom code | Established library |
| Field extraction | Deterministic rules | Language model first | Repeatable, free and testable. Section 5.2 asks for schema-validated LLM extraction "when appropriate"; that comes with the provider in M3 |
| Email checks on forms | A simple pattern | `email-validator` dependency | Only shape matters here; nothing is sent |

## Domain

| Decision | Reason |
|---|---|
| Products are T-shirts, polo shirts, sweatpants and hoodies (section 4) | The first slice also had woven garments; they were removed |
| Medium dataset has 200 SKUs: 50 styles with 4 colour and size variants each | Section 4 says "200 SKUs". The first slice read the older wording as 200 products |
| Knit fabric is bought and issued in KG; thread and elastic in M; cartons in CTN; everything else in PCS | Units are explicit on every material and never converted (section 4) |
| Exchange rates are a table of fixed demo rates (USD, EUR, GBP, BDT), marked as synthetic | Section 4 asks for explicit BDT/USD rates. Live rates would make the demo drift |
| `factory.timezone` (default `Asia/Dhaka`) controls display; storage is UTC | Section 4 |
| The demo clock is fixed (`factory.business_date`, 15 December 2026) | Figures do not drift as real time passes. The header says so |
| `invoice_no` is not unique | A duplicate supplier invoice must be stored before it can be flagged |
| Rework: `QUALITY_CONTROL -> IN_PRODUCTION`, reason required, no stock movement | Section 5.1 asks for legal rework transitions. Pieces stay booked as finished goods and are reworked in place |
| No cancellation after quality control | Finished goods exist by then; disposing of them needs a stock decision this workflow does not model |
| A bill of materials cannot change while orders of that product hold reserved or issued material | Those reservations were sized from the current bill. Orders that have not checked materials yet use the new bill |
| Generated orders get a 3% material allowance; the monthly surplus is sold as a stock lot | Keeps the generated ledger plausible without stock piling up forever |

## Stock ownership

Section 4 makes FactoryTrack the owner of physical movements and the stock ledger. FactoryTrack does not exist yet. Until it does, TextileFlow uses the **standalone local adapter** that section 5.3 allows: its own append-only ledger, reached only through `services/stock.py` and labelled in the session, API and inventory page. A test stops other modules importing the ledger directly.

When FactoryTrack is built (M6), a second adapter will read balances from its API or a projection and send it movement requests. TextileFlow will then stop writing physical movements, and its local ledger will be retired by a migration that replays nothing: the demo data will be loaded into FactoryTrack instead.

## Operating modes

`TEXTILEFLOW_MODE` is `OFFLINE_DEMO`, `FULL_AI` or `FACTORY_PILOT`, shown in the page header and `/health`. Only `FULL_AI` calls the language model; in the other modes a model call returns `ai_off` (503) and nothing stands in for it. Handbook search works in every mode, since its embedding model is local and small. The offline demo needs no keys; search needs the 67 MB embedding model, which `make bootstrap` downloads.

## Scope: the faster option (22 December 2026)

The specification allows, when time is limited, "an honest TextileFlow MVP plus small VisionQC and FactoryTrack demos rather than three incomplete complex systems". The user chose this on 22 December 2026. The target is the minimum MVP of section 13, in this order:

1. TextileFlow AI: an OpenAI-compatible provider, a local open-weight model for offline use (download approved by the user), document retrieval with citations, and one bounded agent workflow with an approval gate and a run trace.
2. A small VisionQC: synthetic fabric images, a fitted anomaly model with a simple image-processing baseline, stored inspections and human review.
3. A small FactoryTrack: virtual scans and movement, and a SimPy simulation comparing two dispatch policies with fixed seeds.
4. Integration through the outbox: an order, a batch and an inspection result reaching the other applications, with idempotent consumers.
5. Demo script, audit report and an honest list of what was not built.

Supplier ranking, scheduling, forecasting, MQTT hardware paths, the full control tower and the ROI calculator come after, if at all. Each is listed in TASKS.md as not started.

## Local models (23 December 2026)

The user approved a model download of about 2 GB. Chosen for licence, size and Apple-silicon speed, and because neither is gated:

| Use | Model | Licence | Size | Revision |
|---|---|---|---|---|
| Chat | `mlx-community/Qwen3-4B-Instruct-2507-4bit`, served by mlx-lm 0.32.2 | Apache-2.0 | 2.28 GB | `50d42775` |
| Embeddings | `Qdrant/bge-small-en-v1.5-onnx-Q` (bge-small-en-v1.5, quantised), via fastembed 0.10.0 | MIT | 67 MB | `aa8f8b06` |

The application talks to any OpenAI-compatible `/v1/chat/completions` endpoint, at temperature 0. Only mlx-lm was tried.

## Agent replies as JSON, not tool calls

The dispute agent first used the server's tool calls. mlx-lm's tool-call parser raised `KeyError: 'arguments'` on 3 of 4 trial runs with this model. The graph now fetches the records and policy itself (fixed steps, no model choice), and asks the model for one JSON object in the reply text, which our code parses and checks. This leaves the model fewer choices, which suits a workflow that must be approved anyway.

## VisionQC (23 December 2026)

- **Synthetic fabric, not MVTec AD or AITEX.** Their licence and access terms were not checked, and the rules say to record them before any download. The generator paints holes, stains, broken yarn, slubs and oil spots on two knit and woven textures, plus a third texture kept out of fitting.
- **PatchCore** (Roth et al. 2022) on a frozen ImageNet ResNet-18, because it needs only good images, fits in seconds on CPU and gives a heat map. The backbone is `onnxmodelzoo/resnet18-v1-7` at revision `e7cb849a`, Apache-2.0, not gated. The onnx package cuts the graph at stages 2 and 3; OpenCV's DNN module could not return intermediate layers. A test checks the cut graph against the full one.
- **Two thresholds**, set on validation: send to review from the score that catches 95% of validation defects; propose rejection only above every good validation score. The model never rejects on its own; a second person decides.
- **One web app.** The fabric inspection screens are part of the TextileFlow web app, which proxies `/vqc` to VisionQC. This avoids a second login and a second build. VisionQC keeps its own database and API; it learns who the user is from TextileFlow's session API and maps TextileFlow roles to its own permissions (`quality.read`, `quality.inspect`, `quality.review`).

## FactoryTrack (23 December 2026)

- **Readers speak HTTP, not MQTT.** The faster option asks for virtual scans and movement; Mosquitto would add a broker to install and run for no change in what the demo shows. The scan contract (event id, schema version, time, label) is what an MQTT bridge would forward. Idempotency is by event id in the database, which MQTT's delivery guarantees would not replace.
- **Per-device credentials without a key table**: each reader's token is an HMAC of its factory and code under `FACTORYTRACK_DEVICE_SECRET`. Revoking one reader means rotating the secret for all; acceptable for simulated readers, not for real ones.
- **Location, not quantity.** FactoryTrack records where a batch is. The authoritative stock ledger stays in TextileFlow (its labelled standalone adapter) until it moves here; doing both at once would double-count.
- **Simulation design**: each seed draws one list of requests and one starting fleet, shared by every policy (common random numbers), so paired differences isolate the policy. The default load (3 vehicles, 36 requests an hour) was chosen after a first try at 60 an hour left the queue growing under both rules, which compares nothing useful.

## Integration (23 December 2026)

- **HTTP from a relay, not a message broker.** The faster option needs events to reach the other applications, not a broker. Each application already writes an outbox row in the same transaction as the change; a small relay posts those rows to the consumers' `/api/v1/events` and marks them published. Nothing new to install or run besides the relay. Kafka, NATS or MQTT could replace the HTTP post later without changing the outbox or the inbox.
- **At least once, applied once.** The relay may send an event twice (a reply lost after the consumer committed); the consumer's inbox table, written in the same transaction as the change, makes the second delivery a no-op.
- **Copies, not shared tables.** FactoryTrack keeps `known_order`; TextileFlow keeps `floor_batch` and `quality_result`. Each is read-only, updated only by events, and says it is a copy. No application reads another's database.
- **Last change wins, judged per record.** Orders by the event time, moves by the move time, holds and releases by the time FactoryTrack made them. An older event is recorded as stale. This assumes the producers' clocks agree, which holds on one machine. Reviews are not ordered at all: every rejection counts (changed after the audit, which showed a rejection of an older inspection being dropped as stale).
- **The hold goes through FactoryTrack.** VisionQC knows the inspection, FactoryTrack knows the batch. FactoryTrack decides whether a review changes the batch and announces the result, so TextileFlow shows what the floor actually did, not what VisionQC asked for.
- **A hold ends only by a release.** Accepting another image of a batch says nothing about the defect that was rejected, so it does not release the batch. A person with quality rights releases it with a reason, and the batch moves only to inspection until then. The synthetic quality manual asks for a second approver as well; that is not built (see the audit report, P2-7).
- **Matching counts earlier invoices** (rules version 3): billed quantity is cumulative per purchase order, so a re-bill under a new number or partial invoices above the receipt are caught. A repeated number is flagged as a duplicate and not counted again.

## Answer prompt history

`document_answer` v1 followed a planted instruction in 2 of 3 probes. v2 fenced each source and added indexing-time screening, but copied the prompt's example citation. v3 removed the example and requires at least three words besides citations. Every version was scored on the same 33 questions, so the scores are tuned to them.

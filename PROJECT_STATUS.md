# Project status

Last updated: 23 December 2026, on branch `dev`.

**Milestones M0 to M2 (TextileFlow vertical slice) meet their acceptance criteria below. Under the faster option chosen on 22 December 2026, three parts of the section 13 MVP are built and measured: TextileFlow AI (a local model, cited handbook answers, one approval-gated agent), a small VisionQC (a fitted anomaly model inspecting synthetic fabric images, stored inspections, human review) and a small FactoryTrack (virtual readers moving labelled batches, and a SimPy comparison of two dispatch rules). Order, batch and inspection events travel between the three applications** through each one's outbox, a relay and signed, idempotent consumers. An independent review ([AUDIT_REPORT](docs/AUDIT_REPORT.md)) found three P1 problems; all three are fixed and retested, and the open P2 and P3 findings are listed there.

**Against the section 13 minimum MVP, every item has evidence from this session (table below).** Outside that minimum, a lot remains: the control tower, scenarios A to D end to end, Docker and CI runs, ROI and the FDE documents. It is a portfolio demo on synthetic data, not a product.

## Section 13 minimum MVP

| Requirement | Evidence |
|---|---|
| Launch the documented demo | `make demo` / `make start`; [demo script](docs/DEMO_SCRIPT.md) |
| Upload a purchase order and approve a persisted record | `make demo-check` step 2; `e2e/order-flow.spec.ts` |
| One real bounded AI workflow and RAG with evidence, in FULL_AI | `make demo-check` with `make llm`: cited answer from the local model, checked correct by reading it. Dispute-draft agent: 19 of 20 drafts reached approval with the real model (earlier run, see below) |
| Inspect actual images with a fitted vision model | `make demo-check` step 5; `e2e/quality.spec.ts` |
| View stored inspection and review | Fabric inspection screens; `e2e/quality.spec.ts` |
| Track virtual movement | Device simulator, batch moves; `e2e/floor.spec.ts` |
| Reproducible simulation comparing policies | `make demo-check` step 7 (same seeds, identical results); [dispatch report](evaluations/factorytrack/dispatch.md), figures reproduced by the reviewer |
| Order, batch and inspection data through actual integration | `make demo-check` steps 4 and 6; `e2e/integration.spec.ts`; [contract](docs/architecture/INTEGRATION_CONTRACT.md) |
| Backend-generated metrics | `make demo-check` step 8: 8 metrics, each with definition and source |
| Core workflow tests pass | `make test` 259 passed; `make e2e` 21 passed, 2 skipped |
| Unimplemented and simulated parts identified | [KNOWN_LIMITATIONS](docs/KNOWN_LIMITATIONS.md), [AUDIT_REPORT](docs/AUDIT_REPORT.md), this file |

## Milestones (section 18 of the specification)

| Milestone | State | Evidence |
|---|---|---|
| M0 Environment, decisions, PRD, domain map, contracts, tracker | Done | [DECISIONS](docs/DECISIONS.md), [PRD](docs/business/PRD.md), [domain map](docs/architecture/DOMAIN_MAP.md), `packages/contracts`, this file and [TASKS](TASKS.md) |
| M1 Shared infrastructure, migrations, seed, auth, UI shell | Done for TextileFlow | TextileFlow Alembic 0001 to 0006; deterministic generator; 10 roles; Vite shell with mode and time zone. One database and role per application |
| M2 TextileFlow slice: upload, extraction, review, approval, requirements, standalone stock adapter, dashboard, real browser and API tests | Done | Python and browser tests, below |
| M3 TextileFlow AI | Part done | Invoice matching ([report](evaluations/textileflow/matching.md)); local model behind an OpenAI-compatible setting; hybrid handbook search with role filters ([report](evaluations/textileflow/retrieval.md)); cited answers ([report](evaluations/textileflow/answers.md)); a LangGraph dispute-draft agent with approval and run traces ([report](evaluations/textileflow/agent.md)). Not built: supplier ranking, requisitions, copilot with typed tools, other workflows, scheduling, forecasting |
| M4, M5 VisionQC | Small demo done | Own service, database and role (`apps/visionqc`); PatchCore on a pretrained ResNet-18 and a local-statistics baseline, fitted and scored on generated fabric images only ([report](evaluations/visionqc/vision.md)); stored inspections, heat maps, review by a second person; a replay client with an offline queue. Not built: real or public datasets (licences of MVTec AD and AITEX not checked), MQTT and edge devices, per-fabric models. A person's rejection holds the batch in FactoryTrack and shows on the TextileFlow order, but does not move TextileFlow stock to quarantine |
| M6, M7 FactoryTrack | Small demo done | Own service, database and role (`apps/factorytrack`); layout file and NetworkX paths; virtual readers with their own credentials; append-only movements; late, repeated and unknown reads kept and shown; SimPy transport simulation comparing FIFO and nearest-pair dispatch with fixed seeds ([report](evaluations/factorytrack/dispatch.md)). Not built: the authoritative stock ledger (TextileFlow keeps its own), MQTT, QR images, genealogy, vehicle task screens, OR-Tools assignment |
| M8 Integration and control tower | Integration part done | Relay per application with retries and dead letters; events signed with a shared secret and checked against their publisher; consumers in TextileFlow and FactoryTrack that apply each event once and ignore older ones ([contract](docs/architecture/INTEGRATION_CONTRACT.md)). Not built: control tower, scenarios A to D end to end, a screen for dead events, procurement and stock events |
| M9 Security, resilience, CI, deployment, ROI | Partly | Commands, backups and permissions exist; CI and Docker never run; no ROI calculator |
| M10 Documentation, demo scripts, audit | Partly | [Demo script](docs/DEMO_SCRIPT.md) and `make demo-check`; [audit report](docs/AUDIT_REPORT.md). Not built: the 3, 5 and 15 minute scripts, case study, learning guide, interview questions |

## Last verified, 23 December 2026

| Command | Result |
|---|---|
| `make lint` | ruff clean, mypy: no issues in 83 files (now including `packages/integration` and `scripts/relay.py`). Exit 0 |
| `make test` | **259 passed** on PostgreSQL 16.15 with pgvector 0.8.7 (4 workers, 65 s), TypeScript check clean. By suite: TextileFlow 154, FactoryTrack 57, VisionQC 25 (several run a small fitted PatchCore model), demo data 13, contracts 5, integration package 5. Event tests cover signatures, routing, refused and repeated events, events out of order, holds and releases, and the relay's retries (the relay tests replace only the consumer's HTTP replies). Model replies in the TextileFlow AI tests are scripted; they test the checks, not the model |
| `make e2e` | **21 passed, 2 skipped** (Chromium), exit 0, after the audit fixes. Includes 3 fabric inspection tests against the real fitted vision model, 3 floor and simulation tests against the FactoryTrack service, and one test across all three services and the relay: a batch registered for an order, an image inspected, a person's rejection, the hold on the batch page and on the order, then a release with a reason reaching the order. The API is pinned to OFFLINE_DEMO; the 2 skipped are the FULL_AI tests |
| `make e2e-ai`, with `make llm` running | **2 passed** against the real local model: a cited answer and a refusal; a dispute drafted by finance, approved by the owner, invoice then disputed. Exit 0 |
| Web build | 442 kB JavaScript, 132 kB gzipped |
| `make evaluate` | Extraction: seeds 101 to 106, 990 documents: type 100%; digital purchase orders 100% of fields; scans 95.8% exact, 19.2% fully right ([report](evaluations/textileflow/extraction.md)). Matching, rules version 2: seeds 201 to 203, 8,229 invoices; the four labelled issue kinds each caught with 100% precision and recall ([report](evaluations/textileflow/matching.md)). Search: below |
| Handbook search (part of `make evaluate`) | 26 synthetic sections, 33 questions. Hybrid: Recall@1 90.9%, Recall@3 100%, MRR 0.955, p50 4.1 ms. Vector alone: Recall@1 97.0%, Recall@5 100%. Text alone: Recall@1 87.9%. 0 of 9 permission probes leaked ([report](evaluations/textileflow/retrieval.md)) |
| `make evaluate-ai` (real model, temperature 0) | Answers correct 31 of 33 by a literal scorer (one was a correct paraphrase); 6 of 6 unanswerable questions refused; 0 of 3 permission leaks; planted instruction followed 1 of 3 times without screening, 0 of 3 with it; p50 661 ms ([report](evaluations/textileflow/answers.md)). The prompt was revised three times against these same questions, so the numbers are optimistic |
| `scripts/evaluation/evaluate_agent.py` (real model) | 20 open discrepancies, 5 of each kind: 19 drafts reached approval, all on the first attempt; 1 failed the number check twice; p50 8.8 s, p95 12.7 s per run ([report](evaluations/textileflow/agent.md)) |
| `make fit-vision`, then `scripts/evaluation/evaluate_vision.py` | Generated fabric only (seed 7): test split of 72 good and 72 defective images. PatchCore: image AUROC 0.846, pixel AUROC 0.939, 98.6% of defects sent to review or rejection, 5.6% of good images proposed for rejection, but 66.7% of good images sent to a person. Baseline: AUROC 0.807, pixel 0.762, 94.4% caught. On an unseen twill texture PatchCore proposed rejecting every good image. p50 12.3 ms per image on CPU ([report](evaluations/visionqc/vision.md)) |
| `scripts/evaluation/evaluate_dispatch.py` (simulation, seeds 1 to 20) | 360 simulated shifts in 0.7 s; every request accounted for and in order in all of them. Base case (3 vehicles, 36 requests an hour): NEAREST cut the mean wait from 3.22 to 2.00 min (paired difference -1.22, 95% interval -1.81 to -0.63) and empty driving from 67.7% to 62.3%, but lengthened the longest wait from 15.2 to 21.5 min (+6.2, interval 0.9 to 11.5). Made-up layout and demand; no calibration ([report](evaluations/factorytrack/dispatch.md)) |
| `make demo-check` (API in FULL_AI, `make llm` running) | **8 passed, 0 skipped, 0 failed**, twice in a row. The first run failed its AI step: the handbook does not answer the question it asked, and the model said so instead of answering; the check now asks one the quality manual answers (answer correct, cites qua-1). In OFFLINE_DEMO the same check gives 7 passed and the AI step skipped |
| Independent audit | 3 P1 findings fixed and retested; 2 P2 fixed and 1 in part; 2 P3 fixed; 4 P2 (and the rest of that one) and 9 P3 open: [AUDIT_REPORT](docs/AUDIT_REPORT.md). Matching evaluation rerun under rules version 3: unchanged on the generated invoices |
| Integration on the demo stack (`make start`, relay running) | A new TextileFlow order reached FactoryTrack within 1 s; a FactoryTrack batch registered for it appeared on the order within about 1 s; a VisionQC inspection of that batch (score 1.099, sent to a person) and a quality inspector's REJECT put the batch on hold in FactoryTrack and on the TextileFlow order, each step within about 1 s. The hold event carried the review event's id as its cause and the same correlation id. Afterwards no outbox row was unpublished or dead in any application. The relay's first pass failed because it started before the APIs; its retry delivered everything 2 s later, and `start` now launches it last |
| Device simulator on the demo stack | 12 reads gave 12 moves; the repeated read, the late read and the unknown label were each recognised. A first version dated reads ahead of time, so a run soon after another was reported late; fixed and tested |
| Replay client on the demo stack | 40 test images sent twice: 40 inspections stored; the second run's 40 were recognised as already inspected |
| Invoice matching on the demo database | 2,754 invoices checked, 129 discrepancies, USD 162,920.08 open at risk (USD 200,496.09 under rules version 1, which counted overlapping issues twice) |
| Local models | Chat: Qwen3-4B-Instruct-2507, 4-bit MLX (Apache-2.0, 2.28 GB, 414 s to download). Embeddings: bge-small-en-v1.5, quantised ONNX (MIT, 67 MB, 13 s). Vision backbone: ResNet-18 v1, ONNX model zoo (Apache-2.0, 47 MB), run with ONNX Runtime on CPU. Served on 127.0.0.1 only; nothing leaves the machine |
| `make start`, `make stop` | Web and API answered; afterwards no process was left and ports 3010, 8010 and 54329 were free |
| `make backup`, then `make restore BACKUP=… DATABASE=textileflow_restore_check` | 34 tables, 196,811 rows identical (checked before migrations 0004 and 0005) |
| Docker images, Compose, GitHub Actions | **Never run** (no Docker on this machine, no remote) |
| Large dataset | **Never loaded** |

OCR median time per scan was 1.8 s in one evaluation run and 3.4 s in a later one, while the app and a browser ran alongside. Machine load affects it; neither run was isolated.

## Changed in this session

- **Invoice matching** (`services/matching.py`), stored results with finance review, and the Invoice matching page. Rules version 2 fixed a double count of amount at risk that was found by reading an agent draft.
- **Local AI.** `make models` downloads the two models into `.tools/models`; `make llm` serves the chat model with mlx-lm. `TEXTILEFLOW_MODE=FULL_AI` turns on model calls; in any other mode they return `ai_off` and there is no stand-in answer.
- **Handbook search** (`services/knowledge.py`, migrations 0004 and 0005): pgvector and full-text, fused by rank; departments filtered by role in SQL; sections that look like instructions to a model are held at indexing.
- **Cited answers** (`services/answers.py`) and the **dispute-draft agent** (`services/finance_agent.py`), both traced step by step in `ai_run` and `ai_step`. The draft needs approval by someone other than the requester, bound to a hash of the exact text; approval records a dispute and sends nothing.
- **Screens**: Handbook, AI runs with step traces and approval, and "Draft dispute with AI" in the invoice dialog.
- **VisionQC** (`apps/visionqc`): its own FastAPI service on port 8020 with its own database, role and Alembic migration. Generated fabric images with painted defects and masks (`garmentos_demo_data.fabric`); an image check that refuses blurred, dark, flat or small captures; PatchCore and a baseline; thresholds set on validation; inspections stored with the image, score, heat map and model version; a person other than the submitter confirms or overturns a proposed rejection. Sign-in is TextileFlow's: VisionQC asks TextileFlow's session API who the user is. Events `quality.inspection.completed` and `quality.review.completed` are written to its outbox.
- **Fabric inspection screens** in the TextileFlow web app (`/quality`), shown only to roles with quality rights.
- **FactoryTrack** (`apps/factorytrack`): its own service on port 8030 with its own database, role and migration. Stations come from `apps/factorytrack/layouts/knit-floor.json`. Virtual readers send scans with an HMAC credential per device; a scan at another station moves a batch, and repeated, late, same-place and unknown reads are stored but move nothing. Movements are append-only. Registering and moving write `material.received` and `material.moved` to its outbox. `python -m factorytrack.devices` plays the readers. A SimPy model runs a virtual fleet on the same layout under two dispatch rules; saved runs never touch operational tables.
- **Floor screens** (`/floor`, `/floor/simulation`): map, batches, alerts, reader health, batch history, and the simulation form and results.
- **Integration** (`packages/integration`, `scripts/relay.py`, TextileFlow migration 0006, FactoryTrack and VisionQC migrations 0002): each application's relay sends its outbox to the subscribers over HTTP, signed; each consumer keeps an inbox of event ids. FactoryTrack keeps a copy of TextileFlow's orders and holds a batch when a person rejects it in VisionQC; TextileFlow keeps copies of batches and inspection results. See [the contract](docs/architecture/INTEGRATION_CONTRACT.md).
- **Order page**: "On the floor" and "Fabric inspection" panels from those copies; the batch page shows the hold and the order's status.
- **Demo script** ([docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md)) and `make demo-check`, which walks the section 13 path through the APIs of the running demo.
- **Audit fixes** ([docs/AUDIT_REPORT.md](docs/AUDIT_REPORT.md)): every rejection holds a batch until a person with quality rights releases it with a reason (FactoryTrack migration 0003, TextileFlow 0007); a held batch moves only to inspection; the submitter may not decide on an image the model proposed to reject; invoice matching rules version 3 counts earlier invoices of the same order; document quantities and prices are checked against the order limits at review; the relay retries for about a day.

See [CHANGELOG](CHANGELOG.md).

## Continue from here

```sh
make demo     # http://localhost:3010
make test
make e2e
```

For the AI screens, in a second terminal: `make llm`, then start the API with `TEXTILEFLOW_MODE=FULL_AI make start`.

For fabric inspection: `make models` (once) and `make fit-vision`, then `make start` runs VisionQC as well. `.venv/bin/python -m visionqc.replay --limit 20` sends test images as a camera would.

For the floor: `make start` runs FactoryTrack too; `set -a; . ./.env; set +a; .venv/bin/python -m factorytrack.devices --steps 10` moves batches as the virtual readers would.

`make start` also runs the relay (`scripts/relay.py`; its log is `.data/logs/relay.log`).

**Next tasks** (see TASKS): the open P2 findings in the audit report, then the control tower and scenarios A to D, and running Docker and CI.

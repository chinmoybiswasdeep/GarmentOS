# GarmentOS

Software for running a knitwear garment factory: buyer orders, purchase order documents, materials, stock and approvals in one place. It is a portfolio project built around a fictional Bangladeshi factory that makes T-shirts, polo shirts, sweatpants and hoodies. **All data is synthetic**, and no real factory uses it.

GarmentOS is planned as three applications and a shared control tower ([specification](docs/MASTER_SPEC.md)). **TextileFlow's core and small VisionQC and FactoryTrack demos work today**, and they pass order, batch and inspection events to each other. The control tower does not exist yet.

| Application | Purpose | State |
|---|---|---|
| TextileFlow | Orders, documents, catalogue, stock, approvals, invoice matching, handbook answers | Core working (milestones M0 to M2), plus two AI workflows on a local model. No forecasting or scheduling yet |
| VisionQC | Fabric inspection with computer vision | Small demo: an anomaly model inspects generated fabric images; a person reviews proposed rejections. Not tried on real fabric |
| FactoryTrack | Material tracking, IoT simulation, digital twin | Small demo: virtual readers move labelled batches on a floor map; a SimPy model compares two vehicle dispatch rules. Readers and vehicles are simulated |
| Control tower | One view across all three | Not started |

![Overview page with order, delivery and margin figures, in offline demo mode](docs/images/overview.png)

## What works

- **Purchase order intake.** Upload a PDF, XLSX, CSV, text file or scan. TextileFlow reads it, checks every field against the catalogue, and asks a person about anything doubtful. A second person approves before an order exists.
- **Order lifecycle.** Thirteen states with enforced transitions, cancellation with a reason, rework from quality control, amendments with version history, and estimated gross margin per order.
- **Catalogue.** Create, edit and delete buyers, products, colour and size variants, bills of materials and supplier quotations. Every change is audited with before and after values; records in use cannot be deleted.
- **Stock.** Balances are sums of movements that the database refuses to edit or delete. Reservations, quarantine, counts and approved adjustments are built on it. The ledger is TextileFlow's **standalone local adapter**, labelled as such, until FactoryTrack owns stock.
- **Invoice matching.** Each supplier invoice is checked against its purchase order and the goods accepted: repeated numbers, prices above the order, quantities above what was received, charges not on the order, and totals that do not add up. Finance accepts or disputes each discrepancy with a reason. Nothing is paid or sent to a supplier.
- **Handbook answers (local model).** Search a synthetic factory handbook; each role sees only its departments. With the local model running, ask a question and get an answer that cites the sections it used, or a plain "not in the handbook".
- **Dispute drafts (local model).** From an invoice discrepancy, a LangGraph workflow drafts a note and a supplier letter from the records and the finance policy. Code checks its citations and numbers; someone other than the requester approves it, which records the dispute. Nothing is sent. Every model run is listed under **AI runs** with each step's input and output.
- **Fabric inspection (VisionQC).** Upload a fabric image, or replay a folder as a camera would. Blurred or blank captures are refused. A PatchCore model scores the rest and shows a heat map of where it looks wrong; a person other than the inspector confirms or overturns each proposed rejection. Trained and tested on generated images only.
- **Floor tracking (FactoryTrack).** A map of the floor with the batches at each station. Simulated readers report scans; a repeated, late or unknown read is kept and flagged but moves nothing. Movements cannot be edited.
- **Transport simulation.** Run a made-up shift of material requests on the same floor with a virtual vehicle fleet, under first-come-first-served and nearest-vehicle dispatch, on the same random seeds, and compare waits, empty driving and backlog with 95% intervals.
- **Events between the applications.** An order created in TextileFlow reaches FactoryTrack; a batch registered for it shows on the order; a person's rejection in fabric inspection puts the batch on hold on the floor and on the order. Each application writes events in the same transaction as the change, a relay delivers them signed, and the receiver applies each one once and ignores older ones. See the [integration contract](docs/architecture/INTEGRATION_CONTRACT.md).
- **Approvals.** Each covers one version of a record. If the record changes, the approval no longer counts.
- **Overview.** Every figure shows its definition, calculation, source and period, and links to its records.
- **Separation.** Ten roles, permissions checked on the server, one database and one non-superuser login role per application.

![A scanned purchase order next to the fields read from it](docs/images/review.png)

## Run it

You need `python3` (any 3.x), `make` and internet access the first time. Docker is not required: PostgreSQL runs from a Python package inside the project folder.

```sh
make bootstrap   # uv, Python 3.12, Node 26, packages and Chromium, all inside this folder
make demo        # database, migrations, about 200,000 demo rows, API and web app
```

Open http://localhost:3010. When it loads data, `make demo` prints the ten demo accounts (one per role, such as `merchandiser@demo.example`); they share the random `DEMO_PASSWORD` written to `.env`. `make stop` stops everything.

### Try the main flow

1. Sign in as `merchandiser@demo.example`. Under **Documents**, upload a `purchase_order` file from `datasets/synthetic/medium/documents`.
2. Check the highlighted fields, then select **Send for approval**.
3. In a private window, sign in as `factory.owner@demo.example` and approve it under **Approvals**.
4. Open the new order and select **Check and reserve materials**.

### Try the AI workflows

These run on this machine; no document or question leaves it.

```sh
make models                          # once: about 2.3 GB
make llm                             # in a second terminal; leave it running
make stop && TEXTILEFLOW_MODE=FULL_AI make start
```

Sign in as `finance.officer@demo.example` and ask a question under **Handbook**, such as "When are suppliers paid?". Under **Invoice matching**, open a discrepancy and select **Draft dispute with AI**. Then sign in as `factory.owner@demo.example`, open the draft from **AI runs**, and approve or reject it.

### Try fabric inspection

```sh
.venv/bin/python scripts/dev.py models --only vision   # once: the 47 MB backbone (make models fetches all three)
make fit-vision                              # about 10 s
make stop && make start              # starts VisionQC on port 8020 as well
```

Sign in as `quality.inspector@demo.example`, open **Fabric inspection** and upload an image from `datasets/synthetic/fabric/images/test`. Then sign in as `factory.owner@demo.example` to confirm or overturn the recommendation.

### Try the floor

```sh
set -a; . ./.env; set +a
.venv/bin/python -m factorytrack.devices --steps 10   # simulated readers move batches; needs `make start`
```

Sign in as `logistics.operator@demo.example` and open **Floor and movements**, then **Transport simulation** to run a comparison.

### Walk the whole path

`make demo-check` runs the MVP path through the APIs of the running demo and prints PASS, FAIL or SKIP for each step; [the demo script](docs/DEMO_SCRIPT.md) shows the same path on screen. It adds a few records each time.

### Commands

| `make …` | Effect |
|---|---|
| `setup` | Create `.env`, start PostgreSQL, migrate, load demo data if the database is empty |
| `start`, `stop` | Run or stop PostgreSQL, TextileFlow (port 8010), VisionQC (8020), FactoryTrack (8030), the web app (3010) and the event relay in the background |
| `demo-check` | Walk the MVP path against the running demo; see [the demo script](docs/DEMO_SCRIPT.md) |
| `seed SIZE=small` | Load a dataset into an empty database |
| `reset` | **Delete** all demo data and uploads and load again. Asks first |
| `test` | Python tests against real PostgreSQL, then the TypeScript check |
| `e2e` | Browser tests on their own database and ports, offline |
| `models` | Download the local chat model (2.28 GB, Apple silicon), embedding model (67 MB) and vision backbone (47 MB) into `.tools/models` |
| `llm` | Serve the chat model on 127.0.0.1:8090, in this terminal |
| `e2e-ai`, `evaluate-ai` | Browser tests and answer scoring with the real model; need `make llm` |
| `fit-vision` | Fit VisionQC's anomaly model on the generated fabric images (needs `make models`) |
| `lint` | ruff, formatting and mypy |
| `evaluate` | Score document extraction, invoice matching, handbook search and fabric inspection; writes `evaluations/` |
| `backup`, `restore BACKUP=…` | Dump and restore the database and uploads. Restore asks first, or restores beside the live data with `DATABASE=name`. Restore covers TextileFlow only |

## Measured results

Measured on an Apple M5 with 24 GB of memory, one user, synthetic data. These are software measurements, not factory results.

| Purchase orders from seeds held out from rule writing | Documents | Exact field match | Every field right |
|---|---|---|---|
| Digital files | 154 | 100.0% | 100.0% |
| Scanned images | 26 | 95.8% | 19.2% |

The digital score is high because the test files share three layouts with the files used in development. **It does not predict accuracy on a real buyer's documents.** Of the 21 wrong scan fields, 20 differ only in spaces or letter case, mostly buyer names, so a person confirms scanned values. See the [full evaluation](evaluations/textileflow/extraction.md) ([JSON](evaluations/textileflow/extraction.json)).

| Supplier invoices, seeds 201 to 203 (8,229 invoices; 387 carry 389 injected errors) | Precision | Recall |
|---|---|---|
| Each of: duplicate number, price above order, quantity over receipt, unsupported charge | 100% | 100% |

The rules and the injected errors were written by the same author, so this shows the rules catch those kinds of error, not how they would do on real invoices. See the [matching evaluation](evaluations/textileflow/matching.md).

| Generated fabric, test split (72 good, 72 defective) | Image AUROC | Defects caught | Good sent to a person |
|---|---|---|---|
| PatchCore | 0.846 | 98.6% | 66.7% |
| Local-statistics baseline | 0.807 | 94.4% | 66.7% |

The images and their defects come from the same author as the detector, and a texture the model had not seen made it propose rejecting every good image. See the [vision evaluation](evaluations/visionqc/vision.md).

## Limits

The main ones: only order, batch and inspection events are exchanged, and a rejected roll does not move TextileFlow's stock; there is no control tower; fabric inspection has only seen generated images; floor readers, vehicles and the simulated floor are made up; AI covers only handbook answers and dispute drafts, scored on a small synthetic handbook whose author also wrote the questions; no prediction or scheduling; stock is not yet owned by FactoryTrack, scans need a person, and the Docker files and CI have never been run. The full list is in [KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md).

## More

[Status](PROJECT_STATUS.md) · [Tasks](TASKS.md) · [Architecture](docs/architecture/ARCHITECTURE.md) · [Domain map](docs/architecture/DOMAIN_MAP.md) · [Product requirements](docs/business/PRD.md) · [Decisions](docs/DECISIONS.md) · [Integration contract](docs/architecture/INTEGRATION_CONTRACT.md) · [Changes](CHANGELOG.md)

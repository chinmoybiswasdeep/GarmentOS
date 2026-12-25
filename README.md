# GarmentOS

Operations software for a knitwear garment factory: buyer orders and their documents, materials and stock,
procurement, production planning, fabric inspection and tracking of material on the floor. It is a portfolio
project built around a fictional factory in Bangladesh. **All data is synthetic, no factory uses it, and the
floor devices, vehicles and cameras are simulated.**

![Overview page: orders, margin, line utilisation, and figures read from FactoryTrack and VisionQC](docs/images/screens/overview-1440.png)

Three applications, each with its own API and database, share one web app and exchange events:

| Application | What it does | Guide |
|---|---|---|
| TextileFlow | Orders, purchase order documents, catalogue, stock ledger, procurement, invoice matching, production planning, handbook answers, users | [guide](docs/guides/textileflow.md) |
| VisionQC | Fabric image inspection with an anomaly model, reviewed by a person | [guide](docs/guides/inspection.md) |
| FactoryTrack | Batches on a floor map, reader scans, lineage, transport tasks, dispatch simulation | [guide](docs/guides/floor.md) |
| Control Tower | Overview, alerts, timelines, health and approvals across the three, inside the web app | [guide](docs/guides/control-tower.md) |

## What works

- **Purchase order intake.** PDF, XLSX, CSV, text or a scanned image. Rules read the fields, every field is
  checked against the catalogue and arithmetic, a person resolves what is doubtful, and a second person
  approves before an order exists. Approvals bind to a record version.
- **Orders and stock.** Thirteen order states with enforced transitions, amendments with history, cancellation
  and rework. Stock is a sum of movements the database refuses to edit; reservations, quarantine with release,
  return or write-off by two people, counts and adjustments.
- **Procurement and planning.** Shortages against incoming supplier orders and safety stock, supplier ranking,
  requisitions that need approval, goods receipts with an inspection hold. Production schedules from OR-Tools
  CP-SAT compared with FIFO and earliest-due-date plans, approved before release. Nothing is sent to a supplier.
- **Invoice matching.** Each supplier invoice against its purchase order and receipts: repeated numbers, prices
  above the order, quantities above receipt, unordered charges, re-billing. Nothing is paid.
- **AI on a local model** (`FULL_AI` mode). Handbook answers with citations, limited to the departments a role may
  see; a LangGraph agent that drafts invoice disputes for another person to approve; a read-only copilot with
  typed tools across the three applications. Every run is stored with its steps. In the default
  `OFFLINE_DEMO` mode no model is called and the screens say so.
- **Fabric inspection.** PatchCore on a pretrained ResNet-18 scores each image and shows a heat map; blurred or
  blank captures are refused. A person other than the submitter confirms or overturns a proposed rejection.
  Model versions can be switched back. A replay client stands in for a camera.
- **Floor tracking.** Simulated readers report scans over HTTP or MQTT; late, repeated and unknown reads are kept
  and flagged. Movements are decided once by TextileFlow's ledger. Split, merge, consume and produce keep lineage
  with conservation checks.
- **Transport.** Transport tasks for a virtual fleet, and a SimPy simulation comparing first-come, nearest-vehicle
  and optimised dispatch on the same seeds with confidence intervals. No real vehicle is controlled.
- **Integration.** Each application writes events in the same transaction as the change; a relay delivers them
  signed; receivers apply each once. Failed events are set aside for an administrator to replay. A
  reconciliation report compares the three applications. Journeys A to G run as automated tests with trace ids.
- **Access.** Ten roles checked on the server, one non-superuser database role per application, data separated
  per factory, security headers, and a pilot mode that refuses to start on demo settings.

## Architecture

```mermaid
flowchart LR
  web[Web app<br/>React, Vite] --> tf[TextileFlow API] & vq[VisionQC API] & ft[FactoryTrack API]
  tf --> tfdb[(textileflow)]
  vq --> vqdb[(visionqc)]
  ft --> ftdb[(factorytrack)]
  tfdb & vqdb & ftdb --> relay[Event relay] --> tf & vq & ft
  tf -.-> llm[Local model server, optional]
  sim[/Simulated readers, replay camera/] --> ft & vq
```

Python 3.12, FastAPI, SQLAlchemy and Alembic, PostgreSQL 16 with pgvector; React 19 with TanStack Query; OR-Tools,
SimPy, NetworkX, ONNX Runtime, LangGraph; MQTT through amqtt and paho-mqtt. Details:
[architecture](docs/architecture/ARCHITECTURE.md), [integration contract](docs/architecture/INTEGRATION_CONTRACT.md),
[data dictionary](docs/architecture/DATA_DICTIONARY.md).

## Quick start

Tested on macOS on Apple silicon only. You need `python3`, `make` and internet access the first time. Docker is
not needed: PostgreSQL runs from a package inside the project folder.

```sh
make bootstrap   # uv, Python 3.12, Node, packages and Chromium, all inside this folder
make demo        # database, migrations, about 200,000 synthetic rows, then starts everything
```

Open http://localhost:3010. `make demo` prints the ten demo accounts (one per role, such as
`merchandiser@demo.example`); they share the random `DEMO_PASSWORD` written to `.env`. `make stop` stops
everything; `make help` lists every command.

Optional parts:

```sh
make models && make fit-vision                   # once: models (2.4 GB) and the fabric inspection model
make llm                                         # in a second terminal, for the AI features
make stop && TEXTILEFLOW_MODE=FULL_AI make start
```

Checks: `make lint`, `make test` (Python on PostgreSQL, then TypeScript), `make e2e` (browser),
`make journeys` (journeys A to G), `make demo-check` (the demo path against the running demo).
Compose files exist but have never been run; see [deployment](docs/operations/DEPLOYMENT.md).

## Demo journey

1. **Order intake.** As the merchandiser, upload a purchase order from `datasets/synthetic/small/documents`,
   resolve the flagged fields and send it for approval; the factory owner approves it.
2. **Material.** On the order, check and reserve materials; shortages appear under **Procurement**.
3. **Floor.** As the logistics operator, register a batch for the order and move it; the order shows it.
4. **Inspection.** Inspect a fabric image for that batch; a second person rejects it. The batch goes on hold in
   FactoryTrack and the order shows the hold.
5. **Logistics.** Run the transport simulation and compare the dispatch rules.
6. **Overview.** Each figure has a definition and a source, and links to its records.

The [demo script](docs/DEMO_SCRIPT.md) has the full steps and the AI part (which needs `make llm`).

## Evaluation

Synthetic data throughout, made by the same author as the rules and models; none of these figures predicts
results in a real factory. Full table, methods and dates: [EVALUATIONS.md](docs/validation/EVALUATIONS.md).

| Area | Result | Compared with |
|---|---|---|
| Purchase order extraction, layouts the rules know | Rules: 99.4% of fields, 88.3% of documents fully right | — |
| Purchase order extraction, four unseen layouts | Local model: 92.8% of fields, 5 of 40 documents fully right | Rules: 0% |
| Invoice matching | 100% precision and recall on 387 injected errors | — |
| Handbook answers | 31 of 33 correct, 6 of 6 unanswerable refused, no permission leak | — |
| Fabric inspection, 144 generated images | AUROC 0.846, 98.6% of defects caught | Local statistics: 0.807, 94.4% |
| Order delay risk | No advantage over a one-line rule shown | Rule on open sewing minutes |
| Event delivery | p95 0.98 s from commit to receiver, no duplicates applied | — |

## Limits

Synthetic data only; fabric inspection has seen only generated images and fails on an unseen texture; readers,
vehicles, cameras and the floor are simulated; no factory has used it; extraction by the model and the delay
forecast exist only in evaluations; the Compose stack and remote CI have never run; backups stay on the
machine. The full list: [KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md).

## Documentation

[Index of all documents](docs/README.md) · [Status](PROJECT_STATUS.md) · [Changes](CHANGELOG.md) ·
[Decisions](docs/DECISIONS.md) · [Threat model](docs/architecture/THREAT_MODEL.md) ·
[Runbook](docs/operations/RUNBOOK.md) · [Pilot plan](docs/business/PILOT_PLAN.md)

## Licence and attributions

No licence has been chosen for this code yet, so it is not licensed for reuse.

Models, downloaded by `make models` and not stored in the repository: Qwen3-4B-Instruct-2507, 4-bit MLX
conversion (Apache-2.0); bge-small-en-v1.5, ONNX (MIT); ResNet-18 from the ONNX Model Zoo (Apache-2.0). No public
dataset is used: every document, record and fabric image is generated by `packages/demo-data`. Licences of all
installed components are in [LICENCES.md](docs/validation/LICENCES.md).

# Architecture

Three applications, each with its own API, database and login role, and one web app that shows all three.
They exchange events through an outbox in each database and a relay; none reads another's tables. Solid
boxes run today; dashed boxes are simulated or not built.

```mermaid
flowchart LR
  user([Factory staff]) --> web[Web app<br/>React, Vite, TanStack Query]
  web -->|/api| tf[TextileFlow API<br/>FastAPI]
  web -->|/vqc| vq[VisionQC API<br/>FastAPI]
  web -->|/ft| ft[FactoryTrack API<br/>FastAPI]
  tf --> tfdb[(textileflow<br/>orders, stock ledger,<br/>procurement, finance, AI runs)]
  vq --> vqdb[(visionqc<br/>inspections, reviews)]
  ft --> ftdb[(factorytrack<br/>batches, movements,<br/>lineage, transport)]
  tf --> llm[Local model server<br/>Qwen3-4B, optional]
  vq --> onnx[PatchCore on ResNet-18<br/>ONNX, in process]
  tfdb & vqdb & ftdb --> relay[Event relay<br/>signed, retried, dead letters]
  relay --> tf & vq & ft
  cam[/Replay client<br/>stands in for a camera/] --> vq
  dev[/Simulated readers/] -->|MQTT| broker[MQTT broker<br/>amqtt, local] --> ft
  ft -.-> agv[Real vehicles, PLCs:<br/>not connected]
  classDef planned stroke-dasharray: 5 5
  class agv planned
```

TextileFlow keeps the stock ledger. FactoryTrack reports physical movements as events, and TextileFlow
posts each one once or refuses it with a reason, which FactoryTrack then shows. The Control Tower pages
are part of the web app. They read each application's API as the signed-in person, and when one cannot be
read they say so instead of showing zero. The contract is in
[INTEGRATION_CONTRACT.md](INTEGRATION_CONTRACT.md) and the tables in [DATA_DICTIONARY.md](DATA_DICTIONARY.md).

## Code map

| Path | Responsibility |
|---|---|
| `packages/contracts` | Event envelope and payload schemas. No business logic |
| `packages/integration` | Signing, the outbox relay, consumers that apply each event once, security headers and settings checks |
| `packages/demo-data` | Synthetic datasets, documents, fabric images and ground truth. No application imports it at run time |
| `apps/textileflow/backend/textileflow/services` | Business rules. Each function takes a `Context` holding the user, factory and transaction |
| `textileflow/services/stock.py` | The only way into physical stock |
| `textileflow/docintel` | Reading files and extracting fields. Knows nothing about the database |
| `textileflow/ai` | Model provider, handbook search, the dispute-draft agent (LangGraph) and the copilot's typed tools |
| `textileflow/planning` | Production scheduling with OR-Tools CP-SAT, and FIFO and EDD baselines |
| `apps/visionqc/backend/visionqc` | Image checks, PatchCore scoring, inspections, reviews, stations and model versions |
| `apps/factorytrack/backend/factorytrack` | Layout and paths (NetworkX), devices and MQTT ingestion, movements, lineage, transport tasks, the SimPy simulation (`sim/`), reconciliation |
| `apps/textileflow/frontend` | Web interface for all three applications and the Control Tower; browser tests in `e2e/` |
| `apps/*/tests` | API and service tests against real PostgreSQL |
| `scripts/dev.py`, `Makefile` | Setup, start, stop, seed, reset, test, evaluate, backup, restore, demo |
| `scripts/relay.py` | Runs the relay for all three applications |
| `scripts/evaluation`, `scripts/validation`, `scripts/roi` | Evaluations, checks (links, contrast, secrets, licences, Compose) and the ROI calculator |
| `infrastructure/` | Compose images and database setup; see [DEPLOYMENT.md](../operations/DEPLOYMENT.md) |

## Order lifecycle

```mermaid
stateDiagram-v2
  [*] --> DRAFT
  DRAFT --> VALIDATION_REQUIRED
  VALIDATION_REQUIRED --> APPROVAL_PENDING
  APPROVAL_PENDING --> APPROVED: second person
  APPROVAL_PENDING --> DRAFT: declined
  APPROVED --> PRODUCTION_READY: all material reserved
  APPROVED --> MATERIAL_PENDING: something is short
  MATERIAL_PENDING --> PRODUCTION_READY
  PRODUCTION_READY --> IN_PRODUCTION: material issued
  IN_PRODUCTION --> QUALITY_CONTROL: pieces booked
  QUALITY_CONTROL --> PACKAGING
  QUALITY_CONTROL --> IN_PRODUCTION: rework, reason required
  PACKAGING --> READY_TO_SHIP
  READY_TO_SHIP --> SHIPPED: stock leaves
  SHIPPED --> COMPLETED
```

Any state up to `IN_PRODUCTION` can also go to `CANCELLED`, with a reason. After quality control, finished goods exist, so cancellation is not offered; rework sends the order back to the line without moving stock. An amendment returns a submitted order to `VALIDATION_REQUIRED`. The rules are the `TRANSITIONS` table in `services/orders.py`.

## Document pipeline

```mermaid
flowchart TD
  a[Upload] --> b{Allowed type,<br/>by content?}
  b -- no --> x[Refused]
  b -- yes --> c{Same hash<br/>seen before?}
  c -- yes --> y[Point to the first upload]
  c -- no --> d[Read text and tables,<br/>OCR for images]
  d --> e[Find type and fields]
  e --> f[Check against catalogue,<br/>buyers and arithmetic]
  f --> g{Anything missing,<br/>wrong or doubtful?}
  g -- yes --> h[A person corrects or confirms] --> f
  g -- no --> i[Approval by a second person]
  i --> j[Check again] --> k[Order created]
```

A field is `VALID` only when business records or arithmetic support it. No confidence percentage is shown, because the OCR score is not a calibrated probability.

## Rules the design depends on

1. **One transaction per request, committed before the response is sent.** FastAPI commits after the response by default, so `api/deps.py` sets `scope="function"`.
2. **Stock is never stored, only summed.** Writers take a lock per item, so two withdrawals at once cannot overdraw it.
3. **Every movement has a unique key.** A retried request cannot move stock twice.
4. **Approvals carry a version.** The reviewer sends the version they saw. A mismatch marks the request stale and changes nothing.
5. **Ground truth stays out of the applications.** The loader reads only the `textileflow` folder of a dataset.
6. **Each application owns one database and one login role.** The role is not a superuser, cannot create databases or roles, and PUBLIC may not connect, so no application can open another's data. Only setup and tests use the administrator account.
7. **Times are stored in UTC** (`timestamptz`; a test fails on any column without a zone) and shown in the factory's zone, `factory.timezone`, default `Asia/Dhaka`.

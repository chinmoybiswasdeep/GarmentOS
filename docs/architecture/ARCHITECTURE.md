# Architecture

Solid boxes exist. Dashed boxes are planned.

```mermaid
flowchart LR
  user([Factory staff]) --> web[TextileFlow web<br/>React, Vite, React Router,<br/>TanStack Query]
  web -->|/api/v1, same origin| api[TextileFlow API<br/>FastAPI]
  api --> stock[Stock adapter:<br/>standalone local ledger]
  stock --> db
  api --> db[(PostgreSQL<br/>database textileflow,<br/>role textileflow)]
  api --> files[(Uploaded files)]
  api --> ocr[OCR, in process]
  db --> outbox[[Outbox table]]
  synth[Synthetic data generator] --> db
  outbox -.-> relay[Event relay]
  relay -.-> vision[VisionQC]
  relay -.-> track[FactoryTrack<br/>owns the stock ledger]
  stock -.->|when connected| track
  vision -.-> tower[Control tower]
  track -.-> tower
  api -.-> tower
  classDef planned stroke-dasharray: 5 5
  class relay,vision,track,tower planned
```

## Code map

| Path | Responsibility |
|---|---|
| `packages/contracts` | Event envelope and payload schemas. No business logic |
| `packages/demo-data` | Dataset, documents and ground truth. No application imports it at run time |
| `textileflow/services` | Business rules. Each function takes a `Context` holding the user, factory and transaction |
| `textileflow/services/stock.py` | The only way into physical stock. Today it is the standalone local ledger (`inventory.py`); later an adapter for FactoryTrack's API |
| `textileflow/docintel` | Reading files and extracting fields. Knows nothing about the database |
| `textileflow/api` | HTTP input, output and sessions |
| `apps/textileflow/frontend` | Web interface: Vite, React 19, React Router 8, TanStack Query 5, Tailwind 4 |
| `apps/textileflow/tests` | API and service tests against real PostgreSQL. Browser tests are in `frontend/e2e` |
| `scripts/dev.py`, `Makefile` | Setup, start, stop, seed, reset, test, evaluate, backup, restore, demo |
| `infrastructure/database/init` | Creates one login role and one database per application in the Compose PostgreSQL |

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

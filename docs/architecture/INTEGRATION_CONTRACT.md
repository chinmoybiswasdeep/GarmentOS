# Integration contract

Applications exchange data through versioned REST APIs and events. No application writes to another's database. The schemas are in `packages/contracts/garmentos_contracts/events.py`.

## Envelope

| Field | Meaning |
|---|---|
| `event_id` | UUID. A consumer stores it and ignores repeats |
| `event_type`, `schema_version` | Together they select the payload schema |
| `occurred_at` | Time with zone. Times without a zone are rejected |
| `producer`, `factory_id` | Who sent it, and for which factory |
| `correlation_id` | Shared by everything that follows from one request. Also in the audit trail |
| `causation_id` | The event that led to this one, if any |
| `entity_type`, `entity_id`, `payload` | What it concerns, and the details |

## Events and who receives them

All are version 1. Each producer writes the event to its own `outbox_event` table in the same transaction as the change, so an event exists if and only if the change was committed. Routing is in `packages/integration/garmentos_integration/routes.py`.

| Event | Producer | When | Received by, and what it does there |
|---|---|---|---|
| `order.created` | TextileFlow | A draft or document order is saved | FactoryTrack: keeps a read-only copy of the order (`known_order`), shown on batches for it |
| `order.approved` | TextileFlow | A second person approves | FactoryTrack: updates that copy |
| `order.updated` | TextileFlow | The status changes | FactoryTrack: updates that copy |
| `order.cancelled` | TextileFlow | An order is cancelled | FactoryTrack: updates that copy; a batch still on the floor for it raises an `ORDER_CANCELLED` alert |
| `material.requirement.created` | TextileFlow | Materials are checked for an order | No one yet |
| `inventory.updated` | TextileFlow | A stock movement is posted | No one yet |
| `invoice.reconciliation.completed` | TextileFlow | An invoice is matched | No one yet |
| `material.received` | FactoryTrack | A batch is registered at a station | TextileFlow: copies the batch (`floor_batch`), shown on its order |
| `material.moved` | FactoryTrack | A scan or a person moves a batch | TextileFlow: updates the batch's station |
| `quality.inspection.completed` | VisionQC | An image is scored or refused as unusable | TextileFlow: copies the result (`quality_result`), shown on the order |
| `quality.review.completed` | VisionQC | A person decides on an inspection | TextileFlow: adds the decision to that copy. FactoryTrack: a `REJECT` puts the named batch on hold (`QUARANTINED`) and is kept in its list of rejected inspections. An `ACCEPT` of another image does not release it; only a person with quality rights does (`POST /api/v1/batches/{code}/release`, with a reason) |
| `quality.batch.quarantined` | FactoryTrack | A review put a batch on hold | TextileFlow: marks the batch on hold on its order |
| `quality.batch.released` | FactoryTrack | A person released a held batch, with a reason | TextileFlow: clears the hold and shows the reason |

Only a person's review holds or releases a batch, never the model's recommendation alone. The hold event carries the review's `event_id` as its `causation_id` and keeps its `correlation_id`, so one request can be followed across all three applications.

Copies are read-only. Nothing a consumer receives changes the TextileFlow stock ledger or an order's status: `floor_batch` quantities are what FactoryTrack registered, not stock.

Other names from section 10 of [the master specification](../MASTER_SPEC.md) are listed in `PLANNED_EVENTS`. A producer cannot emit one until its schema exists.

## Delivery

- **Relay.** `scripts/relay.py` runs one relay per producer (`make start` starts it). Each reads only its own application's outbox, through that application's own database role, and posts each event to every subscriber's `POST /api/v1/events`. Rows are claimed with `FOR UPDATE SKIP LOCKED`, so two relays do not send the same row at once.
- **At least once.** An event is marked published only when every subscriber answered 2xx. A failure is retried after 2, 4, 8 … seconds, then every 5 minutes (min(2^attempts, 300) s after the last try). After 296 failed attempts, about 24 hours, the row gets `dead_at` and its `last_error`, and the relay stops trying; a person has to look at it. There is no screen for dead events yet.
- **Signed.** The body is signed with HMAC-SHA256 under `GARMENTOS_EVENT_SECRET` over `producer + "\n" + body` (headers `X-GarmentOS-Producer`, `X-GarmentOS-Signature`). A consumer refuses a bad signature (401), an envelope or payload that does not match its contract (422), and an event type sent by an application other than its publisher (422, `wrong_producer`). All three applications share one secret, so the publisher check is what stops one application from posing as another for a given event type.
- **Once only.** The consumer inserts the `event_id` into its `inbox_event` table in the same transaction as the change. A repeat answers 200 with `"duplicate": true` and changes nothing.
- **Out of order.** Each copy remembers what it last applied: the time of the latest order event, the time of the latest move, the time FactoryTrack last held or released a batch. FactoryTrack itself keeps every rejection of a batch, whatever order reviews arrive in. An older event is recorded with outcome `STALE` and changes nothing. An event about something the consumer does not hold is recorded as `NO_MATCH`.

Inbox outcomes: `APPLIED`, `STALE`, `NO_MATCH`, `IGNORED` (no handler for that type).

## Changing a schema

- Add an optional field: keep the version. Consumers ignore payload fields they do not know.
- Rename, remove or change the meaning of a field: add a new version and emit both until every consumer has moved.
- The envelope itself is strict. Unknown envelope fields are rejected.

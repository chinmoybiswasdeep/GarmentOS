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

## Events emitted today

All are version 1, produced by TextileFlow and written to `outbox_event` in the same transaction as the change. **Nothing publishes them yet.**

| Event | When |
|---|---|
| `order.created` | A draft or document order is saved |
| `order.approved` | A second person approves |
| `order.updated` | The status changes |
| `order.cancelled` | An order is cancelled |
| `material.requirement.created` | Materials are checked for an order |
| `inventory.updated` | A stock movement is posted |

Other names from section 10 of [the master specification](../MASTER_SPEC.md) are listed in `PLANNED_EVENTS`. A producer cannot emit one until its schema exists.

## Changing a schema

- Add an optional field: keep the version. Consumers ignore payload fields they do not know.
- Rename, remove or change the meaning of a field: add a new version and emit both until every consumer has moved.
- The envelope itself is strict. Unknown envelope fields are rejected.

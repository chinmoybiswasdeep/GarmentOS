# Systems study guide

For the owner of this project: what each part does, why it was chosen, how it connects, what it costs to run,
how it fails, how to choose a vendor for the real thing, and which specialist handles what. Integration and
operating decisions come first; algorithms are named, not derived.

| Subsystem | What it does here | Why this choice | Contract with the rest | Running cost (local demo) | How it fails | Real-world choice and specialist |
|---|---|---|---|---|---|---|
| PostgreSQL, one database per application | Holds every record; triggers keep ledgers append-only | One reliable store with transactions, row locks and pgvector for search | Each application has its own role and database; nobody reads another's | One process; tens of MB | Down: every request fails and changes nothing; disk full | Managed or on-site PostgreSQL; a DBA for backups and upgrades |
| TextileFlow API | Orders, documents, stock ledger, procurement, invoices, planning, sign-in | The record of commercial truth; other services ask it who is signed in | REST under `/api/v1`; events it publishes and consumes (`packages/contracts`) | ~300 MB memory | Single process saturates near 1.5 cores ([systems](../../evaluations/systems/systems.md)) | Often an existing ERP instead; integrate through its API |
| VisionQC | Scores fabric images, keeps them, records a person's review | Anomaly detection needs only good images to train | Publishes `quality.review.completed`; reads identity from TextileFlow | ~130 MB; 12 ms per image on CPU | Bad lighting, new fabric, a missing model | Machine-vision integrator for camera, optics, lighting |
| FactoryTrack | Batches, scans, holds, genealogy, transport tasks, simulation | The floor's physical truth, apart from the ledger | Publishes movements, holds, lineage; consumes orders and reviews | ~140 MB | Readers offline; late or repeated scans | RFID/QR site survey; WMS or MES vendors |
| Outbox, relay, inbox | Carries events between applications exactly once in effect | Works without a broker; survives crashes at any point | Signed envelopes, ids, correlation ids; retries with back-off; dead events replayed | One process; ~100 events a second by design | Relay down: events wait; secret mismatch: events refused | At scale, a broker or managed queue; the contract stays |
| MQTT broker | Device messages from readers | Standard for constrained devices; buffering on the device | Topic per device, password per device | Small | Down: readers keep what they could not send | Mosquitto or EMQX with TLS; network engineer |
| Web app (Control Tower) | One sign-in, every screen, cross-service views | One origin keeps the session cookie first-party | Proxies `/api`, `/vqc`, `/ft` | Static files | A service down shows Unavailable, never zero | Same pattern behind a reverse proxy with TLS |
| Local language model | Cited answers, tool-using questions, dispute drafts | Documents stay on the machine; no per-call cost | OpenAI-compatible HTTP on 127.0.0.1; refused if remote unless allowed | 2.3 GB of weights; ~0.7 s per answer, ~9 s per draft | Off: AI features say so; wrong reasoning with right numbers | Hosted models need a data-processing agreement; an ML engineer for evaluation |
| OR-Tools scheduling | Line plans against FIFO and earliest-due-date | Exact constraint solver, free | Reads orders and capacity; a plan is approved before release | Seconds per plan | Time limit gives "best found"; bad capacity data gives bad plans | Planner's acceptance matters more than the solver |
| SimPy simulation | Compares transport rules on a made-up floor | Discrete-event simulation with paired seeds | Scenarios in, measures and intervals out; changes no live record | Seconds | Assumptions, not a floor | Industrial engineer to model a real floor |

## Questions to ask about any part

1. Who owns the record, and who may only read it?
2. What happens to a change when the next system is down?
3. How would you know it was wrong, and who notices first?
4. What does it cost to run per month, and to leave?
5. Which part needs a qualified specialist, and who signs off safety?

## Reading order

[Architecture](../architecture/ARCHITECTURE.md), [integration contract](../architecture/INTEGRATION_CONTRACT.md),
[decisions](../DECISIONS.md), [threat model](../architecture/THREAT_MODEL.md), [runbook](../operations/RUNBOOK.md),
[evaluations](../validation/EVALUATIONS.md), [known limitations](../KNOWN_LIMITATIONS.md).

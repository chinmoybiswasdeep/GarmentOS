# Runbook

For whoever runs the GarmentOS demo stack on one machine (`make start`). Each entry gives the symptom, how to
confirm the cause, a safe fix, when to escalate, and how to check that the system recovered. "Tested" says
whether the recovery was exercised, and where.

Where things are:

| What | Where |
|---|---|
| Processes started by `make start` | `.data/run/<name>.pid`; logs in `.data/logs/<name>.log` (`api`, `visionqc`, `factorytrack`, `relay`, `web`, `mqtt`, `mqtt-ingest`) |
| Readiness (checks the database) | `http://127.0.0.1:8010/ready` (TextileFlow), `:8020/ready` (VisionQC), `:8030/ready` (FactoryTrack) |
| One page for all of it | **Health** (`/health`): each service's readiness, delivery backlog, readers and stations |
| Events between the applications | **Event delivery** (`/delivery`): backlog, failures and set-aside events per application, with replay |
| Cross-application differences | **Reconciliation** (`/reconciliation`) |
| Everything that needs a person | **Alerts** (`/alerts`) |
| Database | PostgreSQL on 127.0.0.1:54329, one database and one role per application |

Escalation: in the demo there is nobody to escalate to but the owner of the machine. In a pilot, name the
person for each row before starting; the table below says when a row stops being an operator's problem.

Never run `make reset` or `make restore` on data you did not create without asking its owner. Both refuse
in `FACTORY_PILOT` mode and against any database other than this project's local one.

---

## Database unavailable

- **Symptom.** Pages show "Unavailable"; requests that need the database answer 503 with code `database_unavailable` and a
  correlation id; `/ready` answers 503; logs show `database unavailable` with the driver's error.
- **Diagnose.** `curl -s 127.0.0.1:8010/ready`; then `.venv/bin/python scripts/dev.py setup` prints whether
  PostgreSQL is running on 54329. Check free disk (see *Low disk*).
- **Fix.** `make start` starts the database if it is down and runs migrations (a no-op when current).
  Nothing else is needed: each request is one transaction, so a request that failed changed nothing.
- **Escalate** if the database will not start, or reports corruption: stop, keep `.data/` as it is, and
  restore the last backup into a new database first (`make restore BACKUP=… APP=textileflow DATABASE=check`).
- **Verify.** All three `/ready` answer 200; **Health** shows READY; **Event delivery** backlog drains.
- **Tested.** 25 Dec, on a fresh copy of the project with its own PostgreSQL: the database stopped while
  the three services ran. All three `/ready` answered 503 `database_unavailable`, then 200 within a second
  of the database starting again, without restarting a service. Restore: `make restore-check`.

## A service is down (TextileFlow, VisionQC or FactoryTrack)

- **Symptom.** Its screens show "Unavailable"; **Health** shows it UNREACHABLE; other services keep working.
  VisionQC and FactoryTrack refuse every request while TextileFlow is down, because they ask it who is signed in.
- **Diagnose.** `.data/logs/<name>.log`; `curl` its `/ready`.
- **Fix.** `make stop && make start`. Events for the stopped service wait in the producers' outboxes and are
  retried with growing back-off; nothing is lost.
- **Escalate** if it fails again at start-up: in `FACTORY_PILOT` mode it names every unsafe setting it refuses.
- **Verify.** **Event delivery**: backlog returns to zero, no set-aside events. **Reconciliation**: no new findings.
- **Tested.** Journey E (`make journeys`): FactoryTrack stopped while an event waits, then restarted; the event
  was delivered once.

## Relay stopped or events not arriving

- **Symptom.** A change in one application does not show in another; **Event delivery** backlog grows.
- **Diagnose.** Is `.data/run/relay.pid` alive? Read `.data/logs/relay.log` for HTTP errors from a consumer.
- **Fix.** `make start` restarts what is not running. A relay that died between sending and marking an event
  sends it again; the consumer recognises the id and applies it once.
- **Escalate** if consumers answer 401: the event secret differs between services (`GARMENTOS_EVENT_SECRET`).
- **Verify.** Backlog zero; the trace for the business action (`/api/v1/integration/trace/<correlation id>`)
  shows the event sent and received.
- **Tested.** Journey E: relay stopped after sending, before marking; repeat counted, applied once.

## Set-aside (dead) events

- **Symptom.** **Alerts** lists set-aside events; **Event delivery** shows them with their last error.
- **Diagnose.** Read the last error. A consumer outage that outlasted about a day of retries is the usual cause;
  a contract error means a producer sent something the consumer refuses.
- **Fix.** After the cause is gone, an administrator replays the event on **Event delivery** with a reason.
  Same id, fresh retry budget; a consumer that already applied it ignores it.
- **Escalate** a contract error to whoever changed the producer: replaying will fail again.
- **Verify.** The event shows as sent; **Reconciliation** shows no difference for its record.
- **Tested.** Journey E: an event let go dead, then replayed by an administrator.

## MQTT broker down (device readings)

- **Symptom.** Floor readers stop reporting; **Health** shows readers last seen minutes ago.
- **Diagnose.** `.data/logs/mqtt.log`, `.data/logs/mqtt-ingest.log`; is `.data/run/mqtt.pid` alive?
- **Fix.** `make stop && make start`. The ingest worker reconnects by itself (waits grow from 1 to 30 s); the
  virtual readers keep what they could not send and send it later. Readers can also report over HTTP.
- **Verify.** Readers show recent readings; no reading appears twice on a batch's history.
- **Tested.** `test_the_worker_reconnects_after_the_broker_restarts` and
  `test_the_virtual_readers_publish_through_the_broker_and_keep_what_they_cannot_send` (FactoryTrack).

## Dashboard looks stale or shows zero

- **Symptom.** Overview figures do not change, or a figure is zero when it should not be.
- **Diagnose.** Each figure states its read time and source. "Unavailable" or "Not permitted" means it was not
  read, which is not zero. A real zero with recent activity points to events not arriving (see above).
- **Fix.** Reload; then follow *Relay stopped*. Figures are computed on each request; there is no cache to clear.
- **Verify.** The read time is now; **Reconciliation** agrees.
- **Tested.** Unit and browser tests of Unavailable and Not permitted (`e2e/control.spec.ts`).

## Approval stuck

- **Symptom.** An approval cannot be decided, or answers "changed since it was requested" (HTTP 409).
- **Diagnose.** Approvals bind to the record version they were requested on. If the record changed, the request
  is stale by design. If the button is missing, the person asking is the requester (who may not decide) or
  lacks the permission.
- **Fix.** Ask for approval again on the current version; have a different person with the right decide.
- **Escalate** if no one with the permission is available: that is an organisational decision, not a fault.
- **Verify.** The record's audit trail shows the decision on the current version.
- **Tested.** Approval tests in TextileFlow; journey G (an action on a changed record gets 409).

## Duplicate or out-of-order movement

- **Symptom.** A batch seems to have moved twice, or a reading is older than the batch's last move.
- **Diagnose.** The batch page lists every reading with its result: a repeated reading is kept as a repeat and
  moves nothing; a late reading raises an alert and is not placed in history; a reading of a label that is
  gone is kept as GONE.
- **Fix.** None for repeats. For a wrong location, move the batch by hand (audited) from the batch page.
- **Escalate** if **Reconciliation** shows a floor movement the ledger never answered.
- **Verify.** **Reconciliation** reports no difference for the batch.
- **Tested.** Device simulator run (validation report); FactoryTrack movement tests.

## VisionQC image or model missing

- **Symptom.** Inspections are refused with "no fitted model", or an inspection page cannot show its image.
- **Diagnose.** Is `VISIONQC_MODEL_DIR/current` present? Is the image under `VISIONQC_IMAGE_DIR`?
- **Fix.** `make models` (backbone), then `make fit-vision`. A missing image: restore the backup's
  `visionqc-images` archive (`make restore BACKUP=… APP=visionqc` replaces the whole application; ask first).
- **Verify.** A test image inspects (VisionQC page) and shows its heat map.
- **Tested.** `test_no_model_says_so` (VisionQC); image restore by `make restore-check` (files compared).

## Language model unavailable

- **Symptom.** AI answers say the model cannot be reached, timed out, or is off in this mode.
- **Diagnose.** `TEXTILEFLOW_MODE` must be `FULL_AI`; `curl -s 127.0.0.1:8090/v1/models` answers when `make llm`
  runs. A model URL on another machine is refused unless `TEXTILEFLOW_ALLOW_REMOTE_LLM=true`.
- **Fix.** Start `make llm` (macOS on Apple silicon). Everything else keeps working without it; no AI answer is
  invented in its place.
- **Verify.** A handbook question returns a cited answer.
- **Tested.** Unreachable and timeout paths in `test_answers.py`, `test_copilot.py`, `test_finance_agent.py`.

## Migration failed

- **Symptom.** `make start` stops at `alembic upgrade head` with an error.
- **Diagnose.** The message names the migration. Never edit a migration that has been applied.
- **Fix.** Take a backup first (`make backup`). Fix the cause (often a missing permission or a data value the
  new constraint refuses) and run `make start` again; Alembic applies only what is missing. To go back, restore
  the backup taken before the upgrade.
- **Escalate** to whoever wrote the migration if it fails on data, not on permissions.
- **Verify.** `/ready` answers 200 in all three services; `make test` passes on a copy.
- **Tested.** Not as a failure. Every migration runs from empty in each test database and in `make journeys`.

## Low disk

- **Symptom.** Uploads or inspections fail; PostgreSQL logs "No space left on device".
- **Diagnose.** `df -h .`; `du -sh .data/*` (backups, images, uploads and logs grow).
- **Fix.** Move old backups off the machine (they hold the whole database: keep them private), then delete
  only backups you made. Truncate logs in `.data/logs` after `make stop`.
- **Verify.** `make restore-check` still passes on the newest backup.
- **Tested.** No.

---

## After any recovery

1. All three `/ready` answer 200, and **Health** shows READY.
2. **Event delivery**: no backlog, no set-aside events.
3. **Reconciliation**: no new differences.
4. **Alerts**: acknowledge or resolve what the incident caused, with a note.
5. Take a backup (`make backup`).

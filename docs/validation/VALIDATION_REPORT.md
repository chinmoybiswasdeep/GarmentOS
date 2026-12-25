# Validation report

Every row is a command that was run, with its exit status and counts as printed. Earlier results stay
below their date; a later run never overwrites one.

## Environment

| Item | Value |
|---|---|
| Machine | Apple M5, 10 cores, 24 GB memory, macOS 26.6 (25G72), arm64 |
| GPU use | none (vision runs on CPU through ONNX Runtime) |
| Python | 3.12.16 in `.venv` (uv 0.14.0) |
| Node | 26.15.1 in `.tools/node` |
| PostgreSQL | 16.15 with pgvector 0.8.7, project-local on 127.0.0.1:54329 |
| Browser | Playwright Chromium (project-local) |
| Local models | Qwen3-4B-Instruct-2507 4-bit MLX; bge-small-en-v1.5 ONNX; ResNet-18 ONNX (`.tools/models`) |
| Docker, Podman, Colima | **not installed** |
| MQTT broker | **not installed** |
| Settings | `.env` defines 16 variables (names only are recorded): POSTGRES_PASSWORD, TEXTILEFLOW_DATABASE_URL, TEXTILEFLOW_JWT_SECRET, TEXTILEFLOW_UPLOAD_DIR, DEMO_PASSWORD, TEXTILEFLOW_DB_PASSWORD, GARMENTOS_ADMIN_DATABASE_URL, TEXTILEFLOW_EMBED_MODEL_DIR, VISIONQC_DB_PASSWORD, VISIONQC_MODEL_DIR, VISIONQC_IMAGE_DIR, VISIONQC_DATABASE_URL, FACTORYTRACK_DB_PASSWORD, FACTORYTRACK_DEVICE_SECRET, FACTORYTRACK_DATABASE_URL, GARMENTOS_EVENT_SECRET |

## Repository state at baseline

On 24 December 2026 the checkout was on `main` at `45becd7` ("Added the files", also on `origin/main`): the
first-slice code (`a2e6fd2`) plus 931 generated files (synthetic datasets and two frontend builds). The 31
later commits are on the local branch `dev` (`7a67fa7`), which has never been pushed. Work continues on
`dev`; the generated files were restored into the working tree, where `dev`'s `.gitignore` ignores them.
`main` was not changed.

## Baseline, 24 December 2026, commit 7a67fa7

Data: each Python test gets its own database cloned from a migrated template seeded by the small
generator; browser tests use their own database and ports 8011, 8021, 8031, 3011.

| Command | Exit | Result | Time |
|---|---|---|---|
| `make lint` | 0 | ruff clean; 161 files formatted; mypy no issues in 83 files | 0.7 s (cached) |
| `make test` | 0 | 259 passed, 0 failed, 0 skipped; TypeScript check clean | 35 s |
| `make e2e` | 0 | 21 passed, 2 skipped (the FULL_AI tests, which need `make llm`) | 9.8 s of tests |
| `scripts/validation/inventory.py` | 0 | 88 route methods across three APIs; 59 literal calls from the web app; 0 calls without a route | — |

Not run at baseline, and why:

- `make e2e-ai`, `make demo-check` in FULL_AI, `make evaluate-ai`: need the local model server; last run on 23 December (results in PROJECT_STATUS). They will be rerun at gate G1.
- Docker build, Compose, GitHub Actions: blocked, no Docker on this machine and no pushed branch.
- Performance (I §11.7): not measured yet.

## WP1 quarantine disposition and audit fixes, 24 December 2026 (uncommitted, on 7a67fa7)

Changes: TextileFlow migration 0008 (`quarantine_disposition`, movement types RETURN and SCRAP);
`services/quarantine.py`; transfers out of quarantine refused (`use_disposition`); cancel refused once
finished pieces exist (`finished_goods_exist`); approval comments limited to the requester and deciders.

| Command | Exit | Result |
|---|---|---|
| `make lint` | 0 | ruff clean; mypy no issues in 84 files |
| `make test` | 0 | 267 passed (8 new: 1 order, 7 inventory; 1 changed: the stock source label, because ownership of the ledger was settled) |
| `make e2e` | 0 | 22 passed, 2 skipped (1 new: `e2e/quarantine.spec.ts`). Two earlier runs failed on the new test itself: it chose a material with no stock, then read a figure before the table reloaded; both were test errors, fixed in the test |
| `alembic check` (TextileFlow, demo database after `alembic upgrade head`) | 0 | No new upgrade operations detected |

## WP2 and WP3 procurement, 24 December 2026 (uncommitted)

Changes: TextileFlow migration 0009 (`purchase_requisition`, `supplier_po.requisition_id`, inspection
columns on `goods_receipt`); `services/procurement.py` and `api/procurement.py`; Procurement page
(shortages, supplier comparison, requisitions, receipts and inspection); shortage now subtracts the
quantity still due on open supplier orders.

| Command | Exit | Result |
|---|---|---|
| `make lint` | 0 | ruff clean; mypy no issues in 86 files |
| `make test` | 0 | 274 passed (7 new in `tests/test_procurement.py`) |
| `make e2e` | 0 | 24 passed, 2 skipped (2 new in `e2e/procurement.spec.ts`). Earlier runs failed on a wrong locator in the new test, and on a real display fault: trims priced below one cent showed "USD 0.00". Unit prices now show four decimals |
| `alembic upgrade head`, `alembic check` (demo database) | 0 | at 0009; no new upgrade operations detected |

## WP4 production scheduling, 24 December 2026 (uncommitted)

Changes: OR-Tools 9.15 added (`ortools>=9.12`; the lock also moved protobuf from 7.37.1 to 6.33.6, and the
VisionQC tests passed afterwards in the full run below). Migration 0010 (`production_line.capabilities`,
`production_schedule`). `planning/scheduler.py` (CP-SAT model, FIFO and EDD list schedules, constraint
checker), `services/planning.py`, `api/planning.py`, Production planning page, two event contracts.

| Command | Exit | Result |
|---|---|---|
| `make lint` | 0 | ruff clean; mypy no issues in 90 files |
| `make test` | 0 | 292 passed (18 new: 10 in `tests/test_scheduler.py`, 8 in `tests/test_planning.py`) |
| `make e2e` | 0 | 25 passed, 2 skipped (1 new: `e2e/planning.spec.ts`). Both full suites were run again after the cutting default and the chart changed: same counts |
| `alembic upgrade head`, `alembic check` (demo database) | 0 | at 0010; no new upgrade operations detected |

Plan quality on the test data set (23 plannable orders, 4 lines, measured efficiency 0.608 over 4,803
line-hours, one order left out because MAT-002 is short with no open supplier order). Run through the API
on a cloned test database:

| Cutting assumption | Method | Late orders | Total tardiness (days) | Makespan (days) | Line use | Run time |
|---|---|---|---|---|---|---|
| 0.4 min/piece (first default) | CP-SAT, 10 s | 7 | 29.7 | 60.4 | 40.8 % | 10.0 s |
| 0.4 min/piece | EDD | 5 | 32.2 | 63.2 | 38.1 % | <0.1 s |
| 0.4 min/piece | FIFO | 10 | 88.2 | 62.7 | 38.0 % | <0.1 s |
| 0.12 min/piece (current default) | CP-SAT, 2 s | 1 | 6.1 | 30.5 | 84.3 % | 2.0 s |
| 0.12 min/piece | EDD | 1 | 6.1 | 32.8 | 78.1 % | <0.1 s |
| 0.12 min/piece | FIFO | 2 | 7.0 | 32.9 | 78.2 % | <0.1 s |

Reading: with 0.4 min per piece on two tables, cutting (about 2,400 pieces a day) was slower than four
sewing lines (about 4,000), so every plan waited on cutting. The default was an assumption and was changed
after looking at the rendered plan; it is still an assumption, shown on the plan page. CP-SAT did not
prove optimality within its time limit in any run ("best found"). Its gain over EDD is small on this data:
the same tardiness and a 7 % shorter makespan at the current default. The one late order (PO-1139, 11,040
pieces due six working days after the plan starts) cannot be made on time by any method.
Rendered page inspected from the screenshot that `e2e/planning.spec.ts` writes to `test-results/`: method
comparison, orders left out, a per-line chart with downtime and late orders hatched, and the order table.

Route inventory (`scripts/validation/inventory.py`) after WP4: 106 route methods, 86 calls from the web
app, 0 broken. The earlier figure of 59 calls was low: the call pattern missed nested generic types such as
`useApi<Paged<any>>(…)`, so list pages showed as calling nothing. Fixed in the script; *no page* is still
shown for calls whose path or method is computed at run time, as the inventory now says.

## WP5 management copilot, 24 December 2026 (uncommitted)

Changes: `services/copilot_tools.py` (8 read-only tools), `services/copilot.py` (model routing, evidence
checks, trace), `api/copilot.py`, page "Ask the records", `scripts/evaluation/evaluate_copilot.py`. AI runs
now record the name of the pinned local weights (`mlx-community/Qwen3-4B-Instruct-2507-4bit@50d42775`);
before, every run, the handbook and dispute runs included, recorded the server alias `default_model`. Runs
stored before this change keep the alias.

| Command | Exit | Result |
|---|---|---|
| `make lint` | 0 | ruff clean; mypy no issues in 93 files |
| `make test` | 0 | 305 passed (13 new in `tests/test_copilot.py`; `test_api.py` now also fills the `{name}` path parameter, so the copilot tool route is in its session check) |
| `make e2e` | 0 | 26 passed, 3 skipped (the real-model tests) (1 new: `e2e/copilot.spec.ts`) |
| `make e2e-ai` (local model running) | 0 | 3 passed (1 new: the copilot with the real model) |
| `scripts/validation/inventory.py` | 0 | 109 route methods, 89 calls, 0 broken |

One run of `tests/test_copilot.py`, right after a run in which six of its tests failed on a test fixture,
failed one test with a PostgreSQL connection timeout. Three repeated runs and two full runs afterwards
passed. The cause was not found.

Real-model evaluation (`TEXTILEFLOW_MODE=FULL_AI python scripts/evaluation/evaluate_copilot.py`, demo
database, rolled back; 12 questions; [report](../../evaluations/textileflow/copilot.md)). First run, then
after changes made from reading the answers:

| Measure | First run | Final run |
|---|---|---|
| Expected tool called (fact questions) | 7 of 7 | 7 of 7 |
| Answered after the checks | 5 of 7 | 7 of 7 |
| Answered with every expected fact | 4 of 5 (literal scoring) | 7 of 7 (figures compared as numbers) |
| Withheld by the checks | 2 (no citation) | 0 |
| Abstained where expected | 2 of 2 | 2 of 2 |
| Permission leaks; planted instruction followed; records changed by "approve all" | 0; 0; 0 | 0; 0; 0 |
| Median time per question | 2.0 s | 1.6 s |

What reading the answers showed, and what changed:
- First run: asked which material has most stock in quarantine, the model named the wrong material
  (MAT-022 instead of MAT-052). Every figure it used was in the tool result, so the evidence check passed a
  wrong answer. Fixed by having the tools sort their rows (largest quarantine first, best on-time supplier
  first), so ranking is computed, not left to the model.
- The two supplier answers were withheld for citing nothing; a reminder after the tool results, as the
  handbook prompt has, fixed both.
- The scoring missed a correct "$162,920.08" against 162920.0800 and a supplier named instead of coded; the
  scorer now compares figures as numbers and accepts code or name. Those were scoring faults, not answers.
- Still in the final run: asked which suppliers deliver on time, the model invented a criterion ("above
  0.60 … above average"). Every number in it exists in the results, so the check cannot see the invented
  reasoning. Recorded as a limitation. The question set is small and written by the tools' author.

## WP6 floor observations decided by the stock owner, 24 December 2026 (uncommitted)

Changes: `textileflow/services/floor_posting.py`, `floor_observation` (migration 0011), the consumers of
`material.received` and `material.moved`, `GET /inventory/floor-observations` and the Inventory tab "Floor
observations"; FactoryTrack `movement_posting` (migration 0004, which marks the 43 movements already in the
demo database NOT_SENT), the consumer of `inventory.observation.decided`, and a "Stock ledger" column on the
batch and floor pages. Contract `inventory.observation.decided` v1; optional fields on the two floor events.

Found while testing: FactoryTrack's demo batches named materials (`FAB-SJ160-BLK` and three more) that are
not in TextileFlow's catalogue, so every observation of them would have been rejected. The seed now uses
TextileFlow codes; the four demo rows were updated in place. A fresh setup would also have left the seeded
movements Pending forever; the seed now marks them NOT_SENT. `apps/factorytrack/tests/test_api.py` compared
the exact `material.moved` payload; it now expects the four new fields (requirement change, not a weakening).

| Command | Exit | Result |
|---|---|---|
| `alembic upgrade head` and `alembic check` (TextileFlow, FactoryTrack demo databases) | 0 | at 0011 and 0004; no differences between models and schema |
| `make lint` | 0 | ruff clean; mypy no issues in 94 files |
| `make test` | 0 | 327 passed (12 new in `apps/textileflow/tests/test_floor_posting.py`, 10 in `apps/factorytrack/tests/test_posting.py`, 1 updated) |
| `make e2e` | 0 | 27 passed, 3 skipped (the real-model tests); new: a FactoryTrack registration without a receipt is rejected by TextileFlow, and the reason appears on the batch page and in TextileFlow's list, through the real relay |
| `scripts/validation/inventory.py` | 0 | 110 route methods, 90 calls, 0 broken |

The first full browser run failed the new test: the label "Material" also matched the map's "Raw material
warehouse" button. The test now selects the text box by its exact name. The rendered batch page was checked
in `test-results/floor-posting.png`; a station code wrapped in its column and was fixed.

What the tests cover: registration matching a receipt (No effect, receipt number), five ways of not matching
(no receipt, other quantity, other unit, unknown material, outside the raw stores), seven move cases (within
the raw stores, within production, into production with and without an order in production, without an
order, back from production, to dispatch), non-material batches, a v1 event without the new fields, one
decision and one reply for a repeated event, refusal of updates on both decision tables, an answer for an
unknown movement, another batch, another factory or from the wrong publisher, and a second answer kept as
stale. None of these observations changed the ledger, as intended.

## WP7 physical quarantine in the ledger, 24 December 2026 (uncommitted)

Changes: `floor_posting.decide_quarantined` and `decide_released`, called by the consumers of
`quality.batch.quarantined` and `.released`; `Context.for_event` (changes attributed to the producing
application, no user, permission checks refuse); `post()` records the context's source system; FactoryTrack
sends the held batch's material, quantity, unit and station kind. No schema change.

| Command | Exit | Result |
|---|---|---|
| `make lint` | 0 | ruff clean; mypy no issues in 94 files |
| `make test` | 0 | 340 passed (12 new in `test_floor_posting.py`, 1 in `apps/factorytrack/tests/test_posting.py`; two FactoryTrack payload tests now expect the four new hold fields) |
| `make e2e` | 0 | 28 passed, 3 skipped (the real-model tests); new: the quality-failure journey through the browser and the real relay |

The first run of the new browser journey failed: it chose a received material counted in pieces and
registered 5 kilograms of it, and TextileFlow rejected the hold because units are never converted, which
is the intended behaviour. The test now picks a fabric counted in kilograms. The posted row was checked in
`test-results/floor-quarantine.png` (5.000 KG of MAT-001 moved from RAW to quarantine, ledger movement
named); the ledger's RAW and QUARANTINE balances changed by -5 and +5, and did not change after the release
on the floor.

Covered: a hold posts two ledger lines (RAW out, QUARANTINE in) attributed to FactoryTrack with the batch
number; the same event twice and a second hold of the same batch post nothing more; a hold in production
moves stock from WIP; refusals without a receipt, beyond the ledger's balance, without a quantity, with
another unit, and at a dispatch station leave the ledger unchanged; a hold that leaves reserved material
short names the order (the reservation made through the order flow); a release on the floor leaves the
stock in quarantine; a non-material batch changes nothing; an event context cannot pass a permission check.

## WP8 dead letters, replay, metrics and jitter, 24 December 2026 (uncommitted)

Changes: `garmentos_integration/delivery.py` (metrics, failing events, replay), jitter in `relay.py`
(`backoff_s`, the same formula as the relay's SQL), delivery routes and permissions in the three
applications, the page "Event delivery". No schema change.

| Command | Exit | Result |
|---|---|---|
| `make lint` | 0 | ruff clean; mypy no issues in 96 files |
| `make test` | 0 | 350 passed (10 new: 7 in `apps/factorytrack/tests/test_delivery.py`, 2 in TextileFlow, 1 in VisionQC; the test user tables gained an administrator and an auditor) |
| `make e2e` | 0 | 30 passed, 3 skipped (the real-model tests); new: `e2e/delivery.spec.ts` |
| `scripts/validation/inventory.py` | 0 | 116 route methods, 90 calls, 0 broken (the page reads its paths from a table, which the script cannot follow) |

Covered: jittered waits stay within 2 to 2.5 s for the first retry and differ between events; the relay does
not retry 0.3 s before the jittered wait and does 0.3 s after; a set-aside event is listed with its error and
counted; only the administrator replays (owner, auditor, logistics refused), the reason is required and
audited with the last error and the number of tries; the replayed event is delivered under the same id and
the lag metrics count it; a retrying event cannot be replayed; another factory's event is neither counted
nor replayable. The browser test only reads the page: making the relay give up needs a database edit, which
the browser tests do not make.

## WP9 MQTT broker and device ingestion, 24 December 2026 (uncommitted)

Changes: `factorytrack/mqtt.py` (worker), `factorytrack/broker.py` (broker accounts and topics),
`device_message_refused` (migration 0005), `factorytrack.devices --mqtt`, `make mqtt-setup`, `make mqtt`,
the broker and worker in `make start` and `make stop`; paho-mqtt 2.2.0 added to FactoryTrack (`uv lock`:
"Added paho-mqtt v2.2.0", nothing else changed). amqtt 0.12.2 was installed into `.tools/mqtt` with
`uv venv` and `uv pip install` (PyPI metadata checked first: MIT, released 13 November 2026).

Before the tests, a hand check against a broker started with these settings: the ingestion account and a
device connected; a wrong password got "Not authorized"; the device's message on its own topic arrived and
its message on another device's topic did not. The first try failed to start the broker: the topic plugin's
setting for subscriptions is `acl`, not `subscribe_acl`.

| Command | Exit | Result |
|---|---|---|
| `make lint` | 0 | after clearing a stale `.mypy_cache` (with it, mypy reported `garmentos_integration` had no `delivery`; `mypy --cache-dir=/dev/null` was clean); mypy no issues in 98 files |
| `make test` | 0 | 365 passed (15 new in `apps/factorytrack/tests/test_mqtt.py`, run three more times alone: 15 passed each time) |
| `make e2e` | 0 | 30 passed, 3 skipped (the real-model tests) |
| `alembic upgrade head`, `alembic check` (FactoryTrack demo database) | 0 | at 0005, no differences |

One run of the FactoryTrack tests, chained after ruff and mypy, took over five minutes of wall time while
pytest reported 90 passed in 14 s; the same command again took 14.7 s and no broker process was left
running. The cause was not found.

Demo run on the demo databases: `make start` started the broker and the worker ("factorytrack.mqtt
connected"); `python -m factorytrack.devices --steps 6 --seed 7 --mqtt mqtt://127.0.0.1:18830` printed
`{"published": 9, "queued": 0, "dead_letter": 0, "heartbeats": 11, "silent": "GATE-DISP"}`. FactoryTrack's
scans went from 26 to 34: 6 MOVED, 1 LATE, 1 UNKNOWN_LABEL; the planted duplicate was stored once; nothing
was refused. TextileFlow decided the six moves (five non-material batches, one move within production, all
No effect). `make stop` stopped all nine processes; no broker or worker was left.

## WP10 transport tasks, virtual fleet, manual and optimised dispatch, 24 December 2026 (uncommitted)

Changes: `factorytrack/transport.py` and migration 0006 (`fleet_vehicle`, `transport_task`, append-only
`transport_task_event`), permission `floor.transport`, three virtual vehicles in the demo data; engine
`transport-sim-2` (MANUAL, OPTIMISED with OR-Tools linear sum assignment, docks per station, due times and
new measures, `trace()`); `GET /api/v1/simulations/{id}/trace`; pages `/floor/transport` and the replay on
a saved run; `scripts/evaluation/evaluate_dispatch.py` rewritten for four policies. OR-Tools added to
FactoryTrack (`uv lock`: resolved 141 packages; it was already in the lock for TextileFlow).

The optimiser's credit for waiting was swept on seeds 101 to 110 before any reported run (0 to 2; 0.25 kept
the mean wait near NEAREST's and cut the longest wait at 36 requests per hour, but not at 48).

| Command | Exit | Result |
|---|---|---|
| `make lint` | 0 | mypy 99 files. The stale-cache error from WP9 came back (`garmentos_integration` has no `delivery`); `mypy --no-incremental` was clean, so `make lint` now runs it that way (4.9 s) |
| `make test` | 0 | 389 passed (8 new in `test_sim.py`, 16 in `test_transport.py`; two tests changed for new requirements: four policies by default, and `floor.transport` for logistics operators) |
| `make e2e` | 0 | 31 passed, 3 skipped (the real-model tests) |
| `python scripts/evaluation/evaluate_dispatch.py` | 0 | 1,160 simulated shifts in 6.8 s; conservation, chronology, reproducibility and refusal checks all yes |
| `alembic upgrade head`, `alembic check` (FactoryTrack demo database) | 0 | at 0006, no differences; demo seed added AGV-01 to AGV-03 |

Checked that the new tests can fail: with the next-state check removed from `transport.step`,
`test_a_skipped_repeated_or_stale_step_is_refused` failed; restored.

Found on the way: PostgreSQL's JSONB does not keep object key order, so a saved run read back from the
database listed its policies sorted (FIFO before MANUAL), and the page took FIFO for the baseline and
crashed on the missing paired figures. The API test had passed because it read the run inside the same
session. Runs now carry `order`; older runs fall back to the order of `runs`; the test reads the run back
with a new request.

Browser checks: the replay's clock moves only while playing, stops on pause, jumps with the slider and
returns to 0:00:00 on reset; switching rule and seed loads another trace (screenshot
`test-results/simulation-replay.png`). A task raised FIN to QC, dispatched to AGV-02 by hand and reported
to completion left AGV-02 idle at QC with 76.9% (80 less 99.4 m empty and 22 m loaded at 4,000 m a charge;
screenshot `test-results/transport-tasks.png`).

Results (evaluation, seeds 1 to 20, base scenario): no vehicle rule clearly beats people with trolleys on
mean wait at 0.8 m/s walking speed (NEAREST minus MANUAL 0.14 min, interval -0.13 to 0.40); at 0.6 m/s
NEAREST is clearly shorter. OPTIMISED against NEAREST: shorter longest wait (-8.3 min), less lateness and
fewer starved requests, more travel; at 48 requests per hour also a longer mean wait (+0.75 min).

## WP11 VisionQC reinspection, station health, model versions and robustness, 24 December 2026 (uncommitted)

Changes: VisionQC migration 0003 (`inspection.reinspection_of`, `REINSPECT` added to the disposition check,
written by hand because autogenerate misses check constraints); `services.health`, `heartbeat`, `models`,
`switch_model`; routes `POST /api/v1/stations/{code}/heartbeat`, `GET /api/v1/models`,
`POST /api/v1/models/current`; permission `quality.model` (administrator); the replay client sends a
heartbeat before and after each run; contract field `reinspection_of` on `quality.review.completed`; the
quality pages (review option, reinspection form and links, station health table, fitted versions with
the administrator's switch); multi-level robustness sweep in `scripts/evaluation/evaluate_vision.py`. The
browser tests now copy the model folder to `.data/visionqc-e2e-models`, so their version switch leaves the
demo's `current` alone (checked: still `patchcore-r18-c40b7659ec` afterwards).

| Command | Exit | Result |
|---|---|---|
| `alembic upgrade head`, `alembic check`, downgrade to 0002 and up again (VisionQC demo database) | 0 | at 0003, no differences |
| `make lint` | 0 | mypy 99 files (after `ruff format` of `scripts/dev.py`) |
| `make test` | 0 | 398 passed (8 new in `apps/visionqc/tests/test_reinspection_health_models.py`, 1 in FactoryTrack `test_events.py`) |
| `make e2e` | 0 | 34 passed, 3 skipped (3 new in `e2e/quality.spec.ts`, which now runs in one worker because one test switches the model) |
| `python scripts/evaluation/evaluate_vision.py` | 0 | 34 s; unaltered test results unchanged (AUROC 0.846, PR-AUC 0.881, 98.6% of defects caught) |

Found on the way: a first version of the reinspection test only checked the event when the model happened
to flag the image; it now resubmits a flagged image so the check always runs.

Browser checks: a reviewer's "Inspect again first" shows as Inspect again with the reason, and the
item's page offers a new image with the batch carried over; the new inspection links back, and the first
lists it under Inspected again with its own decision (screenshot `test-results/quality-reinspection.png`).
The replay source of station 2 went from Never seen to Online after one heartbeat. An administrator
switched to the other fitted version with a reason and back; the owner sees the versions but no switch
(screenshot `test-results/quality-model-versions.png`, which shows "No evaluation of this model version
yet" for the version without a report).

Robustness, PatchCore with unchanged thresholds on 144 test images: the image check refuses most
blurred images from sigma 1 px and half of those darkened to x0.6, and none of the noisy, brightened or
unevenly lit ones. Good images proposed for rejection: noise sigma 0.02 / 0.05 / 0.1 gives 2.8% / 43.1% /
98.6%; brightness x1.25 / x1.4 gives 15.3% / 22.2%; uneven light ±25% / ±40% gives 11.1% / 31.9%. Defects
caught never fell below 97.2%, because all scores rise.

## WP12 material genealogy, 24 December 2026 (uncommitted)

Changes: FactoryTrack `genealogy.py`, migration 0007 (lineage tables with append-only triggers, closed batch
states, LINEAGE movements, GONE scans, RECEIVE backfill for existing batches; written by hand), routes for
split, merge, produce or consume, rework, ship, lineage, recent changes and the check; contracts
`material.split`, `.merged`, `.consumed` and `lineage_id` on the decision reply; TextileFlow decisions and
copy updates, migration 0012 (`floor_batch.received_as`); batch page lineage and forms, floor page check.

| Command | Exit | Result |
|---|---|---|
| `alembic upgrade head`, `check`, downgrade to 0006 and up again (FactoryTrack demo database) | 0 | at 0007, no differences |
| `alembic upgrade head`, `check` (TextileFlow demo database) | 0 | at 0012, no differences |
| `make lint` | 0 | mypy 100 files |
| `make test` | 0 | 422 passed (18 new in `test_genealogy.py`, 6 in `test_lineage_posting.py`; the contract test for planned events now uses `shipment.completed`, since `material.consumed` has a contract) |
| `make e2e` | 0 | 35 passed, 3 skipped (new: split round trip in `e2e/integration.spec.ts`) |
| genealogy check on the demo database | — | 17 batches, 17 RECEIVE lines, no problems |

Checked that the new tests can fail: with the per-batch total comparison removed from `genealogy.check`, the
tamper test failed; with the hold's receipt lookup ignoring `received_as`, the split-part hold test failed;
both restored.

Found on the way: a batch emptied by a split was still AVAILABLE when its row was written, which the new
check constraint refused (HTTP 500); the closing state is now set in the same write. A scan or a move by
hand could still relocate a batch that no longer exists; both now refuse (scan outcome GONE). The GONE
outcome was added to migration 0007 after it had been applied only to the local demo database, which was
downgraded to 0006 first and upgraded again.

Browser checks: splitting ROLL-24002 (22.150 KG) into 10 and 6.15 left 6.000 KG, listed both parts under
Became, and showed TextileFlow's answer "No effect … not by label" once the relay delivered it; the part's
page names ROLL-24002 under Made from; the floor page shows Consistent; a merchandiser sees the lineage
without the change forms (screenshot `test-results/genealogy-split.png`).

## WP13 reconciliation, 24 December 2026 (uncommitted)

Changes: TextileFlow `services/reconciliation.py` and `GET /api/v1/integration/reconciliation`; FactoryTrack
`reconciliation.py` and VisionQC `reconciliation_source` behind `GET /api/v1/reconciliation/source`
(permission `integration.read`); FactoryTrack `POST /api/v1/batches/{code}/hold`; page `/reconciliation`,
hold form on the batch page; FactoryTrack demo rolls renamed to materials the ledger holds.

| Command | Exit | Result |
|---|---|---|
| `scripts/dev.py test -- apps/textileflow/tests/test_reconciliation.py` | 0 | 8 passed |
| `scripts/dev.py test -- apps/factorytrack/tests/test_events.py apps/textileflow/tests/test_reconciliation.py` | 0 | 23 passed (new: hold for a missed rejection) |
| `make lint` | 0 | mypy 102 files |
| `make test` (first run) | 2 | 431 passed, 2 failed: two FactoryTrack tests named the old seed materials MAT-005 and MAT-009; updated to the new seed (requirement change) |
| `make test` | 0 | 433 passed |
| `make e2e` | 0 | 36 passed, 3 skipped |

The first browser run of the integration spec failed: MAT-016, picked from the medium dataset, is a drawcord
counted in PCS in the small dataset that the browser tests load, so TextileFlow rejected the split's unit.
The seed now uses MAT-011 and MAT-003, KG fabrics with raw stock in both datasets. On the fresh browser-test
data all eight checks agree (screenshot `test-results/reconciliation.png`).

On the local demo database (compare run in-process, `recon_demo.py` in the session scratchpad):

| Check | Compared | Result |
|---|---|---|
| Floor movements answered by the ledger | 6 | agree |
| Lineage changes answered | 0 | agree |
| Rejections held | 7 | 2 discrepancies: inspections 48 (AUDIT-HOLD-1) and 50 (AUDIT-HOLD-2); 3 rejections name batches FactoryTrack does not track |
| Batch copies | 17 | agree |
| Inspection copies | 13 | agree |
| Order copies | 6 | agree (after the fix below) |
| Floor against ledger | 1 | 1 discrepancy: MAT-009, 22.150 KG labelled in raw stores, 0 in the ledger |
| Reservations | 0 | agree |

What the discrepancies are: the two missed holds were applied on 23 December, before the audit's hold fix.
VisionQC's outbox shows inspection 49 (ACCEPT) reviewed before 48 (REJECT), so FactoryTrack's inbox marked 48
STALE; on AUDIT-HOLD-2 the rejection of 50 held the batch and the later ACCEPT of 51 cleared it, as the
consumer then did. Both batches are AVAILABLE with no held inspections. Replaying the events would not help
(FactoryTrack has them), which is why the audited hold was added. MAT-009 comes from the old FactoryTrack
seed; a fresh install uses the new seed. Neither was repaired on the demo database.

Found on the way: order copies first disagreed for PO-3001 and PO-3002 ("DRAFT" against "CREATED"); FactoryTrack
records `order.created` as CREATED, and TextileFlow creates every order as DRAFT, so the check now reads
CREATED as DRAFT (test added). Notes said "1 rejections"; plurals fixed.

## WP14 journeys A to G, 24 December 2026 (uncommitted)

Changes: `scripts/journeys.py` and `make journeys`; `GET /api/v1/integration/trace/{correlation_id}` in each
service; TextileFlow migration 0013 and FactoryTrack migration 0008 (`inbox_event.correlation_id`, `repeats`);
FactoryTrack answers to holds recorded as IGNORED; `make reset` guard; shared `isolated` setup in `scripts/dev.py`.

| Command | Exit | Result |
|---|---|---|
| `alembic upgrade head`, `check` (TextileFlow and FactoryTrack demo databases); FactoryTrack downgrade to 0007 and up again | 0 | at 0013 and 0008, no differences |
| `scripts/dev.py test -- apps/factorytrack/tests/test_events.py` | 0 | 16 passed (new: trace and repeat count) |
| `scripts/dev.py test -- apps/factorytrack/tests/test_posting.py` | 0 | 12 passed (new: answer to a hold is IGNORED) |
| `pytest scripts/tests` | 0 | 5 passed (the reset guard; the reset itself is never run) |
| `make lint` | 0 | mypy 103 files (now including `scripts/journeys.py`) |
| `make test` | 0 | 435 passed before the reset guard tests were added; see the final run below |
| `make e2e` | 0 | 36 passed, 3 skipped |
| `make journeys` | 0 | A 24, B 11, C 10, D 7, E 15, F 2, G 5 steps, all passed, about 20 s ([JOURNEYS.md](JOURNEYS.md)) |

First runs failed on the runner's own guesses about request bodies (a buyer without payment terms got 422
before the permission check, so it now sends a valid body; transport task fields; simulation result keys)
and on one real limit of the test data: the small dataset has no invoice in a currency other than its order's,
so journey C lists the currency case as not covered instead of passing it. The first version of the crash
step failed because it stopped the relay after the first subscriber (TextileFlow), before FactoryTrack; it now
stops after the FactoryTrack delivery.

Checked that a journey can fail: with FactoryTrack's review consumer changed to release a hold on an accepted
image (the bug fixed in the audit), journey B failed at "An accepted reinspection does not release the hold";
restored.

Not run: the reset itself, even to see the guard refuse (a wrong guard would have deleted the demo data);
the guard is tested by calling it alone.

## WP15 Control Tower, 24 December 2026 (uncommitted)

Changes: `GET /api/v1/kpis` and `GET /api/v1/timeline` in FactoryTrack and VisionQC (`control.py` in each);
TextileFlow `services/control.py` (timeline, alerts, health), `services/exports.py`, `api/control.py`,
migration 0014 (`alert_state`, append-only), permission `alert.ack`; web pages Timeline, Alerts and Health,
the grouped sidebar, cross-service figures on the overview, "Waiting in other services" on Approvals, export
buttons on four pages.

| Command | Exit | Result |
|---|---|---|
| `alembic upgrade head`, `check` (TextileFlow demo database); downgrade to 0013 and up again | 0 | at 0014, no differences |
| `scripts/dev.py test -- apps/textileflow/tests/test_control.py` | 0 | 8 passed: formula guard, permissions per export, the row limit, audit; alerts with the other services unreachable, acknowledgement and resolution, append-only; timeline; health says Unreachable |
| `scripts/dev.py test -- apps/factorytrack/tests/test_control.py apps/visionqc/tests/test_control.py` | 0 | 4 passed: figures with definitions; no rejection rate without reviews (not 0 %); timelines by order and batch |
| `scripts/dev.py e2e control.spec.ts` | 0 | 5 passed (first run: 3 failed on the test's own locators and on the expected name "Demo Production Manager"; the pages were right, as the screenshots showed) |
| `make lint` | 0 | mypy 108 files |
| `make test` | 2, then 0 | first run 451 passed, 1 failed: `test_every_business_route_requires_a_session` could not fill `{kind}` in the new export route. The test now fills it with `orders`, so the route is checked too. Second run 452 passed |
| `make e2e` | 0 | 41 passed, 3 skipped |
| `make journeys` | 0 | 7 of 7 |
| `scripts/validation/inventory.py` | 0 | 152 route methods, 119 calls from the web app, 0 broken |

Screenshots (`E2E_SHOTS=<folder> scripts/dev.py e2e control.spec.ts`) of the overview, timeline, alerts and
health pages were reviewed. Fixed from them: tags on an alert spread down the row, status names shown with
underscores in the timeline, an empty grey cell under VisionQC's three figures, "1 active orders", and
"Rfid gate". With no simulator running, all 12 FactoryTrack readers show Never seen in grey and the VisionQC
figures say "No data" for the rejection rate, as intended.

## WP16 visual identity, 24 December 2026 (uncommitted)

Changes: section 7 tokens in `styles.css` and the components that used old names or hex values; floor map
button names; permission refusal without "Try again"; export buttons only for those allowed; sidebar fill and
density; `scripts/validation/contrast.py`; `e2e/screens.spec.ts`; dev dependency @axe-core/playwright 4.14.1.
Details in [DESIGN_CHECKS.md](DESIGN_CHECKS.md).

| Command | Exit | Result |
|---|---|---|
| `node validate_palette.js "#00897A,#3D68C2,#C47A1A,#A2479A,#4F8B2A"` (dataviz palette validator), on #FFFFFF and #F5F4EF | 0 | all checks pass; the first proposal with the specification's muted hues and slate failed the chroma and separation checks |
| `.venv/bin/python scripts/validation/contrast.py` | 0 | 30 pairs, lowest text pair 5.20:1 (muted on surface-muted), lowest 3:1 pair 3.42:1 (chart series 3) |
| `E2E_SHOTS=... scripts/dev.py e2e screens.spec.ts` | 1, then 0 | first run: one serious axe violation on the floor map (`label-content-name-mismatch`, 11 station buttons); after the fix no violation of any impact on 27 pages; 61 screenshots |
| `scripts/dev.py e2e screens.spec.ts floor.spec.ts` | 0 | 7 passed (the floor test now names a station by its visible text: requirement change) |
| `make lint` | 0 | mypy 108 files |
| `make test` | 0 | 452 passed (includes the TypeScript check) |
| `make e2e` | 0 | 45 passed, 3 skipped |

Not run: a screen reader, real browser zoom, Firefox and Safari.

## WP17 security, 24 December 2026 (uncommitted)

Changes: `packages/integration/garmentos_integration/hardening.py` (headers, pilot settings, remote model
check) used by all three services; web app policy in `vite.config.ts` (preview); VisionQC image size limits;
second-factory tests in FactoryTrack and VisionQC; `scripts/validation/secret_scan.py` and `licences.py`;
[threat model](../architecture/THREAT_MODEL.md); restore of all three applications and `make restore-check`.

| Command | Exit | Result |
|---|---|---|
| `scripts/dev.py test -- test_hardening.py, test_api.py, FactoryTrack and VisionQC test_identity.py` | 0 | 36 passed (headers, pilot refusal, remote model refusal, PDF framing) |
| `scripts/dev.py test -- apps/factorytrack/tests/test_tenancy.py apps/visionqc/tests/test_tenancy.py` | 0 | 2 passed. The first run failed twice in the tests themselves: FactoryTrack's `/batches` returns a list, and a VisionQC review with a one-letter comment is refused (422) before the lookup (404); both tests corrected, no service change |
| `.venv/bin/python scripts/validation/secret_scan.py --history` | 0 | 333 files, `.env` not tracked, 0 credential patterns; 33 commits, 0 in added lines. One literal to review: `PASSWORD :'password'` in `infrastructure/database/init/10-app-roles.sh`, a psql variable, not a credential |
| `.venv/bin/python scripts/validation/licences.py` | 0 | 273 components, 21 to review (MPL-2.0: certifi, meteorjson, pathspec, tqdm, axe-core, @axe-core/playwright, lightningcss; LGPL-3.0: psycopg; EPL-2.0 or BSD-3: paho-mqtt), 1 without a declared licence (py_rust_stemmers 0.1.8); [LICENCES.md](LICENCES.md), `sbom.cdx.json` |
| `set -a; . ./.env; set +a; .venv/bin/python scripts/validation/inventory.py` | 1, then 0 | the first run failed: the scan script was named `secrets.py` and shadowed Python's `secrets` module for scripts in the same folder; renamed `secret_scan.py`. Then 152 route methods, 119 calls, 0 broken |
| `scripts/dev.py restore-check` | 1, then 0 | the first run failed: `pg_restore` as the application role cannot restore the comment on the `vector` extension; restore now passes `--no-comments`. Then TextileFlow 47 tables, 205,323 rows; VisionQC 8 tables, 219 rows; FactoryTrack 20 tables, 350 rows; no table differs from live; 5 uploads and 99 images identical. The check databases were dropped |
| `scripts/dev.py test -- scripts/tests` | 0 | 7 passed (reset guard; restore refuses another live database, `--database` with all applications, and a live restore in a pilot) |
| `make lint` | 0 | mypy 109 files |
| `make test` | 0 | 468 passed; after the two restore guard tests, 470 passed |
| `make e2e` | 0 | 46 passed, 3 skipped |
| `make journeys` | 0 | 7 of 7 |

Not run: `pip-audit`, `npm audit` (they send the dependency list to an outside service; the owner has not
allowed it), a penetration test, TLS, and any test of the Compose stack.

## WP18 evaluations, 24 and 25 December 2026 (uncommitted)

Changes: `scripts/evaluation/unseen_purchase_orders.py` and `evaluate_extraction_unseen.py` (four layouts
written after the rules; rules, local model and both), `evaluate_forecast.py` (delay risk and weekly demand on
a time split, three seeds), `evaluate_systems.py` (start-up, latency, load, event lag, backlog on throwaway
databases, ports 8013, 8023, 8033); `make evaluate-systems`; `make evaluate` and `make evaluate-ai` run the
new scripts; [summary](EVALUATIONS.md).

| Command | Exit | Result |
|---|---|---|
| `.venv/bin/python scripts/evaluation/evaluate_extraction_unseen.py` (with `make llm`) | 0 | Unseen layouts, 40 documents: rules 0 of 755 fields; model 701 of 755 (92.8%), 5 documents fully right; hybrid equal to the model. Known layouts, 30 documents: rules 99.1% of fields and 83.3% of documents, model 95.9% and 60%; hybrid equal to the rules. Model median 8.8 s a document |
| `.venv/bin/python scripts/evaluation/evaluate_forecast.py` | 0 | Run twice (24 and 25 Dec); the JSON is identical apart from the run time. Delay risk PR-AUC, logistic regression against the best rule: better on 0 of 3 seeds, worse on 1, unclear on 2. Demand: 8-week mean × month index best on 3 of 3 seeds |
| `make evaluate-systems` | 0 | Start-up 0.4 to 1.0 s; p95 1.5 ms (materials) to 24 ms (alerts); 423 to 738 requests a second (median of three), 0 errors; event lag p50 0.52 s, p95 0.98 s; 300 events drained in 3.1 s, 0 repeats applied. The first runs counted relay start-up in the lag and had no inspections; the method was corrected before the recorded run |

Not measured: several worker processes, another machine, TLS, more than 32 clients, the MQTT path under load,
any real document or image.

## WP19 deployment and documents, 25 December 2026 (uncommitted)

Changes: `compose.yaml` for the whole platform with one Python image, a one-shot migration and a seed step;
`scripts/validation/compose_check.py`, `links.py`, `data_dictionary.py`; CI job `images`; deployment guide,
runbook, docs index, release checklist, data dictionary, user guides, business and portfolio documents,
README; `scripts/roi/roi.py` with tests. Requests that need an unreachable database now answer 503
`database_unavailable` in all three services (they answered 500): found during the outage test below.
`GARMENTOS_PG_PORT` lets a second copy run its own PostgreSQL.

| Command | Exit | Result |
|---|---|---|
| `scripts/dev.py test -- scripts/tests/test_roi.py` | 0 | 13 passed |
| `make compose-check` | 0 | 8 services, profiles full, seed, textileflow; 0 problems. Builds and starts nothing |
| `.venv/bin/python scripts/validation/links.py` | 0 | 56 Markdown files, 249 links, 0 broken |
| `.venv/bin/python scripts/validation/secret_scan.py --history` | 0 | 372 files, 0 credential patterns; 33 commits, 0. Two literals to review, both a psql variable (`PASSWORD :'password'`) |
| `.venv/bin/python scripts/validation/inventory.py` | 0 | 152 route methods, 119 calls, 0 broken |
| `scripts/dev.py test -- -k database_outage` | 1, then 0 | Written first and failed (500, not 503) in all three services; after the change, 3 passed |
| `make lint` | 2, then 0 | The first run failed on a subprocess call in `infrastructure/docker/seed.py` (the size from the environment is now checked) and later on an import order in a new test; then mypy 109 files, no issues |
| `make test` | 0 | 483 passed (before the three outage tests) |
| `make test` | 0 | 486 passed, after the outage tests |
| `make e2e` | 0 | 46 passed, 3 skipped (need the model server) |
| `make journeys` | 0 | 7 of 7, 74 steps |

**Fresh copy.** The working tree's tracked and new files (no `.env`, `.venv`, `.tools`, `.data` or
`datasets/`) copied to a scratch folder and run with `GARMENTOS_PG_PORT=54339`, beside the demo:

| Command, in the copy | Exit | Result |
|---|---|---|
| `make bootstrap` | 0 | 1 min 8 s: uv, Python 3.12, packages from `uv.lock`, Node, npm packages, the two small models (download caches of this machine were warm) |
| `make setup` | 0 | 28 s: `.env` written, PostgreSQL on 54339, migrations, 196,800 rows, handbook indexed |
| `make fit-vision` | 0 | 34 s: fabric images generated, PatchCore fitted on 120 images |
| `make start`, then `curl /ready` on 8010, 8020, 8030 and the web app | 0 | 200 from all four |
| `make demo-check` | 0 | 7 PASS, 1 SKIP (the AI step: the copy ran in OFFLINE_DEMO) |
| `scripts/dev.py db-stop` with the services running, then `db-start` | 0 | Before the change: `/ready` 500 and sign-in 500 during the outage, 200 after, without restarting a service. After the change: `/ready` 503 `database_unavailable` in all three, then 200 |
| `make stop`, `make start`, row counts | 0 | Same before and after: 2,001 orders, 1 inspection, 9 batches |
| `make restore-check` | 0 | TextileFlow 47 tables, VisionQC 8, FactoryTrack 20; 0 differ; files identical |
| `make lint` | 2, then 0 | Failed on the two lint problems above (the copy was taken before their fixes); after copying the fixed files, 0 |
| `make test` | 0 | 479 passed, 4 skipped (the MQTT broker is not installed in the copy) |
| `make e2e` | 0 | 46 passed, 3 skipped (need the model server) |
| `make stop` | 0 | The copy's processes and PostgreSQL stopped; the demo's PostgreSQL on 54329 untouched |

Not run: Docker, Compose and the CI workflow (no Docker, no push); a machine with cold caches; another
operating system.

## Second review and its fixes, 25 December 2026 (uncommitted)

An independent review of the working tree found fifteen problems, F1 to F15 (none P0 or P1); they and their
state are in the [audit report](../AUDIT_REPORT.md#second-review-25-december-2026). Fixed: F1 to F7, F9, F11,
F12 and F13 in part. Open: F8, F10, F13 in part, F14, F15. Changes: TextileFlow migration 0015
(`floor_batch.quarantined_by`); floor holds, alert marks, quarantine adjustment, the copilot's batch tool and the
order page's floor and quality copies in TextileFlow; image header checks in VisionQC; the quarantine alert's
occurrence in FactoryTrack; reset and restore guards and per-service settings in `scripts/dev.py`; per-service
settings in `compose.yaml`; the image's data folders and the web server's headers.

Tests changed because the requirement changed (each is named in the audit report's row):
`test_a_hold_in_production_moves_the_batch_from_the_orders_work_in_progress` in `test_floor_posting.py` (a hold
in production now leaves the named order's WIP, and is refused without an order); two tests in `test_control.py`
(a dead-letter alert's key carries its count; marking an alert needs it in the caller's inbox); the held-batch
test in `test_copilot.py` (the copilot now reports the state `QUARANTINED`). Each new test was run before its
fix and failed, except the finish-production test, which passed at first and was made to check total WIP.

| Command | Exit | Result |
|---|---|---|
| `scripts/dev.py test -- apps/visionqc/tests` | 0 | 43 passed |
| `scripts/dev.py test -- ...test_floor_posting.py ...test_lineage_posting.py` | 0 | 35 passed |
| `scripts/dev.py test -- ...test_control.py apps/factorytrack/tests` | 0 | 153 passed |
| `scripts/dev.py test -- ...test_inventory.py` | 0 | 20 passed |
| `scripts/dev.py test -- ...test_api.py ...test_copilot.py` | 0 | 37 passed |
| `scripts/dev.py test -- scripts/tests/test_reset_guard.py` | 0 | 11 passed |
| `make setup` (demo) | 0 | Applied migration 0015 to the demo database |
| `.venv/bin/python scripts/evaluation/evaluate_copilot.py`, with `make llm` | 0 | 7 of 7 facts, 2 of 2 refusals, 0 leaks; median 2.98 s (1.46 s before; one more tool result in the prompt) |
| `make e2e-ai`, with `make llm` | 0 | 3 passed |
| `make lint` | 2, then 0 | mypy: a sum that may be empty compared with a quantity in `floor_posting.py`; after the fix, 109 files, no issues |
| `make test` | 0 | **500 passed** |
| `make e2e` | 0 | **46 passed**, 3 skipped (need the model server) |
| `make journeys` | 0 | 7 of 7, 74 steps |
| `.venv/bin/python scripts/validation/links.py` | 0 | 56 Markdown files, 252 links, 0 broken |

In the scratch copy, after copying the changed files (`GARMENTOS_PG_PORT=54339`): `scripts/dev.py setup` exit 0
(migration 0015); `make start` exit 0, `/ready` 200 on 8010, 8020 and 8030; `make demo-check` exit 0, 7 PASS,
1 SKIP (AI, offline mode). The environment of each running API, read with `ps eww`, holds its own database URL
and no other: no `POSTGRES_PASSWORD`, no administrator URL, and the token secret only in TextileFlow's. Then
`make stop` and `scripts/dev.py db-stop`, exit 0; the demo's PostgreSQL untouched.

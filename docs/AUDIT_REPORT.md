# Audit report

23 December 2026, branch `dev`. Severity follows the specification: P0 critical, P1 major, P2 moderate, P3 minor.

## How it was done

A reviewer with no part in writing the code (a separate agent, given the specification's audit brief and none of the author's reasoning) read the code and probed the running demo. It ran the test suite and its own throwaway tests on separate databases. It also recomputed the vision and dispatch figures. It changed no file. The author then checked each finding against the code, fixed the P1 findings and the contained P2 and P3 ones test first, and reran everything. Findings left open are listed with their evidence, so they can be fixed or accepted knowingly.

Audited at commit `6484644`; fixes in `b547872`. Nothing here is a security certification or a production assessment.

## Findings

| ID | Severity | Finding | State |
|---|---|---|---|
| P1-1 | P1 | A person's REJECT was ignored if a newer inspection of the same batch had been reviewed first | Fixed |
| P1-2 | P1 | The submitter could overturn a proposed rejection alone, and by accepting a new image release a hold someone else set | Fixed |
| P1-3 | P1 | Invoice matching did not count what earlier invoices of the same order had billed | Fixed |
| P2-1 | P2 | A batch on hold could be moved on to cutting | Fixed |
| P2-2 | P2 | Rework then cancel leaves finished goods booked to a cancelled order | Fixed 24 Dec: cancel refused once pieces exist |
| P2-3 | P2 | A warehouse operator alone can move stock out of quarantine | Fixed 24 Dec: release, return or write-off approved by a second person with quality rights |
| P2-4 | P2 | The relay gave up after about 68 minutes of consumer outage, silently | Fixed in part |
| P2-5 | P2 | A REJECT naming an unknown batch is dropped for good | Open |
| P2-6 | P2 | Document values bypassed the order API's limits: an error at approval, or a silently rounded price | Fixed |
| P2-7 | P2 | One person releases a hold; the synthetic quality manual asks for an inspector and a second approver | Open |
| P3-1 | P3 | Signing out does not end the session token (valid up to 480 minutes) | Open |
| P3-2 | P3 | The read-only auditor can add comments to approvals | Fixed 24 Dec |
| P3-3 | P3 | An approved negative adjustment can take reserved stock | Open |
| P3-4 | P3 | The relay holds row locks across HTTP calls | Open |
| P3-5 | P3 | Event consumers accept any factory id | Open |
| P3-6 | P3 | VisionQC limits upload bytes but not pixel dimensions | Fixed 24 Dec: refused from the PNG or JPEG header above 10,000 px a side or 40 million pixels (`test_a_picture_too_large_is_refused_from_its_header_before_decoding`) |
| P3-7 | P3 | Each application's role owns its tables, so it could drop its own append-only triggers | Open |
| P3-8 | P3 | The shortage metric's "incoming" ignores receipts on open supplier orders | Open |
| P3-9 | P3 | `.env.example` lines added this session had no `=` | Fixed |
| P3-10 | P3 | A test count in PROJECT_STATUS was wrong | Fixed |
| P3-11 | P3 | Simulation intervals can fall below zero for counts | Open |

### Fixed

**P1-1. Rejections lost by arrival order.**
- **Where:** `apps/factorytrack/backend/factorytrack/consumers.py`. FactoryTrack ignored a review whose inspection id was lower than the last one applied.
- **Evidence:** live, a batch had inspection 49 accepted, then inspection 48 rejected. The batch stayed AVAILABLE and the inbox recorded STALE. With two thirds of good images sent to review, several open reviews per roll is normal.
- **Fix:**
  - Every REJECT is kept in `batch.held_inspections` (migration 0003), and any one holds the batch.
  - An accepted image says nothing about the rest of the batch.
  - Tests: `test_a_rejection_holds_the_batch_whatever_order_the_reviews_arrive_in` and `test_accepting_another_image_does_not_release_a_hold`.

**P1-2. Self-review.**
- **Where:** `apps/visionqc/backend/visionqc/services.py`. Only REJECT was blocked for the submitter.
- **Evidence:** live, a quality inspector accepted their own image that the model had proposed to reject. With the old release rule, accepting their own new image released a batch that the owner had held.
- **Fix:**
  - The submitter may not decide at all on an image the model proposed to reject. On an image sent to a person for review, they may still accept it or recommend repair, but never reject it.
  - Holds are lifted only by an explicit release with a reason: `POST /api/v1/batches/{code}/release`, permission `floor.release` (quality inspector, owner, administrator). The release is audited and sent as `quality.batch.released` with `reason` and `released_by`.
  - Tests: `test_the_submitter_cannot_overturn_a_proposed_rejection`, `test_a_person_with_quality_rights_releases_a_hold_with_a_reason`, and the browser test in `e2e/integration.spec.ts`.

**P1-3. Re-billing.**
- **Where:** `services/matching.py`. Earlier invoices were used only to spot repeated numbers.
- **Evidence:** a pure-function run billed one received order twice under two numbers. Both came back MATCHED, 0.00 at risk.
- **Fix:** rules version 3 counts quantities billed on the supplier's earlier invoices of the same purchase order. A repeated number is left out, because it is flagged whole on its own.
- **Tests:** a full re-bill, partial invoices that end above the receipt, and earlier invoices on another order or with repeated numbers.
- **Evaluation:** rerun on seeds 201 to 203, still 100% precision and recall on the generated invoices. The generator never makes either case, so [the report](../evaluations/textileflow/matching.md) now says the table does not measure this rule.
- **Demo data:** the demo database keeps its version 2 results until matching is run again there. Running it re-records every result and clears finance reviews on changed rows, as any rules change does.

**P2-1. Moves while on hold.**
- A batch on hold now goes only to a station of kind INSPECTION or QC. A move by hand elsewhere answers 409 `on_hold`.
- A reader elsewhere records the read as `HELD`, raises an alert and does not move the batch.
- Test: `test_a_batch_on_hold_goes_only_to_inspection`.

**P2-4. Relay window.**
- The wait between retries is now capped at 5 minutes, so a consumer that comes back is reached within 5 minutes. An event is set aside only after about 24 hours of failures, not 68 minutes.
- Still open: there is no screen or alert for events that were set aside.

**P2-6. Document limits.**
- A quantity above 10,000,000, a price with more than 4 decimals, or a price above the column's range is INVALID at review, with the reason shown. Before, it caused an internal error at approval, or the approved price was stored rounded.
- Tests: two cases added to `test_problems_are_flagged_on_the_right_field`. Both fail on the old code and pass on the new.

**P3-9, P3-10.** The new `.env.example` entries have values, and PROJECT_STATUS gives measured test counts.

### Open

- **P2-2** `services/orders.py`. `send_to_rework` returns an order to IN_PRODUCTION, from where cancel is allowed. That leaves its finished pieces booked to a cancelled order (reproduced in a throwaway test: 100 pieces). Fix: refuse cancel once finished goods were produced, or say what happens to them.
- **P2-3** `api/inventory.py`. A transfer from QUARANTINE to RAW needs only `stock.write`. Fix: release through an approval bound to a version, decided by quality or the owner, as stock adjustments already are.
- **P2-5** `factorytrack/consumers.py`. A review naming a batch FactoryTrack does not hold is recorded as `NO_MATCH`, and nothing tells a person. Fix: check `batch_ref` when the image is submitted, and raise an alert for an unmatched REJECT, or apply it when the batch appears.
- **P2-7** `factorytrack/services.py` `release_batch`. The synthetic quality manual (section qua-4) asks for a quality inspector and a second approver to release from quarantine. FactoryTrack's release needs one person with quality rights and a reason. Fix: route the release through a two-person approval.
- **P3-1** `api/app.py`. Signing out deletes the cookie only. A copied token works until it expires.
- **P3-2** `services/approvals.py`. Adding a comment has no permission check.
- **P3-3** `services/stock.py`. Adjustments check stock on hand, not reservations. Reproduced: available stock went to -19.37 and production could not start.
- **P3-4** `relay.py`. One transaction stays open across up to 100 posts, so a slow consumer stretches a pass and holds its locks.
- **P3-5** TextileFlow `api/events.py` and FactoryTrack `api.py` accept events for any factory. This matters only with more than one factory.
- **P3-6** `vision/image.py`. A small, highly compressed PNG with very large dimensions could use a lot of memory. This was read in the code, not tried.
- **P3-7** Append-only triggers can be dropped by the role that owns the tables. A separate owner role would prevent it.
- **P3-8** `services/metrics.py`. The shortage metric counts open supplier orders in full as incoming. It is harmless today because nothing receives against an open order in the app.
- **P3-11** `sim/engine.py`. The t-interval for a count over few seeds can go below zero: "not picked up" showed -1.10 to 1.77 over 3 seeds. Found while writing the demo check. Fix: clip at zero or use a bootstrap interval for counts.

## Checked and found sound

From the reviewer's probes, with the method in brackets:

- **Server-side permissions:** 403 for the auditor, merchandiser and logistics operator on writes they lack (live requests).
- **Factory scoping** (code: `Context.load`).
- **CSRF:** a POST without the header gets 403. **CORS:** no headers for a foreign origin. Cookies are HttpOnly and SameSite=Strict (live).
- **Event and device signatures:** 401 when wrong (live).
- **Database roles:** each application's role is not a superuser and can connect only to its own database (`pg_database`).
- **SQL:** bound parameters only (code).
- **Uploads:** type from magic bytes, sizes capped, files stored under their hash, text served as plain text.
- **Stock math:** Decimal throughout, units from the material, locks, negative balances refused (code and tests).
- **Approvals:** bound to the reviewed and current version.
- **No faked model output:** OFFLINE_DEMO returns `ai_off`.
- **No evaluation labels in inference inputs.**
- **Reproduced figures:**
  - vision: AUROC 0.846, 98.6% of defects flagged, 66.7% of good images sent to review
  - dispatch: FIFO 3.22 against NEAREST 2.00 min mean wait, paired difference -1.22 (-1.81 to -0.63)
- **Outboxes:** no unpublished or dead rows.
- **Repository:** no secrets or datasets tracked.

## Verification after the fixes

| Command | Result |
|---|---|
| `make lint` | ruff clean; mypy no issues in 83 files |
| `make test` | 259 passed |
| `make e2e` | 21 passed, 2 skipped (the FULL_AI tests); exit 0. One test changed because its requirement changed (the submitter now sees no decision form on a proposed rejection) |
| `alembic check` (TextileFlow, FactoryTrack) | no drift after migrations 0007 and 0003 |
| `scripts/evaluation/evaluate_matching.py --seeds 201 202 203` | rules version 3; unchanged results on the generated invoices |
| `make demo-check`, API in FULL_AI with `make llm` | 8 passed, 0 skipped, 0 failed, twice. A first run failed the AI step: the question it asked ("what should happen to a fabric roll with a hole?") is not answered by the handbook, and the model said so. The check now asks one the quality manual answers; the answer was correct and cited section qua-1 |

## Records created on the demo database during the audit

- **The reviewer:**
  - FactoryTrack batches AUDIT-HOLD-1 to AUDIT-HOLD-3.
  - VisionQC inspections 48 to 54 and their reviews.
  - The events and copies that followed.
- **The demo check:**
  - per run, one purchase order document and its order, one batch, one inspection with its review, and two simulation runs
  - in FULL_AI mode, AI runs as well

## Readiness

- **For a portfolio review: ready to show.**
  - Each application runs and is tested on real PostgreSQL.
  - The three exchange signed events that are applied once.
  - The AI features use a local model with citations, and a person approves anything they draft.
  - The limits are written down: [KNOWN_LIMITATIONS](KNOWN_LIMITATIONS.md) and the open findings above.
- **For a factory: not ready.**
  - Nothing has run on real data, real fabric, real readers or Docker.
  - The open P2 findings would need fixing before any pilot.
- It is not production-ready and makes no such claim.

## Second review, 25 December 2026

A second reviewer with no part in writing the code (again a separate agent with the specification's audit
brief) read the changes since 7a67fa7: the integration work packages WP1 to WP19, uncommitted. It ran no
tests; it reproduced F4 with a read-only script and marked the Compose items of F13 unconfirmed (no Docker).
It found no P0 or P1. The author checked each finding against the code before fixing it, wrote the failing
test first where there was behaviour to test, and reran the suites (validation report, "Second review").

| ID | Severity | Finding | State |
|---|---|---|---|
| F1 | P2 | A part split from a roll already in quarantine was quarantined again: 140 held for 100 physical | Fixed: `floor_batch.quarantined_by` (migration 0015) is inherited at a split, and at a merge of only held inputs; the part's hold is No effect. `test_a_part_split_from_a_roll_already_in_quarantine_is_not_quarantined_twice`, `test_a_merge_inherits_the_hold_only_when_every_input_was_held` |
| F2 | P2 | A hold at a production station left the order's own WIP unchanged, so finishing or cancelling took another order's WIP or failed | Fixed: the WIP leg is booked to the order named by the hold; without an order, or beyond what was issued to it, the hold is refused with the reason. `test_an_order_with_held_work_in_progress_can_still_finish_production` and two more. The earlier test sent no order and was changed to the new requirement |
| F3 | P2 | Resolving an alert hid every later recurrence, and a role that could not see an alert could resolve it | Fixed: a mark covers one occurrence (count-based alerts carry the count in their key, floor alerts their onset or held inspection); marking needs the alert to be in the caller's own inbox. Two tests changed to the new requirement; `test_a_floor_alert_that_comes_back_later_is_open_again` |
| F4 | P2 | A JPEG fill byte hid the declared size, and the picture was decoded without a limit (reproduced) | Fixed: fill and length-less markers are skipped; an image whose size cannot be read from its header is refused; `OPENCV_IO_MAX_IMAGE_PIXELS` set to the same 40 million. `test_a_jpeg_cannot_hide_its_size_behind_fill_bytes_and_unknown_formats_are_refused` |
| F5 | P2 | The floor-hold ledger key named the batch but not the factory | Fixed: `floor-hold:<factory>:<batch>:<leg>`. `test_the_floor_hold_ledger_key_names_the_factory` |
| F6 | P2 | Two approved adjustments could take stock out of quarantine without quality rights | Fixed: adjustments in QUARANTINE are refused (`use_disposition`); the form no longer offers it. `test_quarantine_cannot_be_adjusted_only_disposed` |
| F7 | P2 | The copilot looked for batch status HELD, which nothing writes, so held batches never appeared | Fixed: QUARANTINED, and the stale caveat replaced. `test_a_batch_held_on_the_floor_shows_in_the_answers`. Copilot evaluation and `make e2e-ai` rerun with the local model |
| F8 | P3 | Retry jitter can deliver a part's hold before its split after an outage; the hold is then refused, not re-decided | Open. The refusal is shown as a ledger rejection alert for a person. A fix keeps per-batch order in the relay or re-decides refused holds when the lineage arrives |
| F9 | P3 | The reset and restore guards did not check the administrator connection, the other services' modes, or a restore beside the live data | Fixed: all four checked; `scripts/tests/test_reset_guard.py` (four new cases) |
| F10 | P3 | A retried goods-receipt request books twice; document numbers from `count + 1` can collide under concurrency (500) | Open. A second person must still accept each receipt before stock reaches RAW. A fix is a client request id on receipts and a sequence per document type |
| F11 | P3 | Floor and quality copies on the order page were shown to roles their owning applications refuse | Fixed: the order API returns them only to FactoryTrack's and VisionQC's readers, and the page says they are not shown. `test_an_order_shows_floor_and_quality_copies_only_to_roles_their_owners_allow`. TextileFlow's own ledger answers (`/inventory/floor-observations`, timeline, alerts) stay readable by every role, as its other inventory records are (DECISIONS) |
| F12 | P3 | Stale public text: four limitations, the stock-ownership decision, a load figure (863) found in no report | Fixed: rewritten from the code and reports; the old decision marked superseded; the domain map brought up to date |
| F13 | P3 | Every service received every credential, including the PostgreSQL superuser; nginx added the page's headers to API answers; volume mount paths were missing from the image | Fixed in part: `make start` hands each process only its own settings and never the superuser; Compose gives each API its own settings; nginx sets the page headers only on the page; the image creates `/data/uploads` and `/data/images`. Open: on one machine under one user a process can still read `.env`; the relay and migration need TextileFlow's session key because they load its settings. Compose remains unrun |
| F14 | P3 | Switching VisionQC's model changes it for every factory, and only the caller's factory audits it | Open, recorded in the threat model. A fix is a model pointer per factory or a platform-level administrator |
| F15 | P3 | Quarantine is one pool per material, so dispositions and receipt inspections draw on each other | Open, recorded in KNOWN_LIMITATIONS. A fix tracks quarantine per lot |

Open after this review: P2 none; P3 F8, F10, F13 (in part), F14, F15, and from the first review P2-5, P2-7
and seven P3.

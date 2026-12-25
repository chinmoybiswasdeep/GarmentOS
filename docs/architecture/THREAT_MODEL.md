# Threat model

Written 24 December 2026 for the code on branch `dev`. It covers the three services (TextileFlow, VisionQC,
FactoryTrack), the web app, the event relay, the MQTT broker and the local model server, as they run on one
machine in the demo modes, and what changes for a factory pilot. It is a design review backed by tests, not
a penetration test; nobody outside the project has attacked the system.

## What is worth protecting

| Asset | Where it lives | Why it matters |
|---|---|---|
| Buyer orders, prices, margins, supplier invoices | TextileFlow database, uploaded documents | Commercial secrets of the factory and its buyers |
| The stock ledger | TextileFlow `inventory_movement` (append-only) | Wrong stock means wrong purchases and missed shipments |
| Quality decisions and their images | VisionQC database and image folder | A forged acceptance ships defective fabric; a forged rejection stops production |
| Batch locations and holds | FactoryTrack database | A released hold lets rejected material move on |
| Approvals and the audit trail | Each service's `audit_log` (append-only by trigger in TextileFlow; written only by the service in FactoryTrack and VisionQC) | Evidence of who decided what |
| Session signing key, event secret, device secret | `.env` on the machine | Whoever has one can sign in as anyone, forge events or pose as any reader |
| Document text sent to a language model | Model server | Leaves the machine if the model server is remote |

## Who might attack, and from where

- **A person with an account** who tries to do more than their role allows, or to see another factory's data.
- **Someone on the same network** without an account: can reach the services' ports, send forged events,
  device messages or requests from another site in the user's browser.
- **A planted document or device message**: a purchase order or handbook page whose text tells the model to
  do something, a file that is not what its name says, an image built to exhaust memory.
- **A compromised dependency** in the Python or JavaScript supply chain.

Out of scope: an attacker with a shell on the machine or the database password (they can read everything),
physical attacks on readers, and denial of service beyond the limits listed below.

## Trust boundaries

1. **Browser to web app and APIs.** One origin; the web app proxies `/api`, `/vqc` and `/ft`. Sessions are a
   signed cookie (HS256, 8 hours, `HttpOnly`, `SameSite=Strict`, `Secure` when configured).
2. **Service to service.** VisionQC and FactoryTrack never read TextileFlow's database: they ask its
   `/api/v1/session` who the cookie belongs to (cached 30 s). Events go through each service's outbox and a
   relay, signed with HMAC-SHA256 over the producer and body.
3. **Devices to FactoryTrack.** Each reader has its own credential, `HMAC(device secret, factory, code)`, over
   HTTP or MQTT; the broker lets a reader publish only under its own topic.
4. **Application to model server.** OpenAI-compatible HTTP; local by default.
5. **Application to database.** One non-superuser role per service, one database each.

## Threats and controls

Severity is for a factory pilot: **high** would leak or change commercial or quality records across roles or
factories; **medium** needs an account or the local network and has a limited effect; **low** is nuisance.

| ID | Threat | Severity | Control | Evidence |
|---|---|---|---|---|
| T1 | Request forgery from another site using the session cookie | High | `SameSite=Strict` cookie; every state change needs `X-Requested-With`, which a cross-site form cannot send; no CORS headers are served | `test_state_changes_need_the_custom_header`; the same check in all three services |
| T2 | A role does more than it may (writes as an auditor, decides its own request) | High | Permission checked in the service layer on every action (`ctx.require`); the person who asked cannot decide; approvals bind to a record version | `test_auditor_can_read_but_never_write`, approval tests, `test_every_business_route_requires_a_session` |
| T3 | Another factory's records by listing, guessing an id or a code, or through an export | High | Every query filters by the factory of the signed-in identity; nothing takes a factory id from the request; ledger keys built from batch codes name the factory | `test_another_factory_sees_nothing`, `test_another_factory_exports_and_marks_nothing_of_ours` (TextileFlow); `test_tenancy.py` in FactoryTrack and VisionQC (lists, guessed codes and ids, images, figures, holds, reviews) |
| T4 | Forged or replayed events between services | High | HMAC signature with a shared secret; the inbox applies an event once; unknown producers and contract violations are refused | `test_events.py` in each service (wrong signature 401, contract violation 422, repeat counted, not applied); journey E |
| T5 | A reader posing as another, or a forged scan | Medium | Per-device credential; scans dated too far ahead refused; broker topic ACL | `test_devices.py`, `test_mqtt.py` |
| T6 | Password guessing | Medium | Argon2 hashes (`security.py`); 10 attempts a minute per address and email | `test_wrong_password_and_throttling` |
| T7 | A stolen session cookie used after sign-out | Medium | Not fully controlled: sign-out deletes the cookie, but the token stays valid until it expires (8 h) unless the user is deactivated | Residual, below |
| T8 | A file that is not what it says, a path in a file name, a zip or image bomb | Medium | Type from magic bytes, not the name; stored under its SHA-256, so no typed name reaches the file system; 10 MB limit; PDFs up to 50 pages; XLSX archives size-checked before opening; images refused from their header above 10,000 px a side or 40 million pixels, and refused when the header does not state a size (fill bytes are skipped); OpenCV's own pixel cap set to the same | `test_documents.py`; `test_a_picture_too_large_is_refused_from_its_header_before_decoding`; `test_a_jpeg_cannot_hide_its_size_behind_fill_bytes_and_unknown_formats_are_refused` |
| T9 | Stored text run as script in the browser | Medium | React escapes text; uploaded text is served as `text/plain` with `nosniff`; JSON answers carry `Content-Security-Policy: default-src 'none'`; the built web app has a policy allowing only its own scripts | `test_every_answer_carries_the_security_headers`; `e2e/screens.spec.ts` (the app's policy) |
| T10 | The app or a stored file framed by another site (clickjacking) | Low | `X-Frame-Options: DENY` on every answer and on the app; stored PDFs may be framed by the app's own origin only | `test_a_stored_pdf_may_be_framed_by_the_app_only`; `e2e/screens.spec.ts` |
| T11 | A spreadsheet formula in an export (`=HYPERLINK(...)` in a buyer reference) | Medium | Cells starting with `= + - @`, tab or carriage return get an apostrophe; 5,000 rows at most; each export needs the screen's permission and is audited | `test_a_cell_that_a_spreadsheet_would_run_gets_an_apostrophe`, export tests |
| T12 | Instructions planted in a document steer the model | Medium | The model gets read-only tools chosen by code, never permissions or destinations; sources are fenced; indexing screens known instruction patterns; a person approves every draft; nothing is sent from the system | `test_knowledge.py`, `test_copilot.py`, [evaluation](../../evaluations/textileflow/copilot.md) |
| T13 | Document text sent to a model server off the machine | High | The default model server is local; a non-local URL is refused at start-up and again at each call unless `TEXTILEFLOW_ALLOW_REMOTE_LLM=true` | `test_documents_are_not_sent_to_a_model_on_another_machine_unless_allowed` |
| T14 | A pilot started with demo settings (plain HTTP cookie, short secrets, demo accounts, plain-HTTP identity URL) | High | In `FACTORY_PILOT` each service refuses to start and names every such setting | `test_a_factory_pilot_refuses_to_start_on_local_settings` in each service; `packages/integration/tests/test_hardening.py` |
| T15 | Records changed after the fact to hide a decision | High | A database trigger refuses updates and deletes on: TextileFlow `audit_log`, `inventory_movement`, `order_status_history`, `floor_observation`, `alert_state`; FactoryTrack `movement`, `movement_posting`, `transport_task_event`, `lineage_event`, `lineage_entry`, `lineage_posting`. Approvals bind to a record version, and every decision is written to the audit log. FactoryTrack's and VisionQC's own `audit_log` tables, and VisionQC's reviews, have no trigger; an inspection has at most one review (a unique key), a second decision is refused with `already_decided`, and each final decision is written to the audit log and sent to the other applications as `quality.review.completed` | Append-only tests: `test_inventory.py`, `test_floor_posting.py`, `test_control.py` (TextileFlow); `test_api.py`, `test_posting.py`, `test_genealogy.py`, `test_transport.py` (FactoryTrack) |
| T16 | Secrets committed to the repository | High | `.env` is created locally and ignored; `scripts/validation/secret_scan.py --history` checks the files and every commit | Last run: no credential pattern in 333 files or 33 commits ([validation report](../validation/VALIDATION_REPORT.md)) |
| T17 | A vulnerable or unsuitably licensed dependency | Medium | Versions pinned in lockfiles; licences listed with an SBOM (`scripts/validation/licences.py`) | [LICENCES.md](../validation/LICENCES.md). No advisory database was queried |
| T18 | A destructive command against real data | High | `make reset`, `make restore` (also beside the live data) and `make restore-check` refuse unless every application database and the administrator connection are this project's local PostgreSQL and no service is in `FACTORY_PILOT`; a live reset or restore also asks for a typed word | `scripts/tests/test_reset_guard.py` |
| T19 | Real equipment moved or money spent by the system | High | Nothing in GarmentOS drives a vehicle, a machine, a payment or a supplier order: transport tasks are reported by people, purchase orders stop at an internal record | Design; [KNOWN_LIMITATIONS](../KNOWN_LIMITATIONS.md) |

## Residual risks and what a pilot needs first

- **One OS user runs every service in the demo** (second review F13). `make start` hands each process only its own
  settings and never the PostgreSQL superuser, and Compose does the same per container, but a compromised
  process on the development machine can read `.env`. The relay and migrations need TextileFlow's session key
  because they load its settings. A pilot runs each service under its own account or container with its own
  secret store.
- **VisionQC's model choice is global** (second review F14): an administrator of one factory switching the model
  changes it for every factory, and only their factory's audit log records it. A pilot with several factories
  needs a model pointer per factory or a platform-level role for the switch.
- **Sessions cannot be revoked one by one** (T7). A pilot needs a session table or a token version per user,
  so sign-out and a role change end existing sessions.
- **The event secret is shared by all services**, and each reader's credential derives from one device secret.
  Anyone with `.env` can forge events and readings. A pilot needs one key per producer, kept in a secret store.
- **FactoryTrack's and VisionQC's audit logs and VisionQC's reviews are not append-only in the database** (T15):
  only the service code avoids changing them. A pilot should add the same trigger there.
- **Login throttling is per process**; several workers need a shared store.
- **No TLS anywhere in the demo.** The MQTT broker, the services and the identity calls use plain HTTP on
  127.0.0.1. `FACTORY_PILOT` refuses plain HTTP to another machine and an insecure cookie, but setting up TLS is
  the operator's job.
- **No dependency advisories were checked**, because that sends the dependency list to an outside service. The
  owner can allow `pip-audit` and `npm audit`.
- **Denial of service** is limited only by the upload and page limits, the 5,000-row read limits and the model
  timeout. There is no per-user rate limit outside sign-in.
- **The audit trail records actor, action, entity, time, correlation id and the reason where one is asked**;
  record versions are recorded on approvals, not on every audited change.
- **Logs** hold method, path, status, time and correlation id; request bodies, documents, prompts and model
  answers are not logged. AI runs are stored in the database and visible to their requester and to auditors.

Nothing here is a claim of compliance with any standard or of fitness for a real factory.

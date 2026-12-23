# Project status

Last updated: 23 December 2026, on branch `dev`.

**Milestones M0 to M2 (TextileFlow vertical slice) meet their acceptance criteria below. M3 has its first part, three-way invoice matching; the AI parts of M3 and M4 to M10 have not been started.** The minimum MVP of section 13 is not met: it needs AI, vision, tracking, simulation and integration.

## Milestones (section 18 of the specification)

| Milestone | State | Evidence |
|---|---|---|
| M0 Environment, decisions, PRD, domain map, contracts, tracker | Done | [DECISIONS](docs/DECISIONS.md), [PRD](docs/business/PRD.md), [domain map](docs/architecture/DOMAIN_MAP.md), `packages/contracts`, this file and [TASKS](TASKS.md) |
| M1 Shared infrastructure, migrations, seed, auth, UI shell | Done for TextileFlow | Alembic 0001 to 0003; deterministic generator; 10 roles; Vite shell with mode and time zone. One database and role per application |
| M2 TextileFlow slice: upload, extraction, review, approval, requirements, standalone stock adapter, dashboard, real browser and API tests | Done | 118 Python tests and 9 browser tests, below |
| M3 TextileFlow AI | Started | Three-way invoice matching with finance review, scored on 8,229 unseen invoices ([report](evaluations/textileflow/matching.md)). No model provider, retrieval, agents, scheduling or forecasting yet |
| M4, M5 VisionQC | Not started | Dataset licences (MVTec AD, AITEX) not yet checked |
| M6, M7 FactoryTrack | Not started | Synthetic floor data exists |
| M8 Integration and control tower | Not started | Outbox rows are written (now including `invoice.reconciliation.completed`); nothing publishes them |
| M9 Security, resilience, CI, deployment, ROI | Partly | Commands, backups and permissions exist; CI and Docker never run; no ROI calculator |
| M10 Documentation, demo scripts, audit | Partly | No `docs/AUDIT_REPORT.md` yet |

## Last verified, 23 December 2026

| Command | Result |
|---|---|
| `make lint` | ruff clean, 69 files formatted, mypy: no issues in 33 files. Exit 0 |
| `make test` | **133 passed** on PostgreSQL 16.15 (4 workers, 15 s), TypeScript check clean. Exit 0 |
| `npm run build` (web) | Built: 420 kB JavaScript, 128 kB gzipped |
| `make e2e` | **11 passed** (Chromium). Exit 0 |
| `make evaluate` | Seeds 101 to 106, 990 documents: type 100%; digital purchase orders 100% of fields; scans 95.8% exact, 99.8% ignoring spaces and case, 19.2% fully right. [Report](evaluations/textileflow/extraction.md) |
| `scripts/evaluation/evaluate_matching.py` (now part of `make evaluate`) | Seeds 201 to 203, medium preset, 8,229 supplier invoices: duplicate (90), price above order (80), quantity over receipt (152) and unsupported charge (67) each caught with 100% precision and recall; 0 clean invoices flagged. Rules and labels share an author. [Report](evaluations/textileflow/matching.md) |
| Invoice matching on the demo database | 2,754 invoices checked, 129 discrepancies, run from the Finance page |
| `make start`, `make stop` | Web and API answered; afterwards no process was left and ports 3010, 8010 and 54329 were free |
| `make backup`, then `make restore BACKUP=… DATABASE=textileflow_restore_check` | 34 tables, 196,811 rows identical to the live database |
| Generator, medium preset | 30 buyers, 50 suppliers, 200 SKUs, 2,000 orders, ~4,700 invoices, ~50,600 production records, ~92,500 movements, on-time 92% |
| Docker images, Compose, GitHub Actions | **Never run** (no Docker on this machine, no remote) |
| Large dataset | **Never loaded** |

OCR median time per scan was 1.8 s in one evaluation run and 3.4 s in a later one, while the app and a browser ran alongside. Machine load affects it; neither run was isolated.

## Changed in this session

Three-way invoice matching (`services/matching.py`, shared by the API and the evaluation), stored results with a finance accept-or-dispute review (migration 0003, permission `finance.write`), the Invoice matching page, and the `invoice.reconciliation.completed` v1 event. The first evaluation run flagged 86 unlabelled total mismatches; the cause was rounding (the generator rounds line amounts half-up), and a half-cent tolerance on line amounts fixed it, with a test.

Before that: Catalogue moved to knitwear with 200 SKUs and explicit units; monorepo layout of section 3; one database and non-superuser role per app; Next.js replaced by Vite, React Router and TanStack Query; factory time zone and operating mode; stock behind a labelled adapter; rework transition; catalogue and quotation create, edit and delete; Makefile with all section 12 commands; a header-matching bug in scan extraction fixed. See [CHANGELOG](CHANGELOG.md).

## Continue from here

```sh
make demo     # http://localhost:3010
make test
make e2e
```

**Next task: M3, supplier ranking and requisition drafts**, which are deterministic and need no model. Then the OpenAI-compatible provider, which needs a decision on a local model download (see TASKS).

# Changelog

## Unreleased

- Three-way matching of supplier invoices against purchase orders and accepted goods receipts: duplicate numbers, currency, header total, missing receipt, quantity over receipt or order, price above order, unsupported charges
- Results stored per invoice (migration 0003); finance accepts or disputes a discrepancy with a reason, audited; a later run with different issues clears the review. Nothing is paid or sent to a supplier
- Invoice matching page, for roles with `finance.read`; running and reviewing need the new `finance.write`
- Event `invoice.reconciliation.completed` v1 in the contracts package, written to the outbox
- `make evaluate` also scores matching on seeds 201 to 203

Fixed, found by the evaluation: line amounts rounded half-up by the generator were reported as total mismatches on 86 clean invoices.

## 0.2.0, 23 December 2026

Brought the first slice in line with the complete master specification (milestones M0 to M2).

- Catalogue is knitwear only (T-shirts, polos, sweatpants, hoodies); medium has 200 SKUs; fabric in KG, elastic and thread in M, cartons in CTN
- Monorepo layout of section 3: `packages/contracts`, `packages/demo-data`, `infrastructure/`, `datasets/`, `evaluations/`, `apps/textileflow/tests`
- Each application has its own database and a login role without superuser rights; PUBLIC may not connect
- Web app moved from Next.js to Vite, React Router and TanStack Query; same pages and tests
- Times shown in the factory's zone (`factory.timezone`, migration 0002); page header names the operating mode
- Physical stock goes through `services/stock.py`, labelled as the standalone local adapter until FactoryTrack exists
- Rework from quality control back to production, with a reason and no stock movement
- Create, edit and delete for buyers, products, SKUs, bills of materials and supplier quotations, audited; new permissions `catalogue.write` and `procurement.write`
- Makefile: setup, start, stop, seed, reset, test, e2e, lint, evaluate, backup, restore, demo; `scripts/bootstrap/bootstrap.sh`
- Extraction evaluation writes JSON and markdown to `evaluations/textileflow`
- CLAUDE.md, `.env.example`, known limitations, PRD and domain map

Fixed, each found by a test, an evaluation or a screenshot:

- A scan whose table header read "ItemCode" lost its order line, so the document could not become an order
- The readiness check for the web server used 127.0.0.1 while Vite listened on IPv6 localhost, and the browser test runner waited silently instead of failing

## 0.1.0, 21 December 2026

First working slice of TextileFlow.

- Deterministic generator for small, medium and large datasets, with labelled anomalies and 11 kinds of document
- Orders, stock ledger, reservations, approvals, audit trail and overview
- Purchase order reading from PDF, XLSX, CSV, text and images, with review and correction history
- Ten roles, session sign-in and separation between factories
- Python tests, browser tests and an extraction evaluation

Fixed before release, each found by a test or an evaluation:

- A doubtful date lost its warning after a second check, so a document could be submitted without confirmation
- The title "Buyer Order Sheet" was read as a buyer's name
- Order lines that could not be read disappeared instead of being flagged
- Generated workbooks contained the current time, so two runs with one seed could differ

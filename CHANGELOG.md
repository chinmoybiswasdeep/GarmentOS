# Changelog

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

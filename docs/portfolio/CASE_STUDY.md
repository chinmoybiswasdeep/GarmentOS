# Case study: GarmentOS

**What it is.** A portfolio project: three applications for a garment factory (orders and stock, fabric
inspection, floor tracking) and a shared Control Tower, built and tested on synthetic data on one machine. It
has no customer and has not run in a factory.

**Problem chosen.** In a small export garment factory, the same order is typed several times, stock lives in
registers, inspection results stay on paper and supplier invoices are checked by eye. Each gap is a place where
money or time leaks, and where a decision is made without the record that should inform it.

**Approach.**
- Separate applications with their own databases and roles, so one can fail or be replaced without the others:
  TextileFlow (orders, stock ledger, procurement, invoices, planning), VisionQC (inspection), FactoryTrack
  (batches, movements, transport).
- Changes travel as signed events through an outbox in the same transaction and an idempotent inbox; a
  reconciliation report compares the three, and an administrator replays what was set aside.
- A person approves every consequential step, bound to the version they saw; nothing is sent to a supplier,
  no machine or vehicle is controlled.
- AI where it was measured to help, with evidence attached: cited handbook answers, read-only tools for
  questions, a grounded dispute draft; anomaly scoring of fabric with a person reviewing.

**Evidence** ([evaluation summary](../validation/EVALUATIONS.md)):
- 7 business journeys pass end to end through the APIs, including a consumer outage, a relay crash and a dead
  event replay; 470 automated tests and 46 browser tests pass.
- Invoice matching found all 387 injected discrepancies in 8,229 synthetic invoices, with no false alarms.
- Purchase order rules read 99% of fields on known layouts and none on four new ones; a 4-billion-parameter
  local model read 93% of fields on the new ones. The application keeps rules plus a person, and the
  comparison shows where a model would be worth adding.
- Fabric inspection on generated images caught 98.6% of defects but sent two thirds of good images to a
  person; it fails on an unseen texture.
- A simulated comparison of dispatch rules found the optimiser no better than nearest-vehicle on average
  wait; a delay-risk model did not beat a one-line rule. Both results are reported as found.

**Limits.** Synthetic data written by the same author as the rules; one machine; no Docker run; no real
documents, fabric or floor ([KNOWN_LIMITATIONS](../KNOWN_LIMITATIONS.md)).

**What a pilot would need.** A site survey, a measured baseline, shadow mode before live use, and a manual
fallback ([pilot plan](../business/PILOT_PLAN.md)).

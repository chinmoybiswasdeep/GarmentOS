# CV bullets

Only completed, tested features, with measured figures and their scope. Use them as written or shorter; do
not add customers, deployments or savings.

- Built GarmentOS, a three-service garment factory platform (FastAPI, PostgreSQL, React) on synthetic data:
  orders and stock ledger, fabric inspection, floor tracking, with a shared operations console; 470 automated
  and 46 browser tests.
- Designed event integration between services with a transactional outbox, signed idempotent consumers,
  dead-event replay and cross-service reconciliation; 7 end-to-end journeys pass, including service outage
  and relay crash recovery.
- Implemented three-way invoice matching that found all 387 injected discrepancies in 8,229 synthetic
  invoices without false alarms.
- Evaluated rule-based against local-LLM purchase order extraction on held-out layouts: rules 0% of fields on
  new layouts, a local 4B model 92.8%; rules 99% on known layouts.
- Built fabric anomaly inspection (PatchCore on ONNX Runtime, 11.8 ms per image on CPU) with human review;
  on generated images, PR-AUC 0.881 against 0.851 for a statistical baseline.
- Simulated AGV dispatch rules in SimPy with paired seeds and an OR-Tools assignment policy; reported that the
  optimiser did not improve average wait over nearest-vehicle.
- Security work: threat model of 19 threats, tenant isolation tests in each service, security headers,
  refusal of unsafe production settings, secret scan, licence inventory and SBOM, tested backup and restore.

# Questions to prepare

Each is answerable from the code; the path says where to look.

**Data consistency**
1. Why does TextileFlow keep the stock ledger while FactoryTrack sees the physical movement? What happens to a
   floor move that changes nothing in the ledger? (`apps/textileflow/backend/textileflow/services/floor_posting.py`, `docs/DECISIONS.md`)
2. How is a request one transaction, and why is the event written in that same transaction?
   (`api/deps.py`, `context.py`, `packages/integration/garmentos_integration/relay.py`)
3. What stops two withdrawals from overdrawing one material? (`services/inventory.py`, `tests/test_inventory.py`)

**Outbox and inbox**
4. What happens if the relay dies after the consumer applied an event but before marking it sent? (journey E in `scripts/journeys.py`)
5. Why are retries jittered, and when does an event go dead? (`relay.py`)
6. What does reconciliation compare, and why does it read through APIs rather than databases? (`services/reconciliation.py`)

**Retrieval and permissions**
7. How does search keep a section from a role that may not read its department? (`services/knowledge.py`, `services/answers.py`)
8. Why screen documents for instructions at indexing, and what does that not catch? (`evaluations/textileflow/answers.md`)

**Tools and agents**
9. Why are the copilot's tools read-only and chosen by code? How is an answer with an invented number stopped? (`services/copilot.py`)
10. Why is an approval bound to a record version? (`services/approvals.py`)

**Edge buffering and devices**
11. How does the replay client survive a network outage without sending a capture twice? (`apps/visionqc/backend/visionqc/replay.py`)
12. What happens to a late, repeated or unknown scan? (`apps/factorytrack/backend/factorytrack/services.py`)

**Model evaluation**
13. Why were VisionQC thresholds set on the validation split only, and what does 66.7% of good images to review cost a factory? (`scripts/evaluation/evaluate_vision.py`)
14. Why did the logistic regression not beat a rule, and what would you need to make delay prediction worth it? (`scripts/evaluation/evaluate_forecast.py`)
15. Why keep rules for extraction when the model did better on new layouts? (`evaluations/textileflow/extraction_unseen.md`)

**Simulation**
16. Which assumptions flatter manual transport in the simulation? Why were the optimiser's settings chosen on other seeds? (`evaluations/factorytrack/dispatch.md`)

**Rollout and ROI**
17. What would you measure in the first four weeks of a pilot, and who would measure it? (`docs/business/PILOT_PLAN.md`)
18. Why does the ROI calculator refuse two benefits with the same driver, and keep capacity out of payback? (`scripts/roi/roi.py`)
19. What refuses to start in `FACTORY_PILOT` mode, and why refuse rather than warn? (`packages/integration/garmentos_integration/hardening.py`)

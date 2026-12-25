# Three timed demos

Each uses the seeded demo data and the steps of the [demo script](../DEMO_SCRIPT.md), which also has the setup,
the accounts and what to do when a step fails. Run `make demo-check` first: every step must say PASS.

Setup: `make start` (demo); for the AI parts `make llm` in a second terminal and `TEXTILEFLOW_MODE=FULL_AI make start`.
To start over on the demo data only: `make reset` (asks first; refused outside the local demo databases).

## 3-minute product tour

| Time | Show | Expected |
|---|---|---|
| 0:00 | Overview | Figures from three services, each with its definition, data mode and read time |
| 0:30 | Documents: upload a purchase order (demo script step 1) | Fields read, uncertain ones flagged; send for approval |
| 1:15 | Approvals as the factory owner | Approve; the order appears |
| 1:45 | Fabric inspection: an image from `datasets/synthetic/fabric/images/test` | Score, heat map, recommendation; a person decides |
| 2:20 | Timeline for the order | What each application recorded, in order |
| 2:45 | Close | Synthetic data; simulated readers, vehicles and camera; real inference and events |

## 5-minute demo: integrating a factory (forward-deployed engineering)

| Time | Topic | Show |
|---|---|---|
| 0:00 | The problem | Orders re-typed, stock on paper, inspection on a form, invoices checked by eye ([discovery](../business/DISCOVERY.md)) |
| 0:45 | Who owns which record | [Architecture](../architecture/ARCHITECTURE.md): one database per application; TextileFlow owns orders and stock; events between them |
| 1:30 | The integration journey | Demo script steps 2 and 3: a batch registered on the floor appears on the order; a rejection holds the batch and quarantines the stock, each application deciding for itself |
| 2:45 | Reliability | `make journeys` report, journey E: consumer down, relay crash, dead event replayed; **Event delivery** and **Reconciliation** pages |
| 3:45 | Pilot and money | [Pilot plan](../business/PILOT_PLAN.md) phases; [ROI](../business/ROI.md): cash kept apart from capacity, the example's inputs labelled as assumptions |
| 4:30 | Build or buy | [Build vs buy](../business/BUILD_VS_BUY.md): keep a working ERP; specialists for cameras, RFID and vehicles |

Failure example: stop FactoryTrack (`kill` the process in `.data/run/factorytrack.pid`), reject a roll, show the
event waiting on **Event delivery**, `make start` again, show it delivered once.

## 5-minute demo: applied AI

| Time | Topic | Show |
|---|---|---|
| 0:00 | Extraction | [Unseen-layout evaluation](../../evaluations/textileflow/extraction_unseen.md): rules 99% of fields on known layouts and 0% on new ones; the local model 93% on new ones; why the application still uses rules with a person checking |
| 1:00 | Retrieval with evidence | Handbook question (demo script step 5): citations, permission-filtered sources; an unanswerable question refused |
| 2:00 | Bounded tools and human review | Ask the records: tool calls in **AI runs**; a request to approve declined; dispute draft checked against records, approved by a person |
| 3:00 | Real vision inference | Inspection with heat map, model version and time; [vision evaluation](../../evaluations/visionqc/vision.md): 98.6% caught, 66.7% of good images still sent to a person |
| 4:00 | Failure modes | Unseen texture fails; noise pushes good fabric to rejection; delay-risk model did not beat a one-line rule ([forecast](../../evaluations/textileflow/forecast.md)) |

## What to say about evidence

Measured: everything in [EVALUATIONS.md](../validation/EVALUATIONS.md), on synthetic data, with commands.
Simulated: readers, vehicles, the floor, the camera. Not validated: any real factory, real documents, real
fabric, Docker deployment, load beyond one machine.

# Demo script

How to show GarmentOS in about ten minutes, and how to check beforehand that every step works. All data is synthetic. The readers, vehicles and camera are simulated; the model inference, database records and events between the applications are real.

## Before you start

```sh
make demo          # first time: toolchain, database, demo data, then starts everything
make start         # afterwards: TextileFlow, VisionQC, FactoryTrack, web app and the event relay
make demo-check    # walks the steps below through the APIs and prints PASS, FAIL or SKIP for each
```

Fabric inspection needs the vision model once: `make models` (downloads the models, about 2.4 GB in all) and `make fit-vision`, or `.venv/bin/python scripts/dev.py models --only vision` for the 47 MB vision backbone alone.

For the AI part, in a second terminal run `make llm`, then restart with `make stop` and `TEXTILEFLOW_MODE=FULL_AI make start`. Without that, the AI step is skipped and the screens say AI is off; nothing stands in for the model.

`make demo-check` adds a few ordinary records each time it runs (one purchase order and its order, a batch, an inspection with its review, two simulation runs). Its last line counts the steps; a skipped step is not a passed one.

Sign in at http://localhost:3010 with the addresses below and the `DEMO_PASSWORD` from `.env`. Use a separate browser window (or a private one) for each person, because two people approve each other's work.

| Person | Address |
|---|---|
| Merchandiser | merchandiser@demo.example |
| Factory owner (approver) | factory.owner@demo.example |
| Logistics operator | logistics.operator@demo.example |
| Production manager | production.manager@demo.example |
| Quality inspector | quality.inspector@demo.example |
| Finance officer | finance.officer@demo.example |

## The walkthrough

**1. A buyer's purchase order becomes an approved order (2 minutes).** As the merchandiser, open Documents and upload a purchase order (any `PURCHASE_ORDER` file from `datasets/synthetic/small/documents`, or a text file in the format `scripts/demo_check.py` writes). Show the fields read from the file, the ones marked uncertain, and what the order needs from stock. Correct or confirm what is flagged, then press **Send for approval**. As the factory owner, open Approvals, **Review the record** and **Approve**. Point out that the approval is bound to the version that was submitted: had the merchandiser changed the record after submitting, the approval would be refused. Open the new order.

**2. The order reaches the floor (1 minute).** As the logistics operator, open **Floor and movements**, register a batch (code, description, quantity) and type the order number in **Order**. Open the batch and **Record move** to QC with a reason. Back in the merchandiser's window, reload the order: **On the floor** lists the batch. Nothing was typed into TextileFlow; FactoryTrack announced the batch and the relay delivered the event.

**3. A fabric roll is inspected and rejected (2 minutes).** As the production manager, open **Fabric inspection**, choose an image from `datasets/synthetic/fabric/images/test`, put the batch code in **Batch or roll** and press **Inspect**. Show the score, the heat map and the recommendation. The model only recommends: the person who submitted the image cannot confirm a rejection. As the quality inspector, open the same inspection, choose **Reject**, give a reason and **Record decision**.

Then show where that decision went. The logistics operator's batch page says the batch is on hold, and the floor map lists it under alerts. The merchandiser's order shows "One batch is on hold" and the inspection with the person's decision. VisionQC never wrote to the other two databases: it published the review, FactoryTrack decided to hold the batch and said so, and TextileFlow showed it.

**4. Comparing two dispatch rules (1 minute).** As the logistics operator, open **Transport simulation** and **Run simulation** with the defaults. Show the two rules on the same seeds, the intervals and the paired difference. In the base case NEAREST cuts the mean wait but lengthens the longest wait (see [the report](../evaluations/factorytrack/dispatch.md)). The layout, demand and vehicles are made up; this compares rules, it does not predict a real floor.

**5. AI with evidence and a person in charge (2 minutes, FULL_AI only).** As the quality inspector, open **Handbook** and ask, for example, when a fabric roll is rejected on the four-point system. Show the citations and the sources the answer was allowed to use. As the finance officer, open **Invoice matching**, pick a discrepancy and press **Draft dispute with AI**. Show the trace under **AI runs**: each step, the numbers checked against the records, and that the draft waits for another person to **Approve and record dispute**. Nothing is sent to a supplier.

**6. Where it stands (1 minute).** Open the Overview: each figure has a definition and a source, computed by the API from the records. Close on [KNOWN_LIMITATIONS](KNOWN_LIMITATIONS.md): what is simulated, what was never run, and what is not built.

## The journeys, without a browser

`make journeys` runs journeys A to G on their own databases in about 20 seconds and writes
[JOURNEYS.md](validation/JOURNEYS.md): every step with what was expected and what happened, and what each
journey does not cover yet. To show one in the demo:

1. Run `python scripts/dev.py journeys E` and open the report: the roll is rejected while FactoryTrack is down,
   the event waits, the relay stops after sending and before marking, and the repeat changes nothing.
2. Copy the trace id from the report (for example `journey-e-…`). The trace reads only while the journey's
   services run, so for a live look, do the same steps by hand in `make start` with a header
   `X-Correlation-ID: demo-trace-0001` and open `/api/v1/integration/trace/demo-trace-0001` on each service.

## What not to say

- That it is production-ready, deployed, certified or used by a factory. It is not.
- That the vision model would work on real fabric. It has only seen generated images; see [the report](../evaluations/visionqc/vision.md).
- That the simulation shows savings. It compares two rules on an invented floor.
- That any number in the evaluation reports came from a real factory. All came from synthetic data, with the commands and seeds recorded.

## If a step fails

| Symptom | Likely cause |
|---|---|
| `make demo-check` cannot reach a service | `make start` was not run, or a port is in use; logs are in `.data/logs` |
| The batch or the hold never appears on the order | The relay is not running or cannot deliver; see `.data/logs/relay.log`. Undelivered events wait in each application's `outbox_event` table and are retried |
| Fabric inspection says no model is fitted | Run `make fit-vision` |
| The AI step is skipped, or the screens say AI is off | The API is not in FULL_AI mode, or `make llm` is not running |

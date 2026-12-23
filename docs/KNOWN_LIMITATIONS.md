# Known limitations

What does not work, or works only in a limited way, as of 23 December 2026. Each line says what was verified.

## Not built

- **The Control Tower does not exist.** Their synthetic FactoryTrack data is generated (stations, devices, AGVs, scans), but no application uses it.
- **AI covers two workflows only**: cited answers from the handbook and the invoice dispute draft. There is no copilot, forecasting, delay prediction, scheduling solver, or agent for purchase orders, procurement or production.
- **No procurement workflow** beyond quotations and invoice matching: no requisitions or supplier ranking yet.
- **Only order, batch and inspection events are delivered.** Material requirements, stock movements and invoice results have no consumer, and the relay marks them published without sending them. A rejected fabric roll is held in FactoryTrack and shown on the TextileFlow order, but TextileFlow's stock does not move to quarantine.
- **No screen for events that failed delivery.** After about 24 hours of failed attempts (296) a row gets `dead_at` and its last error and is not tried again; it can only be seen and reset in the database. Nothing alerts anyone.
- **Open audit findings.** Four P2 findings, part of a fifth (no alert for dead events) and nine P3 findings are not fixed: rework then cancel leaves finished goods on a cancelled order; one warehouse operator can move stock out of quarantine; a rejection naming an unknown batch holds nothing and tells no one; a batch hold is released by one person, not the two the synthetic quality manual asks for. See [AUDIT_REPORT.md](AUDIT_REPORT.md).
- **FactoryTrack does not own stock.** It tracks where labelled batches are, not quantities in a ledger; TextileFlow's standalone ledger is still the only stock record, and the two are not reconciled. Batches are not split, merged or consumed.
- **FactoryTrack's readers are simulated and speak HTTP, not MQTT.** `python -m factorytrack.devices` plays them; no real reader, tag or camera was connected. Each reader's credential is derived from one secret in `.env`, so anyone with that secret can act as any reader. Labels are codes; no QR image is printed or scanned.
- **A late read is kept but not placed in the history.** A read dated before a batch's last movement is stored and shown as an alert, but it does not insert an earlier stop into the batch's history.
- **The transport simulation is not a twin of any floor.** Layout, demand, speeds, handling times and batteries are made up. It leaves out vehicles blocking each other, station buffers, breakdowns, shifts and people. Two dispatch rules exist (FIFO and nearest pair); manual transport and an optimised assignment do not. NEAREST's longer worst wait has a likely cause (far requests passed over) that was not measured separately.
- **VisionQC has no MQTT or edge device path.** Captures arrive by upload or from the replay client, which reads files from a folder.

## Works, with limits

- **Stock lives in TextileFlow's standalone local ledger**, not in FactoryTrack as the specification intends. It is labelled as such. See [DECISIONS.md](DECISIONS.md#stock-ownership).
- **Only purchase orders are read into fields.** Other document types are recognised and stored.
- **Scanned purchase orders need a person.** On six unseen synthetic seeds, 19% of scans (5 of 26) had every field right; most errors are dropped spaces. See [the evaluation](../evaluations/textileflow/extraction.md). Digital files scored 100%, but they share three layouts with the development files, so this does not predict accuracy on a real buyer's documents.
- **Quarantined stock only grows.** There are no supplier returns or write-offs yet.
- **Catalogue edits are last-write-wins.** Orders have version checks; buyers, products, SKUs and quotations do not. Edits send only changed fields, and each change is audited with before and after values.
- **The quotation form lists the first 100 suppliers.** Enough for the small and medium datasets (15 and 50 suppliers), not for large (120).
- **Login throttling is per process.** Several API workers would need a shared store.
- **One factory is loaded.** Tests confirm a second factory cannot see the first one's data, but this is not a multi-tenant product.
- **Invoice matching has only been scored on synthetic invoices** whose errors were injected by the same author who wrote the rules; 100% there does not predict results on real invoices. Matching runs on request, over all invoices of the factory, not when an invoice arrives. Price tolerance is fixed at 0.5% in code. It does not handle credit notes, partial invoicing across several orders, or freight and tax lines agreed outside the purchase order (these are flagged as unsupported charges).
- **The handbook is synthetic and small** (5 documents, 26 sections), written by the same author as the questions used to score search and answers. Uploaded documents are not indexed. The answer prompt was revised three times while looking at those scores, so 31 of 33 is optimistic.
- **Search cannot tell when the handbook has no answer.** Best-match similarity ranged 0.75 to 0.91 for answerable questions and 0.53 to 0.74 for unanswerable ones, which overlap. Refusals come from the model, which refused 6 of 6 in the evaluation; there is no threshold behind them.
- **Prompt-injection screening is a list of patterns.** It held all 3 planted sections in the evaluation and none of the 26 real ones. Reworded instructions would pass it. Without it the model followed a planted instruction once in 3 probes.
- **Dispute drafts are checked for grounding, not reasoning.** The checks confirm each number appears in the records or cited policy, but not that it is used with the right meaning: one approved draft called the total amount at risk "a price difference" and gave a 30-day reply deadline taken from the escalation rule. Duplicate-invoice drafts also asked for a credit note and discussed quantities that do not matter. The approver must read the letter; nothing is sent from the system in any case.
- **The model server is mlx-lm on Apple silicon.** `make llm` works only on macOS arm64. Any OpenAI-compatible server can be set with `TEXTILEFLOW_LLM_URL`, but none other was tried. Its tool-call parser crashed on this model (`KeyError: 'arguments'`) in 3 of 4 trial agent runs, so the agent asks for JSON in the reply text instead of using tool calls.
- **Load was never tested.** Every measurement is one request at a time on one machine; a dispute draft takes about 9 s (p50). How the model server behaves with several users at once is unknown.
- **Changing the matching rules version re-records every result**, and each re-recorded match writes a new `invoice.reconciliation.completed` event to the outbox. Version 2 did this once for all 2,754 demo invoices.
- **VisionQC has only seen generated fabric.** Every image, defect and mask comes from `garmentos_demo_data.fabric`, written by the same author as the detector. No real fabric photograph, public dataset or camera was used; the scores in [the report](../evaluations/visionqc/vision.md) do not predict results on real fabric.
- **VisionQC sends most good fabric to a person.** On the test split 66.7% of good images were sent to review (94.4% of good jersey), to catch 98.6% of defects. Both textures share one pair of thresholds; per-fabric fitting is not built.
- **A new fabric breaks the model.** On an unseen twill PatchCore proposed rejecting every good image. Each fabric needs its own good images and thresholds.
- **The image check does not catch every bad capture.** It refused all blurred test images, but none of the noisy or unevenly lit ones; noise made PatchCore propose rejecting 38.9% of good images.
- **VisionQC depends on TextileFlow for sign-in.** It asks TextileFlow's session API who the user is and keeps the answer for 30 s, so a revoked session can still inspect for up to 30 s, and VisionQC refuses every request while TextileFlow is down.
- **`make restore` restores TextileFlow only.** `make backup` dumps the VisionQC and FactoryTrack databases and archives VisionQC's images, but nothing restores them yet.
- **The VisionQC and FactoryTrack screens live in TextileFlow's web app** (under `/quality` and `/floor`, proxied to each service), not in separate frontends.
- **All three applications share one event secret.** A consumer checks that each event type comes from its own publisher, but an application that holds the secret could still send any event type it publishes with made-up content. Rotating the secret means restarting all three.
- **Orders loaded from the dataset are unknown to FactoryTrack.** Loading writes no events, so FactoryTrack only knows orders created or changed after the relay first ran. A batch for an older order shows "not yet reported by TextileFlow".
- **Events between applications were tested on one machine.** The relay was checked with all services up, with a consumer refusing (HTTP 503) and with a consumer unreachable, using a stand-in HTTP transport in tests. A real network outage, a consumer down for hours, or two relays running at once were not tried. Event order is judged by the producer's clock.
- **Margins are estimates for demonstration.** This is not an accounting system and executes no payments.

## Never run

- **Docker images, Compose and the GitHub Actions workflow.** The development machine has no Docker and the repository has no remote. The Compose database init script (`infrastructure/database/init`) is untested for the same reason.
- **The large dataset** has never been loaded into the database.
- **`make bootstrap` from a clean machine.** The toolchain it installs was set up by hand first; the script repeats those steps but has not been run on a fresh checkout.

## Development machine

Apple M5, 10 cores, 24 GB memory, macOS 26.6. All measurements in this repository come from it, with one user and synthetic data.

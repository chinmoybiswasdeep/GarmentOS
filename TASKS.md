# Tasks

Ordered by milestone (section 18 of [the specification](docs/MASTER_SPEC.md)). Done items stay listed until the milestone closes.

## M0 to M2: TextileFlow slice (done)
- [x] Knitwear catalogue, 200 SKUs, explicit units and BDT/USD rates
- [x] Monorepo layout, Makefile and all section 12 commands
- [x] One database and non-superuser role per application
- [x] Vite, React Router and TanStack Query frontend
- [x] UTC storage, factory time zone display, operating mode label
- [x] Stock behind the labelled standalone adapter
- [x] Rework transition; cancellation rules documented
- [x] Create, edit, delete buyers, products, SKUs, BOMs, quotations

## Left over from M2
- [ ] Optimistic version checks on catalogue records (today last write wins; see KNOWN_LIMITATIONS)
- [ ] Supplier returns and write-offs, so quarantined stock can leave
- [ ] Search in the quotation form's supplier list (the first 100 only)

## Faster option (chosen 22 December 2026; see DECISIONS)
Target: the minimum MVP of section 13. Work in this order.
- [x] Local model runtime and OpenAI-compatible provider setting; record model, licence, size and measured speed
- [x] Document retrieval with citations and permission filters; question set with Recall@k, MRR and citation accuracy
- [x] One bounded agent workflow (invoice discrepancy explanation and dispute draft) with tool budget, approval gate and run trace
- [x] Screens: Handbook, AI runs with traces and approval, draft button in the invoice dialog; `make e2e-ai`
- [x] VisionQC demo: synthetic fabric images, image-processing baseline, one fitted anomaly model, stored inspection, review
- [x] FactoryTrack demo: virtual scans and movement, SimPy simulation comparing two dispatch policies with fixed seeds
- [x] Integration: outbox relay and idempotent consumers for order, batch and inspection events
- [x] Demo script, `docs/AUDIT_REPORT.md`, final status
- [x] Fix the audit's P1 findings (hold order, self-review, re-billing)
- [ ] Fix the audit's open P2 findings: rework then cancel, quarantine release in TextileFlow stock, unmatched rejections, two-person batch release, alert for dead events

## M3: TextileFlow AI (full scope, after the faster option)
- [x] Three-way matching of supplier order, receipt and invoice, scored against the generated labels; finance review page
- [ ] Supplier ranking with adjustable weights; requisition drafts for approval
- [x] OpenAI-compatible provider setting; choose and document a local model for offline use (a download the user must allow)
- [x] Retrieval over the handbook with pgvector, permission filters and citations; question set with Recall@k, MRR and citation accuracy
- [ ] Retrieval over uploaded documents (only the synthetic handbook is indexed)
- [ ] Questions written by someone other than the prompt's author, to score answers without tuning bias
- [x] LangGraph finance workflow (dispute draft) with budgets, approval gate and run trace
- [ ] LangGraph workflows for purchase orders, procurement and production
- [ ] Dispute drafts: check that each number is used with the right meaning, not only that it exists (see KNOWN_LIMITATIONS)
- [ ] Copilot with the typed tools of section 6 (the trace page exists); replay tests
- [ ] OR-Tools schedule with FCFS and EDD baselines
- [ ] Demand forecast, delay risk and inventory anomaly baselines

## M4 to M5: VisionQC
- [ ] Check the current licence and access terms of MVTec AD and AITEX; record them before any download
- [x] Image-processing baseline and one fitted anomaly model; evaluation report (synthetic fabric only)
- [x] Upload, inference, heat map, review by a second person; replay client with an offline queue and dead-letter file
- [ ] Fit each fabric article on its own, with its own thresholds (one shared line sends 94% of good jersey to a person)
- [ ] Evaluate on real or public fabric images once a dataset's terms allow it
- [x] A person's rejection holds the batch in FactoryTrack and shows on the TextileFlow order
- [ ] Quarantine reaching TextileFlow's stock ledger (needs the stock owner decided first)
- [ ] Edge loop over MQTT; restore of the VisionQC database and images

## M6 to M7: FactoryTrack
- [ ] Authoritative ledger; switch TextileFlow's stock adapter to it
- [x] Floor map from a layout file; virtual readers over HTTP with per-device credentials, heartbeats, offline queue and dead letters
- [ ] QR label images, MQTT (Mosquitto) instead of HTTP, simulated RFID beyond gate readers
- [x] SimPy transport model, virtual fleet with charging, FIFO and nearest-pair dispatch compared over fixed seeds
- [ ] Manual transport and OR-Tools assignment policies; congestion, station buffers, breakdowns, shifts
- [ ] Vehicle task list and live fleet view; genealogy and split or merge of batches

## M8 to M10
- [x] Outbox relay, signed events, idempotent consumers (order, batch, inspection)
- [ ] The four scenarios A to D end to end
- [ ] A screen to see and resend dead events; consumers for procurement and stock events
- [ ] Copy orders that existed before the relay ran (the loaded dataset never produced events)
- [ ] Control tower and cross-domain copilot
- [ ] Run Docker, Compose and CI; fix what breaks
- [ ] ROI calculator, FDE documents, learning guide, case study, demo scripts, interview questions
- [ ] `docs/AUDIT_REPORT.md` from an independent review

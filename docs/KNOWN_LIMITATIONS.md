# Known limitations

What does not work, or works only in a limited way, as of 23 December 2026. Each line says what was verified.

## Not built

- **VisionQC, FactoryTrack and the Control Tower do not exist.** Their synthetic FactoryTrack data is generated (stations, devices, AGVs, scans), but no application uses it.
- **No AI.** There is no language model provider, retrieval, agent workflow, copilot, forecasting, delay prediction or scheduling solver. `FULL_AI` mode is a label only.
- **No procurement workflow** beyond quotations and invoice matching: no requisitions or supplier ranking yet.
- **Events are written to an outbox table, but nothing publishes or consumes them.**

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
- **Margins are estimates for demonstration.** This is not an accounting system and executes no payments.

## Never run

- **Docker images, Compose and the GitHub Actions workflow.** The development machine has no Docker and the repository has no remote. The Compose database init script (`infrastructure/database/init`) is untested for the same reason.
- **The large dataset** has never been loaded into the database.
- **`make bootstrap` from a clean machine.** The toolchain it installs was set up by hand first; the script repeats those steps but has not been run on a fresh checkout.

## Development machine

Apple M5, 10 cores, 24 GB memory, macOS 26.6. All measurements in this repository come from it, with one user and synthetic data.

# GarmentOS

Software for running a garment factory: orders, documents, material and approvals in one place. It is a portfolio project built around a fictional Bangladeshi factory. **All data is synthetic**, and no real factory uses it.

GarmentOS is planned as three applications and a shared control tower. **Only the first slice of TextileFlow works today.**

| Application | Purpose | State |
|---|---|---|
| TextileFlow | Orders, documents, inventory, approvals | Core slice working. No AI agents, forecasting or scheduling yet |
| VisionQC | Fabric inspection with computer vision | Not started |
| FactoryTrack | Material tracking and factory simulation | Not started. Its demo data is already generated |
| Control tower | One view across all three | Not started |

![Overview page with order, delivery and margin figures](docs/images/overview.png)

## What works

- **Purchase order intake.** Upload a PDF, XLSX, CSV, text file or scan. TextileFlow reads it, checks every field against the catalogue, and asks a person about anything doubtful. A second person approves it before an order exists.
- **Order lifecycle.** Thirteen states with enforced transitions, amendments with version history, and gross margin per order.
- **Stock ledger.** Balances are sums of movements that the database refuses to edit or delete. Reservations, quarantine, counts and approved adjustments are built on it.
- **Approvals.** Each one covers a single version of a record. If the record changes, the approval no longer counts.
- **Overview.** Every figure shows its definition, calculation, source and period, and links to its records.

![A scanned order next to the fields read from it](docs/images/review.png)

## Run it

You need [uv](https://docs.astral.sh/uv/) and Node 20.9 or later. PostgreSQL is installed as a Python package, so Docker is not required.

```sh
uv sync --all-extras --all-packages
(cd apps/textileflow/frontend && npm ci)
uv run python scripts/dev.py setup     # database, migrations, about 200,000 demo rows
uv run python scripts/dev.py up        # http://localhost:3010
```

`setup` prints the ten demo accounts, one per role. They share the random `DEMO_PASSWORD` written to `.env`.

### Try the main flow

1. Sign in as `merchandiser@demo.example`. Under **Documents**, upload a `purchase_order` file from `datasets/synthetic/medium/documents`.
2. Check the highlighted fields, then select **Send for approval**.
3. In a private window, sign in as `factory.owner@demo.example` and approve it under **Approvals**.
4. Open the new order and select **Check and reserve materials**.

### Other commands

| Command (after `uv run python scripts/dev.py`) | Effect |
|---|---|
| `test` | Python tests against real PostgreSQL |
| `e2e` | Browser tests on a separate database. Needs `generate --size small` and `npx playwright install chromium` once |
| `reset` | Delete the demo data and load it again |
| `generate --size small\|medium\|large` | Write a dataset to `datasets/synthetic` |
| `db-stop` | Stop PostgreSQL |

`uv run python scripts/evaluate_extraction.py` scores document extraction.

## Measured results

Measured on an Apple M5 with 24 GB of memory. These are software measurements on synthetic data, not factory results.

| Purchase orders from seeds not used during development | Documents | Exact field match | Every field right |
|---|---|---|---|
| Digital files | 156 | 100.0% | 100.0% |
| Scanned images | 24 | 90.4% | 16.7% |

The digital score is high because the test files share three layouts with the files used in development. **It does not predict accuracy on a real buyer's documents.** Of the 47 wrong scan fields, 21 differ only in spaces or letter case, mostly buyer names. The other 26 are wrong or missing values, usually a whole order line that a person has to type in. See the [full evaluation](evaluations/textileflow/extraction.md).

On the medium dataset, the ten pages measured had a 95th percentile API time between 3 and 90 ms, with one user.

## Known limits

- Only purchase orders are read into fields. Other document types are recognised and stored.
- Reading is rule based. No language model is connected.
- Events are written to an outbox table, but nothing publishes them yet.
- Login throttling is per process, so several API workers would need a shared store.
- The Docker files and the CI workflow have never been run, because this machine has no Docker and the project has no remote repository.
- One factory is loaded. Tests confirm that a second factory cannot see its data, but this is not a multi-tenant product.
- Margins are estimates for demonstration. This is not an accounting system.

## More

[Status](PROJECT_STATUS.md) · [Tasks](TASKS.md) · [Architecture](docs/architecture/ARCHITECTURE.md) · [Decisions and assumptions](docs/DECISIONS.md) · [Integration contract](docs/architecture/INTEGRATION_CONTRACT.md) · [Changes](CHANGELOG.md)

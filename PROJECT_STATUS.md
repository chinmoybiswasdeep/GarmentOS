# Project status

Last updated: 21 December 2026

**Slice 1 (TextileFlow core) works, apart from the gaps listed below. Slices 2 to 8 have not been started.** The MVP is not complete.

## Decide before Slice 2

Parts 1 to 5 of the specification were not provided. Check the assumed choices in [DECISIONS.md](docs/architecture/DECISIONS.md) against them first.

## Slice 1

| Item | State |
|---|---|
| Synthetic dataset, documents and ground truth | Done |
| Database and migrations | Done |
| Order management | Done |
| Inventory management | Done. No supplier returns, so quarantine only grows |
| Purchase order upload | Done |
| Structured extraction | Rules and OCR done. The language model option is not built |
| Human approval | Done |
| Dashboard | Done |

## Acceptance criteria (Part 23)

| # | Criterion | State |
|---|---|---|
| 1 | Order becomes an approved record | Met |
| 2, 3 | Document questions, agent workflow | Not started |
| 4, 5 | Computer vision inspection | Not started |
| 6, 7, 8 | Material tracking, simulation, transport policies | Not started |
| 9 | Events link the applications | Contract and outbox only |
| 10 | Unified dashboard | TextileFlow dashboard only |
| 11 | Documented launch commands | Met for TextileFlow |
| 12 | Core workflows pass automated tests | Met for Slice 1 |
| 13, 14, 15 | Accurate documentation, limits, simulated parts labelled | Met for Slice 1 |

## Last verified

| Check | Result |
|---|---|
| Python tests on PostgreSQL 16 | 98 passed |
| Browser tests | 7 passed |
| Ruff, mypy, TypeScript, production web build | Clean |
| Extraction on six unseen seeds | See [the evaluation](docs/EXTRACTION_EVALUATION.md) |
| Docker images, Compose, CI workflow | **Never run** |
| Large dataset | **Never loaded** |

## Continue from here

```sh
uv run python scripts/dev.py up      # run the app
uv run python scripts/dev.py test    # Python tests
uv run python scripts/dev.py e2e     # browser tests
```

On the machine used so far, uv and Node are inside the project: `.tools/bootstrap/bin/uv` and `.tools/node/bin`. `dev.py` finds Node there by itself.

Next step: Slice 2, starting with three-way invoice matching. It is deterministic, its data and ground truth already exist, and the finance agent depends on it.

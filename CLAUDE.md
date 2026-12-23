# GarmentOS: working notes for coding agents

Read first: [docs/MASTER_SPEC.md](docs/MASTER_SPEC.md) (the specification), [PROJECT_STATUS.md](PROJECT_STATUS.md), [TASKS.md](TASKS.md), [docs/DECISIONS.md](docs/DECISIONS.md) and [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md).

## Commands

```sh
make help        # every command
make setup       # .env, PostgreSQL on 127.0.0.1:54329, migrations, demo data if empty
make start       # API :8010 and web :3010 in the background; `make stop` ends them
make test        # Python tests on real PostgreSQL, then the TypeScript check
make e2e         # Playwright, on its own database and ports 8011/3011
make lint        # ruff, ruff format --check, mypy
```

The toolchain is inside the project: `.tools/bootstrap/bin/uv`, `.tools/python` (CPython 3.12), `.venv`, `.tools/node/bin`. Use `.venv/bin/python`, not the system Python 3.9. Run uv with `UV_PYTHON_INSTALL_DIR=.tools/python`.

## Rules

- **Never fabricate results.** Record the exact command and its outcome. A test that was not run is not passing. A mock is not inference.
- **Never weaken a test to make it pass.** If a requirement changed, change the test to the new requirement and say so in the commit.
- **Ask before destructive or external actions**: deleting data you did not create, `make reset` or `make restore` on data someone else made, pushing, anything paid or anything that sends documents outside the machine. Do not push without permission.
- **Small commits on a branch** (`dev`), each with passing tests. End messages with the Co-Authored-By trailer the session gives.
- **No secrets in the repository.** `.env` is created locally with random values and is ignored. `.env.example` lists names only.
- **Synthetic data only.** Do not commit private or restricted data or images. Keep evaluation labels (`ground_truth/`) away from application inputs.
- **No claims beyond evidence**: no "production-ready", no certification, no customer, no savings that a pilot has not measured.

## How the code is arranged

- One database and one non-superuser role per application. Never write to another application's database; use its API or events (`packages/contracts`).
- TextileFlow business rules live in `apps/textileflow/backend/textileflow/services`. Each takes a `Context` (user, factory, transaction, audit, outbox). Physical stock goes through `services/stock.py` only.
- A request is one transaction, committed before the response (`Depends(get_session, scope="function")`).
- Money and quantities are `Decimal`; units come from the material and are never converted implicitly. Times are UTC in the database and shown in `factory.timezone`.
- State changes are audited; approvals bind to a record version.
- Tests run against real PostgreSQL. Each test gets its own database cloned from a migrated, seeded template.
- When you add a column, add an Alembic migration (`apps/textileflow/backend/migrations/versions`); never edit an applied one.

## Before you say something is done

Run `make lint`, `make test` and, for UI changes, `make e2e`. Update PROJECT_STATUS.md (what passed, with numbers), TASKS.md, CHANGELOG.md and KNOWN_LIMITATIONS.md when behaviour or limits change.

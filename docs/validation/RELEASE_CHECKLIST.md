# Release checklist

For each release, every line is done and its result written in [VALIDATION_REPORT.md](VALIDATION_REPORT.md)
with the date, the command and its exit status. A line that cannot be done is marked blocked, with the
reason, and the release is called partial.

## Proposed first release

**Version `0.1.0`**, tag `v0.1.0`, described as "portfolio demonstration on synthetic data". It is not a
pilot release: nothing in it has run in a factory. Nothing is tagged or pushed until the owner agrees.
Before tagging, the uncommitted work since 7a67fa7 has to be committed in reviewed steps on `dev`, and the
owner has to decide how `main` relates to `dev`.

## Before tagging

| # | Check | Command or place | State for 0.1.0 |
|---|---|---|---|
| 1 | Formatting, lint and types | `make lint` | See the validation report |
| 2 | Python tests on PostgreSQL, TypeScript check | `make test` | See the validation report |
| 3 | Browser tests | `make e2e` | See the validation report |
| 4 | Browser tests with the real model | `make llm`, then `make e2e-ai` | 3 passed on 25 Dec, after the copilot fix |
| 5 | Journeys A to G | `make journeys` | See the validation report |
| 6 | Evaluations reproduce | `make evaluate`, `make evaluate-ai`, `make evaluate-systems` | Reports dated in [EVALUATIONS.md](EVALUATIONS.md) |
| 7 | Backup and restore | `make restore-check` | Exit 0 on 24 Dec 2026 |
| 8 | No credentials in files or history | `.venv/bin/python scripts/validation/secret_scan.py --history` | Exit 0 |
| 9 | Licences and SBOM regenerated | `.venv/bin/python scripts/validation/licences.py` | 21 licences to review, 1 undeclared: see [LICENCES.md](LICENCES.md) |
| 10 | Dependency advisories | not run | **Blocked**: sends the dependency list to an outside service; needs the owner's permission |
| 11 | Colour contrast | `.venv/bin/python scripts/validation/contrast.py` | Exit 0 |
| 12 | Every route has a caller, every call a route | `.venv/bin/python scripts/validation/inventory.py` | Exit 0 |
| 13 | Internal links resolve | `.venv/bin/python scripts/validation/links.py` | Exit 0 |
| 14 | Compose file consistent | `make compose-check` | Exit 0 (structure only) |
| 15 | Compose stack runs | `docker compose --profile full up --build`, then [the steps in DEPLOYMENT.md](../operations/DEPLOYMENT.md#compose-path-not-run) | **Blocked**: no Docker on the development machine |
| 16 | Remote CI passes | GitHub Actions on the pushed branch | **Blocked**: needs a push, which needs permission |
| 17 | Fresh checkout sets up and runs | Copy of the working tree with no `.env`, `.data` or `.venv`; `make setup`, `make start`, `make demo-check` | See the validation report |
| 18 | Screenshots current | `make e2e` writes `docs/images/screens` | Taken 24 Dec 2026 |
| 19 | No open P0 or P1 finding | [AUDIT_REPORT.md](../AUDIT_REPORT.md) | None open after the second review (25 Dec); its P2 findings fixed, five P3 open |
| 20 | Status files describe what is true | PROJECT_STATUS, TASKS, CHANGELOG, KNOWN_LIMITATIONS | Updated with this release |

## Gates

The gates of the [integration specification](../INTEGRATION_SPEC.md) §16 and their state are kept in
[RELEASE_PLAN.md](RELEASE_PLAN.md). A gate marked blocked stays blocked until its evidence exists; it is
never marked passed because the rest of the release is ready.

## After tagging

- Record the tag, commit and date in CHANGELOG.md.
- Keep the backup taken before the release (`make backup`) until the next release has been checked.
- Rolling back is described in [DEPLOYMENT.md](../operations/DEPLOYMENT.md#upgrade-and-rollback).

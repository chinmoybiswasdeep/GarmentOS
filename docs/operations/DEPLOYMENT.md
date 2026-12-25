# Deployment

Two ways to run GarmentOS. The local path is the one that has been tested. The Compose path is written and
checked for structure, but it has **never been run**, because the development machine has no Docker.

| Path | Tested on | State |
|---|---|---|
| Local, no Docker (`make setup`, `make start`) | macOS 26.6 on Apple silicon (M5, 24 GB) | Used for every test, evaluation and screenshot. Also run from a fresh copy with no `.env`, `.venv`, `.tools` or `.data` (25 Dec): see the validation report |
| Docker Compose (`compose.yaml`) | — | Not run. `make compose-check` checks the file without Docker |
| GitHub Actions (`.github/workflows/ci.yml`) | — | Never run remotely: that needs a push, which the owner has not approved |

No other platform has been tried. The local chat model (`make llm`) uses MLX and so runs only on Apple silicon.
Elsewhere, point `TEXTILEFLOW_LLM_URL` at another OpenAI-compatible server on the same machine.

## Local path

```sh
make bootstrap   # uv, Python 3.12, Node, packages and Chromium, all inside the project folder
make setup       # .env with random secrets, PostgreSQL on 127.0.0.1:54329, migrations, demo data if empty
make start       # TextileFlow :8010, VisionQC :8020, FactoryTrack :8030, web :3010, event relay
make stop
```

`make setup` can be run again: it keeps `.env`, applies new migrations and loads data only into an empty
database. All files it creates stay in the project folder (`.tools`, `.venv`, `.data`, `.env`). Optional
parts: `make models` (2.4 GB of models, once), `make fit-vision`, `make llm`, and `make mqtt-setup` (after
which `make start` also runs the MQTT broker and FactoryTrack's ingestion worker).

**Health and readiness.** Each API answers `/ready` with 200 only when its database answers, and 503
`database_unavailable` otherwise (as does any request that needs the database); TextileFlow also has
`/health`, which says only that the process runs. Migrations are not checked there. The **Health** page
shows readiness for all three, events waiting, being retried and set aside per application, and the last
report of every reader and inspection station (a device that never reported is shown as never seen).

## Compose path (not run)

```sh
python3 scripts/dev.py setup                          # writes .env; Compose takes its secrets from it
docker compose --profile full up --build -d           # database, migrations, three APIs, relay, web on :3010
docker compose --profile full run --rm seed           # demo data, once, into empty databases
docker compose --profile textileflow up --build -d    # TextileFlow alone
docker compose --profile full down                    # stop; the volumes keep the data
```

- One image (`infrastructure/docker/python-services.Dockerfile`) runs all three APIs and the relay; the web
  image serves the built app with nginx and the same security headers as the local preview.
- Migrations run in a one-shot `migrate` service that the APIs wait for, so two workers never migrate at once.
- Every port binds to 127.0.0.1. Secrets come from `.env`; Compose stops if one is missing.
- Models are not in the images. They are mounted read-only from `.tools/models/embed` and
  `.data/visionqc/models`, so run `make models` and `make fit-vision` on the host first.
- Not included: the MQTT broker (readers can report over HTTP) and the local chat model.
- VisionQC and FactoryTrack ask TextileFlow who the signed-in person is, so they have no profile of their own.

Before anyone relies on it, someone with Docker has to run, in a fresh clone: build, migrate, seed, start,
check `/ready` for each service, `make demo-check` against it, stop, start again and check that the data is
still there, then back up and restore. Until then, treat the Compose path as unverified.

## Settings

Every setting is listed, with its purpose, in [`.env.example`](../../.env.example). The ones that matter
most:

| Setting | Effect |
|---|---|
| `TEXTILEFLOW_MODE` | `OFFLINE_DEMO` calls no model. `FULL_AI` calls `TEXTILEFLOW_LLM_URL`. `FACTORY_PILOT` refuses to start on demo settings |
| `VISIONQC_MODE`, `FACTORYTRACK_MODE` | `OFFLINE_DEMO` or `FACTORY_PILOT`, with the same refusal |
| `TEXTILEFLOW_LLM_URL` | Any OpenAI-compatible endpoint. A server on another machine is refused unless `TEXTILEFLOW_ALLOW_REMOTE_LLM=true` |
| `GARMENTOS_EVENT_SECRET` | Signs events. All three applications and the relay must share it |
| `TEXTILEFLOW_COOKIE_SECURE` | Set to `true` behind HTTPS |

**Model cost.** The default model runs on this machine and costs only electricity. Nothing in the code
limits spending on a hosted provider, so using one needs a budget set at the provider and the owner's
permission, because document text and invoice details would leave the machine.

## Upgrade and rollback

1. `make backup` (writes `.data/backups/<time>/`: one dump per database, TextileFlow's uploads and
   VisionQC's images).
2. Stop, update the code, `make setup` (applies new migrations), `make start`, then `make demo-check`.
3. To roll back: restore the backup taken in step 1 with the previous code (`make restore BACKUP=...`).
   Migrations have downgrade functions, but they have never been tested, so restoring is the rollback.

An administrator can switch VisionQC back to an earlier fitted model version, with a reason. Every inspection keeps the version that scored it.

**Backups.** They are kept on the same machine, with no copy elsewhere, no schedule and no automatic
deletion. `make restore-check` restores a fresh backup into throwaway databases and compares every table
and file with the live data. A pilot would need a schedule, an off-machine copy and a retention period
agreed with the factory.

**Reset.** `make reset` deletes the demo data and loads it again. It asks first, and refuses unless all
three databases are the local demo ones.

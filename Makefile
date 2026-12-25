# GarmentOS developer commands. `make help` lists them. Everything runs from this folder;
# PostgreSQL, Python and Node live under .data, .venv and .tools, so nothing system-wide changes.
PY  := .venv/bin/python
DEV := $(PY) scripts/dev.py
WEB := apps/textileflow/frontend
NODE_PATH := $(CURDIR)/.tools/node/bin:$(PATH)

.PHONY: fit-vision e2e-ai help bootstrap setup start stop seed reset test e2e journeys lint evaluate evaluate-ai backup restore restore-check evaluate-systems compose-check demo demo-check models llm index mqtt mqtt-setup

help:  ## list the commands
	@grep -E '^[a-z0-9-]+:.*## ' $(MAKEFILE_LIST) | sed 's/:.*## /\t/' | expand -t 12

bootstrap:  ## install the local toolchain (uv, Python 3.12, Node, packages, Chromium)
	sh scripts/bootstrap/bootstrap.sh

setup:  ## create .env, start PostgreSQL, migrate, load demo data if the database is empty
	@test -x $(PY) || sh scripts/bootstrap/bootstrap.sh
	$(DEV) setup

start:  ## run PostgreSQL, the API (:8010) and the web app (:3010) in the background
	$(DEV) start

stop:  ## stop what `make start` started, and PostgreSQL
	$(DEV) stop

seed:  ## load the medium dataset into an empty database (SIZE=small|medium|large)
	$(DEV) seed --size $(or $(SIZE),medium)

reset:  ## DELETE all demo data and uploads, then load again (asks first)
	$(DEV) reset --size $(or $(SIZE),medium)

test:  ## Python tests, then the TypeScript type check
	$(DEV) test
	cd $(WEB) && PATH="$(NODE_PATH)" npx tsc --noEmit

e2e:  ## browser tests on their own database and ports (8011, 3011)
	$(DEV) e2e

journeys:  ## journeys A to G through the three services' APIs, on their own databases and ports (8012-8032)
	$(DEV) journeys

e2e-ai:  ## browser tests of the AI screens with the real local model (needs `make llm` running)
	E2E_FULL_AI=1 $(DEV) e2e ai-full

# mypy runs without its incremental cache, which twice reported a module missing after files were added.
lint:  ## ruff, ruff format check and mypy
	.venv/bin/ruff check .
	.venv/bin/ruff format --check .
	.venv/bin/mypy --no-incremental apps/textileflow/backend/textileflow apps/visionqc/backend/visionqc apps/factorytrack/backend/factorytrack packages/contracts/garmentos_contracts packages/integration/garmentos_integration scripts/relay.py scripts/journeys.py

evaluate:  ## score extraction, matching, search, vision, dispatch, delay risk and demand (no model server needed)
	$(DEV) evaluate

evaluate-ai:  ## score handbook answers with the real model (needs `make llm` running); writes evaluations/textileflow
	TEXTILEFLOW_MODE=FULL_AI $(PY) scripts/evaluation/evaluate_answers.py
	TEXTILEFLOW_MODE=FULL_AI $(PY) scripts/evaluation/evaluate_extraction_unseen.py

backup:  ## dump databases and uploads to .data/backups/<UTC time>
	$(DEV) backup

restore:  ## restore BACKUP=<folder> (asks first); APP=<one app> DATABASE=<name> restores beside the live data
	@test -n "$(BACKUP)" || (echo "Usage: make restore BACKUP=<folder under .data/backups> [APP=textileflow|visionqc|factorytrack DATABASE=name]"; exit 2)
	$(DEV) restore "$(BACKUP)" --app $(or $(APP),all) $(if $(DATABASE),--database $(DATABASE))

compose-check:  ## check compose.yaml and its Dockerfiles without Docker (references, ports, secrets); builds nothing
	$(PY) scripts/validation/compose_check.py

evaluate-systems:  ## measure start-up, latency, concurrent load, event lag and backlog drain on throwaway databases
	$(DEV) evaluate-systems

restore-check:  ## back up, restore every application into throwaway databases, compare with live; changes nothing live
	$(DEV) restore-check

models:  ## download the local chat model (2.28 GB, Apple silicon), embedding model (67 MB) and vision backbone (47 MB)
	$(DEV) models

fit-vision:  ## fit VisionQC's anomaly model on synthetic fabric images (needs `make models`)
	$(DEV) fit-vision

mqtt-setup:  ## install the MQTT broker (amqtt) into .tools/mqtt; `make start` then runs it and the ingestion worker
	$(DEV) mqtt-setup

mqtt:  ## run the MQTT broker on 127.0.0.1:18830 in this terminal (device accounts from FactoryTrack)
	$(DEV) mqtt

llm:  ## run the local model server on 127.0.0.1:8090 in this terminal (for TEXTILEFLOW_MODE=FULL_AI)
	$(DEV) llm

index:  ## index the handbook for document search into an existing database
	$(DEV) index

demo:  ## setup, then start everything in the background
	@test -x $(PY) || sh scripts/bootstrap/bootstrap.sh
	$(DEV) demo

demo-check:  ## walk the MVP path against the running demo (`make start` first); adds records to it
	set -a; . ./.env; set +a; $(PY) scripts/demo_check.py

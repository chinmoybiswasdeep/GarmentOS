# GarmentOS developer commands. `make help` lists them. Everything runs from this folder;
# PostgreSQL, Python and Node live under .data, .venv and .tools, so nothing system-wide changes.
PY  := .venv/bin/python
DEV := $(PY) scripts/dev.py
WEB := apps/textileflow/frontend
NODE_PATH := $(CURDIR)/.tools/node/bin:$(PATH)

.PHONY: fit-vision e2e-ai help bootstrap setup start stop seed reset test e2e lint evaluate evaluate-ai backup restore demo demo-check models llm index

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

e2e-ai:  ## browser tests of the AI screens with the real local model (needs `make llm` running)
	E2E_FULL_AI=1 $(DEV) e2e ai-full

lint:  ## ruff, ruff format check and mypy
	.venv/bin/ruff check .
	.venv/bin/ruff format --check .
	.venv/bin/mypy apps/textileflow/backend/textileflow apps/visionqc/backend/visionqc apps/factorytrack/backend/factorytrack packages/contracts/garmentos_contracts packages/integration/garmentos_integration scripts/relay.py

evaluate:  ## score extraction, invoice matching and document search; writes evaluations/textileflow
	$(DEV) evaluate

evaluate-ai:  ## score handbook answers with the real model (needs `make llm` running); writes evaluations/textileflow
	TEXTILEFLOW_MODE=FULL_AI $(PY) scripts/evaluation/evaluate_answers.py

backup:  ## dump databases and uploads to .data/backups/<UTC time>
	$(DEV) backup

restore:  ## restore BACKUP=<folder> (asks first); DATABASE=<name> restores beside the live data
	@test -n "$(BACKUP)" || (echo "Usage: make restore BACKUP=<folder under .data/backups> [DATABASE=name]"; exit 2)
	$(DEV) restore "$(BACKUP)" --database $(or $(DATABASE),textileflow)

models:  ## download the local chat model (2.28 GB, Apple silicon), embedding model (67 MB) and vision backbone (47 MB)
	$(DEV) models

fit-vision:  ## fit VisionQC's anomaly model on synthetic fabric images (needs `make models`)
	$(DEV) fit-vision

llm:  ## run the local model server on 127.0.0.1:8090 in this terminal (for TEXTILEFLOW_MODE=FULL_AI)
	$(DEV) llm

index:  ## index the handbook for document search into an existing database
	$(DEV) index

demo:  ## setup, then start everything in the background
	@test -x $(PY) || sh scripts/bootstrap/bootstrap.sh
	$(DEV) demo

demo-check:  ## walk the MVP path against the running demo (`make start` first); adds records to it
	set -a; . ./.env; set +a; $(PY) scripts/demo_check.py

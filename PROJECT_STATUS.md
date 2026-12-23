# Project status

Last updated: 23 December 2026, on branch `dev`.

**Milestones M0 to M2 (TextileFlow vertical slice) meet their acceptance criteria below. Under the faster option chosen on 22 December 2026, the TextileFlow AI part of the section 13 MVP is built and measured: a local model, cited handbook answers and one approval-gated agent. VisionQC, FactoryTrack, integration and the demo script are not started**, so the minimum MVP of section 13 is not met yet.

## Milestones (section 18 of the specification)

| Milestone | State | Evidence |
|---|---|---|
| M0 Environment, decisions, PRD, domain map, contracts, tracker | Done | [DECISIONS](docs/DECISIONS.md), [PRD](docs/business/PRD.md), [domain map](docs/architecture/DOMAIN_MAP.md), `packages/contracts`, this file and [TASKS](TASKS.md) |
| M1 Shared infrastructure, migrations, seed, auth, UI shell | Done for TextileFlow | Alembic 0001 to 0005; deterministic generator; 10 roles; Vite shell with mode and time zone. One database and role per application |
| M2 TextileFlow slice: upload, extraction, review, approval, requirements, standalone stock adapter, dashboard, real browser and API tests | Done | Python and browser tests, below |
| M3 TextileFlow AI | Part done | Invoice matching ([report](evaluations/textileflow/matching.md)); local model behind an OpenAI-compatible setting; hybrid handbook search with role filters ([report](evaluations/textileflow/retrieval.md)); cited answers ([report](evaluations/textileflow/answers.md)); a LangGraph dispute-draft agent with approval and run traces ([report](evaluations/textileflow/agent.md)). Not built: supplier ranking, requisitions, copilot with typed tools, other workflows, scheduling, forecasting |
| M4, M5 VisionQC | Not started | Dataset licences (MVTec AD, AITEX) not yet checked |
| M6, M7 FactoryTrack | Not started | Synthetic floor data exists |
| M8 Integration and control tower | Not started | Outbox rows are written (now including `invoice.reconciliation.completed`); nothing publishes them |
| M9 Security, resilience, CI, deployment, ROI | Partly | Commands, backups and permissions exist; CI and Docker never run; no ROI calculator |
| M10 Documentation, demo scripts, audit | Partly | No `docs/AUDIT_REPORT.md` yet |

## Last verified, 23 December 2026

| Command | Result |
|---|---|
| `make lint` | ruff clean, 90 files formatted, mypy: no issues in 42 files. Exit 0 |
| `make test` | **161 passed** on PostgreSQL 16.15 with pgvector 0.8.7 (4 workers, 29 s), TypeScript check clean. Exit 0. Model replies in these tests are scripted; they test the checks, not the model |
| `make e2e` | **14 passed, 2 skipped** (Chromium). The API is pinned to OFFLINE_DEMO; the 2 skipped are the FULL_AI tests. Exit 0 |
| `make e2e-ai`, with `make llm` running | **2 passed** against the real local model: a cited answer and a refusal; a dispute drafted by finance, approved by the owner, invoice then disputed. Exit 0 |
| Web build | 442 kB JavaScript, 132 kB gzipped |
| `make evaluate` | Extraction: seeds 101 to 106, 990 documents: type 100%; digital purchase orders 100% of fields; scans 95.8% exact, 19.2% fully right ([report](evaluations/textileflow/extraction.md)). Matching, rules version 2: seeds 201 to 203, 8,229 invoices; the four labelled issue kinds each caught with 100% precision and recall ([report](evaluations/textileflow/matching.md)). Search: below |
| Handbook search (part of `make evaluate`) | 26 synthetic sections, 33 questions. Hybrid: Recall@1 90.9%, Recall@3 100%, MRR 0.955, p50 4.1 ms. Vector alone: Recall@1 97.0%, Recall@5 100%. Text alone: Recall@1 87.9%. 0 of 9 permission probes leaked ([report](evaluations/textileflow/retrieval.md)) |
| `make evaluate-ai` (real model, temperature 0) | Answers correct 31 of 33 by a literal scorer (one was a correct paraphrase); 6 of 6 unanswerable questions refused; 0 of 3 permission leaks; planted instruction followed 1 of 3 times without screening, 0 of 3 with it; p50 661 ms ([report](evaluations/textileflow/answers.md)). The prompt was revised three times against these same questions, so the numbers are optimistic |
| `scripts/evaluation/evaluate_agent.py` (real model) | 20 open discrepancies, 5 of each kind: 19 drafts reached approval, all on the first attempt; 1 failed the number check twice; p50 8.8 s, p95 12.7 s per run ([report](evaluations/textileflow/agent.md)) |
| Invoice matching on the demo database | 2,754 invoices checked, 129 discrepancies, USD 162,920.08 open at risk (USD 200,496.09 under rules version 1, which counted overlapping issues twice) |
| Local models | Chat: Qwen3-4B-Instruct-2507, 4-bit MLX (Apache-2.0, 2.28 GB, 414 s to download). Embeddings: bge-small-en-v1.5, quantised ONNX (MIT, 67 MB, 13 s). Served on 127.0.0.1 only; nothing leaves the machine |
| `make start`, `make stop` | Web and API answered; afterwards no process was left and ports 3010, 8010 and 54329 were free |
| `make backup`, then `make restore BACKUP=… DATABASE=textileflow_restore_check` | 34 tables, 196,811 rows identical (checked before migrations 0004 and 0005) |
| Docker images, Compose, GitHub Actions | **Never run** (no Docker on this machine, no remote) |
| Large dataset | **Never loaded** |

OCR median time per scan was 1.8 s in one evaluation run and 3.4 s in a later one, while the app and a browser ran alongside. Machine load affects it; neither run was isolated.

## Changed in this session

- **Invoice matching** (`services/matching.py`), stored results with finance review, and the Invoice matching page. Rules version 2 fixed a double count of amount at risk that was found by reading an agent draft.
- **Local AI.** `make models` downloads the two models into `.tools/models`; `make llm` serves the chat model with mlx-lm. `TEXTILEFLOW_MODE=FULL_AI` turns on model calls; in any other mode they return `ai_off` and there is no stand-in answer.
- **Handbook search** (`services/knowledge.py`, migrations 0004 and 0005): pgvector and full-text, fused by rank; departments filtered by role in SQL; sections that look like instructions to a model are held at indexing.
- **Cited answers** (`services/answers.py`) and the **dispute-draft agent** (`services/finance_agent.py`), both traced step by step in `ai_run` and `ai_step`. The draft needs approval by someone other than the requester, bound to a hash of the exact text; approval records a dispute and sends nothing.
- **Screens**: Handbook, AI runs with step traces and approval, and "Draft dispute with AI" in the invoice dialog.

See [CHANGELOG](CHANGELOG.md).

## Continue from here

```sh
make demo     # http://localhost:3010
make test
make e2e
```

For the AI screens, in a second terminal: `make llm`, then start the API with `TEXTILEFLOW_MODE=FULL_AI make start`.

**Next task: the VisionQC demo** of the faster option (see TASKS): synthetic fabric images, an image-processing baseline, one fitted anomaly model, stored inspections and review.

# Finance dispute agent evaluation (real model)

Run 2026-12-23T03:09:44+00:00 on macOS-26.6-arm64-arm-64bit. Workflow invoice_dispute_draft v1, provider 127.0.0.1:8090, weights mlx-community/Qwen3-4B-Instruct-2507-4bit@50d42775 (if served by `make llm`). The first 5 open discrepancies of each kind, by id, from the demo data (synthetic).

Passing the checks means a draft is grounded (citations given, numbers from the records or policy, invoice and order named), not that it is well reasoned. Every draft is in agent.json; an approver reads it before anything is recorded, and nothing is ever sent to a supplier.

| Measure | Result |
|---|---|
| Drafts that reached approval | 19 of 20 |
| ... on the first draft / after the one retry | 19 / 0 |
| Runs that failed | 1 |
| Reached approval, price above order | 5 of 5 |
| Reached approval, quantity over receipt | 5 of 5 |
| Reached approval, duplicate invoice | 5 of 5 |
| Reached approval, unsupported charge | 4 of 5 |
| Latency per run, p50 / p95 | 8791.5 / 12738 ms |
| Tokens per run, mean | 1192 |

Problems found by the checks (each draft and retry counted):

- These numbers are not in the records or the policy: 2

## Failed runs

- UNSUPPORTED_CHARGE (match 118): The draft did not pass the checks after a retry; [["These numbers are not in the records or the policy: ['1810']. Copy figures exactly."]]

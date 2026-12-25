# User guides

One guide per area of the web app. Each lists who uses it, the everyday tasks, what the system checks and
what to do when something is refused. Sign in with a demo account (`<role>@demo.example`, password
`DEMO_PASSWORD` from `.env`); a page or button you may not use is hidden or says so.

| Guide | Sidebar pages | Main roles |
|---|---|---|
| [Orders, documents, stock and suppliers](textileflow.md) | Orders, Documents, Buyers and products, Procurement, Invoice matching, Production planning, Inventory, Suppliers | Merchandiser, procurement officer, warehouse operator, production manager, finance officer |
| [Fabric inspection](inspection.md) | Fabric inspection | Quality inspector, administrator |
| [Floor, batches and transport](floor.md) | Floor and movements, Transport tasks, Transport simulation | Warehouse and logistics operators, production manager, quality inspector |
| [Control Tower](control-tower.md) | Overview, Alerts, Timeline, Approvals, Health, Event delivery, Reconciliation, Audit trail | Factory owner, administrator, managers, auditor |
| [AI features](ai.md) | Ask the records, Handbook, AI runs, document fields | Everyone who reads; AI answers need `TEXTILEFLOW_MODE=FULL_AI` and `make llm` |

Roles: factory owner, administrator, merchandiser, procurement officer, production manager, finance officer,
quality inspector, warehouse operator, logistics operator, read-only auditor. The auditor reads everything it
may and changes nothing.

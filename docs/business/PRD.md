# Product requirements

The full requirements are in [MASTER_SPEC.md](../MASTER_SPEC.md). This page states the product in one place and keeps the assumptions that nobody has checked with a real factory.

## Problem

A small or medium knitwear factory in Bangladesh runs on spreadsheets, email and paper. Buyer purchase orders arrive as PDFs, workbooks and phone photos and are retyped. Material shortages show up when a line is waiting. Nobody can say, from one place, which orders are late, why, and what they will earn.

## Who uses it

| Role | Needs from GarmentOS |
|---|---|
| Factory owner | Delivery performance, margin and approvals that matter, without chasing people |
| Merchandiser | Turn buyer documents into orders quickly and correctly; keep buyers and styles up to date |
| Procurement officer | Know what to buy, from whom, and by when; keep supplier quotations current |
| Production manager | Know which orders can start; approve stock corrections |
| Finance officer | Match supplier invoices to orders and receipts; see estimated margin |
| Quality inspector | Record inspections and quarantine bad material (VisionQC, later) |
| Warehouse and logistics operators | Record counts, moves and shipments |
| Auditor | Read everything, change nothing |

## Scope by milestone

| Milestone | What a user can do when it is done | State |
|---|---|---|
| M0 to M2 | Upload a purchase order, correct it, get it approved, check materials, move it through production and shipment; maintain the catalogue; see a dashboard with defined metrics | Done, see [PROJECT_STATUS.md](../../PROJECT_STATUS.md) |
| M3 | Ask questions of documents with citations; let bounded AI workflows draft orders, requisitions and invoice matches for approval; compare schedules | Not started |
| M4 to M5 | Inspect fabric images with a fitted anomaly model, review results, quarantine through approval | Not started |
| M6 to M7 | Track material physically, simulate the floor and a virtual vehicle fleet, compare dispatch policies | Not started |
| M8 to M10 | Run the four cross-application scenarios, use one control tower, read the documentation and audit | Not started |

## Non-goals

- Payments, certified accounting or tax filing
- Control of real machinery or vehicles
- Claims about a real factory's savings before a pilot measures them
- Multi-tenant hosting

## Unvalidated assumptions

None of these has been confirmed with a real factory. Each would be checked in discovery (see section 15 of the specification) before a pilot.

| Assumption | Where it shows up | Risk if wrong |
|---|---|---|
| Buyer orders arrive mostly as digital files, sometimes as scans | Document intake | Scans need much more human checking (19% of synthetic scans were read fully right) |
| One approval by a second person is enough for an order | Approval workflow | Some factories may want two approvers or value limits |
| Knit fabric is bought and issued in kilograms | Units, BOMs | Conversion to metres or rolls would need explicit, recorded factors |
| A 3% material allowance is typical | Generated data only | Shortage figures in the demo would be off |
| Staff have a browser on a desktop or phone | Whole UI | A kiosk or offline mode would be needed |
| Exchange rates can be fixed per period | Margin | Margins in mixed currencies could mislead |

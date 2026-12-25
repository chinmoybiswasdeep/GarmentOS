# Orders, documents, stock and suppliers (TextileFlow)

## Take in a buyer's order

1. **Documents**: upload the order (PDF, XLSX, CSV, TXT or a scanned PNG, up to 10 MB). The type is detected
   from the file's content, not its name.
2. Open the document. Each extracted field shows where it was read. Fields the rules could not read, or read
   with doubt (a date that could be day-month or month-day), are marked for you to check.
3. Correct what is wrong and create the order. A missing delivery date or an unknown SKU stops the order until
   fixed. Layouts the rules have never seen are not read at all (see the
   [evaluation](../../evaluations/textileflow/extraction_unseen.md)): enter those by hand on **Orders**.
4. The order goes through validation and approval. **The person who submitted it cannot approve it.** An
   approval is tied to the order's version: if someone changes the order meanwhile, approve again.

## Stock

- **Inventory** shows each material by location: free, reserved, in quarantine. Every change is a ledger
  movement; nothing is edited in place.
- A received roll that fails inspection goes to quarantine. Release, return to the supplier or write-off
  needs two people: one asks, another decides.
- Floor movements reported by FactoryTrack are answered once by the ledger (posted, no effect or rejected);
  the answer shows on both sides.

## Shortages and supplier orders

- **Procurement** lists shortages against free stock and incoming orders. Suppliers are ranked by price
  (with minimum order quantity), lead time and their delivery and quality history; you can change the weights.
- A requisition needs approval by someone else. **Nothing is sent to a supplier**: the approved order is an
  internal record; sending it stays a person's job.
- Receipts are booked against the supplier order; fabric can be held for inspection on receipt.

## Production planning

**Production planning** builds a plan for open orders with an optimiser and shows it beside first-in-first-out
and earliest-due-date plans, with lateness for each. A plan is approved, then released; releasing announces
dates and starts nothing on the floor. The model covers one shift a day and a Friday holiday.

## Supplier invoices

**Invoice matching** (finance roles) compares each supplier invoice with its order and receipts: price above
order, quantity above receipt (including earlier invoices on the same order), duplicates and charges with no
order line. Each discrepancy is accepted or disputed with a reason. A dispute letter can be drafted with AI
(see [AI features](ai.md)); a person approves it, and nothing is sent.

## Exports

Orders, Inventory, Invoice matching and Audit trail have a CSV export for those allowed to see the page. It
stops at 5,000 rows and says so; a cell a spreadsheet would run as a formula starts with an apostrophe.

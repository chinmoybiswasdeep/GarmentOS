# Factory discovery

A questionnaire and workflow map for a first visit to a small or medium garment manufacturer in Bangladesh
(knit or woven, roughly 300 to 1,500 workers, export orders). **No factory has been interviewed for this
project.** Everything under "as-is" is an assumption to be checked on site; the questions exist to replace
those assumptions with facts. Record each answer with who gave it and how it was checked.

## How to run the visit

1. Half a day on the floor before any meeting: follow one order's fabric from the store to the dispatch bay.
2. Interviews of 30 to 45 minutes, one role at a time (merchandising, store, cutting, sewing, finishing,
   quality, commercial or accounts, IT, the owner or general manager).
3. Collect one week of real records as copies: an order sheet, a store issue register, a cutting report, a
   line output sheet, an inspection report, a supplier invoice. Agree in writing what may be copied and
   where it is kept; personal data stays at the factory.
4. Write the as-is map back to the factory and have them correct it before proposing anything.

## Questions

| Area | Ask | Why it matters to GarmentOS |
|---|---|---|
| Order intake | How do buyer orders arrive (email PDF, buyer portal, spreadsheet)? How many a month? Who re-types them, and how long does one take? How often is an order changed after confirmation? | Whether document extraction is worth it; which layouts to test first ([extraction evaluation](../../evaluations/textileflow/extraction_unseen.md)) |
| Costing and margin | Who costs an order, from what? Is consumption per garment known per style? | Material requirements and margin need a bill of materials |
| Procurement | How are fabric and trims ordered? From how many suppliers? How is a late supplier noticed? | Shortage and supplier ranking need lead times and history |
| Store | Paper register, spreadsheet or ERP? Are rolls labelled? How often is stock counted, and how far off is the count? | The ledger is only useful if receipts and issues are recorded the same day |
| Cutting | How is fabric issued to cutting? How is waste recorded? | Issue and consumption records drive the ledger |
| Sewing | How is line output counted (hourly board, tablet, nothing)? What stops a line most often? | Production records, plan accuracy |
| Finishing and QC | Where is fabric inspected (4-point system?), by whom, on what share of rolls? What happens to a rejected roll? | VisionQC only makes sense where inspection already happens and a person decides |
| Dispatch | How are cartons and shipments recorded? Who confirms ex-factory dates? | Shipped date and on-time measures |
| Finance | How are supplier invoices checked against the order and receipt? How many disputes a month, and what do they recover? | Invoice matching value; the ROI's "overbilling" line |
| Existing systems | Which ERP, MES or WMS, if any? Who supports it? Can it export or accept data (files, API, database)? | Build alongside, not instead of, what works |
| Machines and network | Wi-Fi coverage on the floor? Any machine counters, PLCs or RFID? Power cuts per week? | Device tracking and edge buffering |
| Data quality | Are style, colour and size codes the same everywhere? Duplicates? | Matching and tracking fail on inconsistent codes |
| People | Who would use each screen? Reading level, language, phone or desktop? Shift pattern? | Screen design, training, roles |
| Cost limits | What budget, over what period, and who approves it? | ROI inputs and pilot scope |
| Change | What was tried before and why did it stop? Who would resist and why? | Pilot design and training |

### If the business is trading or wholesale only

Skip cutting, sewing, line output and inspection. Ask instead: stock locations, how stock is counted and
reconciled, supplier orders and receipts, landed cost, selling price and margin per item, and how customer
orders are reserved against stock. TextileFlow's inventory, procurement, invoice matching and margin views
apply; VisionQC, FactoryTrack's floor and production planning do not.

## As-is and to-be (assumed until the visit)

| Step | As-is (assumption) | To-be with GarmentOS | Owner of the record |
|---|---|---|---|
| Buyer order | PDF by email, re-typed into a spreadsheet | Upload; fields extracted and checked; a person corrects and approves | TextileFlow |
| Material need | Merchandiser's spreadsheet | Calculated from the bill of materials, minus free stock | TextileFlow |
| Supplier order | Phone and email | Requisition ranked by price, lead time and history, approved by a second person; sending stays manual | TextileFlow |
| Receipt | Store register | Receipt booked to the ledger; fabric held until inspected | TextileFlow |
| Fabric inspection | Inspector with a light table, paper form | Camera image scored; a person accepts or rejects; a rejection holds the batch | VisionQC, FactoryTrack |
| Movement on the floor | Verbal, trolleys | Labelled batches scanned at stations; transport requests | FactoryTrack |
| Production plan | Whiteboard | Plan compared with FIFO and earliest-due-date, approved before release | TextileFlow |
| Supplier invoice | Checked by eye, if at all | Matched against order and receipt; discrepancies to a person | TextileFlow |
| Management view | Calls and spreadsheets | Overview, alerts, timeline, reconciliation | Control Tower |

## Requirements and acceptance criteria for a pilot

Each criterion is measured against the baseline recorded in the first weeks of the pilot, on the factory's
own data, by the factory's own people.

| Requirement | Acceptance criterion |
|---|---|
| Orders are entered once | 95% of pilot-scope orders created from the uploaded document with no re-typing; every correction recorded |
| Stock matches the store | Physical count within 2% of the ledger for pilot materials, at two counts four weeks apart |
| Inspection assists, a person decides | Every rejection reviewed by a person; defects missed by the system counted from the manual re-check sample |
| Invoices are checked | Every pilot supplier invoice matched; every discrepancy decided with a reason |
| Batches can be found | 95% of pilot batches found where the system says, in a weekly spot check |
| Nothing is lost | Backups restored successfully once a month (`make restore-check`) |

These targets are proposals for the factory to change, not results.

## Who does what (pilot)

R: responsible, A: accountable, C: consulted, I: informed.

| Activity | Owner / GM | Merchandising | Store | Quality | Production | Accounts | IT | Implementer |
|---|---|---|---|---|---|---|---|---|
| Pilot scope and budget | A | C | C | C | C | C | C | R |
| Baseline measurement | I | R | R | R | R | R | C | A |
| Data cleaning (codes, units) | I | R | R | C | C | C | C | A |
| Network, devices, backups | I | | | | | | R | A |
| Inspection thresholds and review | I | | | A/R | C | | | C |
| Training | I | C | C | C | C | C | C | R/A |
| Go or no-go after the pilot | A | C | C | C | C | C | C | R |

## Choosing vendors

See [BUILD_VS_BUY.md](BUILD_VS_BUY.md). Ask every vendor for a reference site that runs the same version, a
written data export format, the support hours in Bangladesh time, and what happens to the data when the
contract ends.

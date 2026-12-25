# Domain map

Who owns which data (section 4 of [the specification](../MASTER_SPEC.md)). Shared IDs do not give shared write access: an application changes only its own data and learns about the rest through APIs and [events](INTEGRATION_CONTRACT.md).

| Domain | Owner | Entities | State (25 Dec 2026) |
|---|---|---|---|
| Commercial | TextileFlow | buyer, product, SKU, bill of materials, sales order and lines, amendments, sales invoice | Built |
| Procurement | TextileFlow | supplier, quotation, requisition, supplier purchase order, goods receipt with inspection, supplier invoice and matching | Built; nothing is sent to a supplier |
| Approvals and audit | Each application; the Control Tower counts and links the others' | approval request and events, audit log | Built |
| Documents | TextileFlow | document, extracted field, correction | Built for purchase orders |
| Stock ledger | **TextileFlow** | movement ledger, reservation, count, adjustment, quarantine disposition | Built. The master specification gave it to FactoryTrack; the integration specification keeps it in TextileFlow |
| Physical location of batches | FactoryTrack | batch, station, scan, movement, lineage | Built; TextileFlow posts or refuses each physical movement once |
| Planning | TextileFlow | production line, schedule | Built (CP-SAT with FIFO and EDD baselines, approval and release) |
| Inspection | VisionQC | station, device, inspection, image, review, model version | Built on synthetic images |
| Floor and fleet | FactoryTrack | layout, device, transport task, virtual vehicle, simulation run | Built with simulated devices and vehicles |
| Copies of other applications' records | The reader | TextileFlow's floor batch, quality result and floor observation; FactoryTrack's known order | Built from events; shown only to roles the owning application allows (floor and quality copies) |

## TextileFlow entities

```mermaid
erDiagram
  FACTORY ||--o{ BUYER : has
  FACTORY ||--o{ PRODUCT : makes
  PRODUCT ||--o{ SKU : "comes in"
  PRODUCT ||--o{ BOM_ITEM : needs
  MATERIAL ||--o{ BOM_ITEM : "used in"
  SUPPLIER ||--o{ SUPPLIER_QUOTATION : offers
  MATERIAL ||--o{ SUPPLIER_QUOTATION : priced
  BUYER ||--o{ SALES_ORDER : places
  SALES_ORDER ||--|{ SALES_ORDER_LINE : contains
  SKU ||--o{ SALES_ORDER_LINE : ordered
  SALES_ORDER ||--o{ ORDER_STATUS_HISTORY : records
  SALES_ORDER ||--o{ MATERIAL_RESERVATION : holds
  MATERIAL ||--o{ INVENTORY_MOVEMENT : moves
  SKU ||--o{ INVENTORY_MOVEMENT : moves
  DOCUMENT ||--o{ EXTRACTED_FIELD : yields
  DOCUMENT |o--o| SALES_ORDER : "becomes"
  SUPPLIER ||--o{ SUPPLIER_PO : receives
  SUPPLIER_PO ||--|{ SUPPLIER_PO_LINE : contains
  SUPPLIER_PO_LINE ||--o{ GOODS_RECEIPT : "delivered by"
  APPROVAL_REQUEST ||--o{ APPROVAL_EVENT : logs
```

Every business table carries `factory_id`, and every query filters on it. `inventory_movement`, `audit_log` and `order_status_history` refuse updates and deletes at the database level.

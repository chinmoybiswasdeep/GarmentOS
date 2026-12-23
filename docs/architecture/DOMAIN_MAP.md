# Domain map

Who owns which data (section 4 of [the specification](../MASTER_SPEC.md)). Shared IDs do not give shared write access: an application changes only its own data and learns about the rest through APIs and [events](INTEGRATION_CONTRACT.md).

| Domain | Owner | Entities | State |
|---|---|---|---|
| Commercial | TextileFlow | buyer, product, SKU, bill of materials, sales order and lines, amendments, sales invoice | Built |
| Procurement | TextileFlow | supplier, quotation, supplier purchase order, goods receipt record, supplier invoice | Partly: quotations editable; orders, receipts and invoices from the dataset only |
| Approvals and audit | TextileFlow (Control Tower later shows all) | approval request and events, audit log | Built |
| Documents | TextileFlow | document, extracted field, correction | Built for purchase orders |
| Physical stock | **FactoryTrack** | movement ledger, batch, location, reservation, count, adjustment | Built inside TextileFlow as the standalone local adapter until FactoryTrack exists |
| Planning | TextileFlow | production line, work order, schedule | Lines and hourly records from the dataset; no planning yet |
| Inspection | VisionQC | station, device, inspection, image, model version, disposition | Not started |
| Floor and fleet | FactoryTrack | station graph, device, telemetry, transport task, vehicle, simulation run | Data generated; not started |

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

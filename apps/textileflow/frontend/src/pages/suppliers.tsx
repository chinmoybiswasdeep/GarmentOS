import { useState } from "react";
import { type FieldSpec, RecordForm } from "@/components/record-form";
import { useUser } from "@/components/shell";
import { SimpleList } from "@/components/simple-list";
import { Heading, Tag } from "@/components/ui";
import { date, number, type Paged, useApi, words } from "@/lib/api";

const percent = (v: any) => (v === null ? "–" : `${number(v, 1)}%`);

export default function Suppliers() {
  const user = useUser();
  const canWrite = user.permissions.includes("procurement.write");
  const [tab, setTab] = useState<"suppliers" | "quotations">("suppliers");
  const [editing, setEditing] = useState<{ row?: any }>();
  return (
    <>
      <Heading title="Suppliers" note={tab === "suppliers" ? "Calculated from recorded deliveries. These figures show what happened, not why." : "Prices are per unit of the material, in the quotation's currency."}>
        {canWrite && tab === "quotations" && <button className="btn btn-main" onClick={() => setEditing({})}>New quotation</button>}
      </Heading>
      <div className="mb-3 flex gap-2">{(["suppliers", "quotations"] as const).map((t) => <button key={t} aria-pressed={tab === t} className={`btn ${tab === t ? "border-primary! bg-info-wash" : ""}`} onClick={() => setTab(t)}>{words(t)}</button>)}</div>
      {tab === "suppliers"
        ? <SimpleList key="s" path="/suppliers" search="Supplier name or code" columns={[{ label: "Supplier", cell: (s) => <><span className="font-medium">{s.name}</span> <span className="text-muted">{s.code}</span></> }, { label: "Country", cell: (s) => s.country }, { label: "Supplies", cell: (s) => words(s.category) },
            { label: "Deliveries", num: true, cell: (s) => number(s.receipts) }, { label: "On time", num: true, cell: (s) => percent(s.on_time_percent) }, { label: "Rejected on arrival", num: true, cell: (s) => percent(s.rejected_percent) }]} />
        : <SimpleList key="q" path="/quotations" columns={[
            { label: "Material", cell: (q) => q.material }, { label: "Supplier", cell: (q) => q.supplier },
            { label: "Unit price", num: true, cell: (q) => `${q.currency} ${number(q.unit_price, 4)} / ${q.uom}` }, { label: "Lead time", num: true, cell: (q) => `${q.lead_time_days} days` },
            { label: "Minimum order", num: true, cell: (q) => `${number(q.min_order_qty)} ${q.uom}` },
            { label: "Valid until", cell: (q) => <>{date(q.valid_until)} {q.expired && <Tag value="Expired" tone="warn" />}</> },
            ...(canWrite ? [{ label: "", cell: (q: any) => <button className="link cursor-pointer" aria-label={`Edit quotation ${q.id}`} onClick={() => setEditing({ row: q })}>Edit</button> }] : []),
          ]} />}
      {editing && <QuotationForm row={editing.row} close={() => setEditing(undefined)} />}
    </>
  );
}

function QuotationForm({ row, close }: { row?: any; close: () => void }) {
  const suppliers = useApi<Paged<any>>(row ? null : "/suppliers?size=100");
  const materials = useApi<any[]>(row ? null : "/materials");
  const terms: FieldSpec[] = [
    { name: "unit_price", label: "Unit price", type: "number", step: "0.0001" },
    { name: "currency", label: "Currency", hint: "Three-letter code with a configured exchange rate" },
    { name: "lead_time_days", label: "Lead time (days)", type: "number" },
    { name: "min_order_qty", label: "Minimum order quantity, in the material's unit", type: "number", step: "any" },
    { name: "valid_until", label: "Valid until", type: "date" },
  ];
  if (row) return <RecordForm title={`Quotation: ${row.material} from ${row.supplier}`} fields={terms} initial={row} method="PATCH" path={`/quotations/${row.id}`} onDone={close}
    remove={{ label: "Delete quotation", path: `/quotations/${row.id}`, body: "The quotation is removed from supplier choices. The audit trail keeps a record." }} />;
  if (!suppliers.data || !materials.data) return null;
  const fields: FieldSpec[] = [
    { name: "supplier_id", label: "Supplier", type: "select", options: suppliers.data.items.map((s) => ({ value: s.id, label: `${s.name} (${s.code})` })) },
    { name: "material_id", label: "Material", type: "select", options: materials.data.map((m) => ({ value: m.id, label: `${m.code} ${m.name} (${m.uom})` })) },
    ...terms,
  ];
  return <RecordForm title="New quotation" fields={fields} initial={{ currency: "USD" }} method="POST" path="/quotations" onDone={close} />;
}

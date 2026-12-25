import { useState } from "react";
import { Link } from "react-router";
import { type FieldSpec, RecordForm } from "@/components/record-form";
import { useUser } from "@/components/shell";
import { SimpleList } from "@/components/simple-list";
import { Dialog, Field, Heading, Load, Problem } from "@/components/ui";
import { api, type ApiError, number, queryClient, useApi, words } from "@/lib/api";

const BUYER: FieldSpec[] = [
  { name: "code", label: "Code", hint: "Letters, digits, dots, dashes or slashes" },
  { name: "name", label: "Name" },
  { name: "country", label: "Country" },
  { name: "currency", label: "Currency", hint: "Three-letter code with a configured exchange rate, for example USD, EUR, BDT" },
  { name: "payment_terms_days", label: "Payment terms (days)", type: "number" },
  { name: "contact_email", label: "Order contact email", type: "email", optional: true },
];
const PRODUCT: FieldSpec[] = [
  { name: "code", label: "Style code" },
  { name: "name", label: "Name" },
  { name: "category", label: "Category", type: "select", options: ["T-Shirt", "Polo Shirt", "Sweatpants", "Hoodie"].map((c) => ({ value: c, label: c })) },
  { name: "standard_minutes", label: "Standard minutes per piece", type: "number", step: "0.01" },
  { name: "list_price_usd", label: "List price per piece (USD)", type: "number", step: "0.01" },
];
const SKU: FieldSpec[] = [
  { name: "code", label: "SKU code" },
  { name: "color", label: "Colour" },
  { name: "size", label: "Size" },
];

type Editing = { kind: "buyer" | "product"; row?: any } | undefined;

export default function Catalogue() {
  const user = useUser();
  const canWrite = user.permissions.includes("catalogue.write");
  const [tab, setTab] = useState<"buyers" | "products">("buyers");
  const [open, setOpen] = useState<number>();
  const [editing, setEditing] = useState<Editing>();
  return (
    <>
      <Heading title="Buyers and products">
        {canWrite && <button className="btn btn-main" onClick={() => setEditing({ kind: tab === "buyers" ? "buyer" : "product" })}>{tab === "buyers" ? "New buyer" : "New product"}</button>}
      </Heading>
      <div className="mb-3 flex gap-2">{(["buyers", "products"] as const).map((t) => <button key={t} aria-pressed={tab === t} className={`btn ${tab === t ? "border-primary! bg-info-wash" : ""}`} onClick={() => setTab(t)}>{words(t)}</button>)}</div>
      {tab === "buyers"
        ? <SimpleList key="b" path="/buyers" search="Buyer name or code" columns={[
            { label: "Buyer", cell: (b) => <><Link className="link" to={`/orders?q=${encodeURIComponent(b.name)}`}>{b.name}</Link> <span className="text-muted">{b.code}</span></> },
            { label: "Country", cell: (b) => b.country }, { label: "Currency", cell: (b) => b.currency },
            { label: "Payment terms", num: true, cell: (b) => `${b.payment_terms_days} days` }, { label: "Active orders", num: true, cell: (b) => number(b.open_orders) }, { label: "All orders", num: true, cell: (b) => number(b.orders) },
            ...(canWrite ? [{ label: "", cell: (b: any) => <button className="link cursor-pointer" aria-label={`Edit ${b.name}`} onClick={() => setEditing({ kind: "buyer", row: b })}>Edit</button> }] : []),
          ]} />
        : <SimpleList key="p" path="/products" search="Product name or code" columns={[
            { label: "Product", cell: (p) => <button className="link cursor-pointer" onClick={() => setOpen(p.id)}>{p.code}</button> }, { label: "Name", cell: (p) => p.name }, { label: "Category", cell: (p) => p.category },
            { label: "Standard minutes", num: true, cell: (p) => number(p.standard_minutes, 2) }, { label: "List price (USD)", num: true, cell: (p) => number(p.list_price_usd, 2) },
          ]} />}
      {open && <Product id={open} canWrite={canWrite} close={() => setOpen(undefined)} />}
      {editing?.kind === "buyer" && <RecordForm title={editing.row ? `Edit ${editing.row.name}` : "New buyer"} fields={BUYER} initial={editing.row} method={editing.row ? "PATCH" : "POST"}
        path={editing.row ? `/buyers/${editing.row.id}` : "/buyers"} onDone={() => setEditing(undefined)}
        remove={editing.row && !editing.row.orders ? { label: "Delete buyer", path: `/buyers/${editing.row.id}`, body: `${editing.row.name} has no orders, so it can be deleted. The audit trail keeps a record.` } : undefined} />}
      {editing?.kind === "product" && <RecordForm title="New product" fields={PRODUCT} method="POST" path="/products" onDone={() => setEditing(undefined)} />}
    </>
  );
}

function Product({ id, canWrite, close }: { id: number; canWrite: boolean; close: () => void }) {
  const product = useApi<any>(`/products/${id}`);
  const [mode, setMode] = useState<"view" | "edit" | "sku" | "bom">("view");
  const [sku, setSku] = useState<any>();
  const p = product.data;
  if (p && mode === "edit") return <RecordForm title={`Edit ${p.code}`} fields={PRODUCT} initial={p} method="PATCH" path={`/products/${id}`} onDone={() => setMode("view")}
    remove={p.skus.length ? undefined : { label: "Delete product", path: `/products/${id}`, body: "This product has no variants, so it can be deleted with its bill of materials." }} />;
  if (p && mode === "sku") return <RecordForm title={sku ? `Edit ${sku.code}` : `New variant of ${p.code}`} fields={SKU} initial={sku} method={sku ? "PATCH" : "POST"}
    path={sku ? `/skus/${sku.id}` : `/products/${id}/skus`} onDone={() => { setSku(undefined); setMode("view"); }}
    remove={sku ? { label: "Delete variant", path: `/skus/${sku.id}`, body: "A variant that is on any order cannot be deleted; the server will refuse it." } : undefined} />;
  if (p && mode === "bom") return <BomEditor product={p} close={() => setMode("view")} />;
  return <Dialog title="Product" onClose={close}><Load from={product}>{(p) => <>
    <p className="font-medium">{p.name} <span className="text-muted">{p.code} · {p.category}</span></p>
    <p className="text-muted">{number(p.standard_minutes, 2)} standard minutes, list price USD {number(p.list_price_usd, 2)} per piece</p>
    {Object.keys(p.specification).length > 0 && <dl className="my-3 grid grid-cols-2 gap-1 [&_dt]:text-muted">{Object.entries(p.specification).map(([k, v]) => <div key={k} className="contents"><dt>{words(k)}</dt><dd>{String(v)}</dd></div>)}</dl>}
    <h3 className="mt-3 font-semibold">Bill of materials, per piece</h3>
    {p.bom.length ? <table className="grid-table"><tbody>{p.bom.map((b: any) => <tr key={b.material}><td>{b.name}</td><td className="num">{number(b.qty_per_unit, 3)} {b.uom}</td><td className="num">+{number(b.wastage_rate * 100, 1)}% waste</td></tr>)}</tbody></table> : <p className="text-muted">None yet. Orders for this product cannot be approved until it has one.</p>}
    <h3 className="mt-3 font-semibold">Variants</h3>
    {p.skus.length ? <ul className="flex flex-wrap gap-2">{p.skus.map((s: any) => <li key={s.id}>{canWrite ? <button className="btn" onClick={() => { setSku(s); setMode("sku"); }}>{s.color} {s.size}</button> : <span className="rounded border border-line px-2 py-1">{s.color} {s.size}</span>}</li>)}</ul> : <p className="text-muted">None yet.</p>}</>}</Load>
    <div className="mt-4 flex flex-wrap justify-end gap-2">
      {canWrite && p && <><button className="btn" onClick={() => setMode("edit")}>Edit details</button><button className="btn" onClick={() => setMode("sku")}>Add variant</button><button className="btn" onClick={() => setMode("bom")}>Change bill of materials</button></>}
      <button className="btn btn-main" onClick={close}>Close</button>
    </div></Dialog>;
}

function BomEditor({ product, close }: { product: any; close: () => void }) {
  const materials = useApi<any[]>("/materials");
  const [rows, setRows] = useState<{ material_id: string; qty_per_unit: string; wastage_rate: string }[]>(
    product.bom.length ? product.bom.map((b: any) => ({ material_id: String(b.material_id), qty_per_unit: String(Number(b.qty_per_unit)), wastage_rate: String(Number(b.wastage_rate)) })) : [{ material_id: "", qty_per_unit: "", wastage_rate: "0" }],
  );
  const [reason, setReason] = useState("");
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState(false);
  const set = (i: number, key: string, value: string) => setRows(rows.map((r, n) => (n === i ? { ...r, [key]: value } : r)));
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api(`/products/${product.id}/bom`, { items: rows.map((r) => ({ ...r, material_id: Number(r.material_id) })), reason }, "PUT");
      await queryClient.invalidateQueries();
      close();
    } catch (err) { setError(err as ApiError); setBusy(false); }
  }
  const uom = (id: string) => materials.data?.find((m) => String(m.id) === id)?.uom ?? "";
  return (
    <Dialog wide title={`Bill of materials for ${product.code}`} onClose={close}>
      <form onSubmit={save}>
        <p className="mb-3 text-muted">Quantities are per finished piece, in each material's own unit. Wastage is a fraction: 0.05 means 5%.</p>
        <Load from={materials}>{(list) => <table className="grid-table mb-2"><thead><tr><th>Material</th><th className="num">Per piece</th><th className="num">Wastage</th><th /></tr></thead><tbody>
          {rows.map((r, i) => <tr key={i}>
            <td><select aria-label={`Material ${i + 1}`} className="input min-w-0" value={r.material_id} onChange={(e) => set(i, "material_id", e.target.value)}><option value="">Choose…</option>{list.map((m) => <option key={m.id} value={m.id}>{m.code} {m.name}</option>)}</select></td>
            <td className="num"><span className="flex items-center gap-1"><input aria-label={`Quantity per piece ${i + 1}`} className="input w-24" type="number" step="any" min="0" value={r.qty_per_unit} onChange={(e) => set(i, "qty_per_unit", e.target.value)} /><span className="w-8 text-left text-muted">{uom(r.material_id)}</span></span></td>
            <td className="num"><input aria-label={`Wastage ${i + 1}`} className="input w-20" type="number" step="0.01" min="0" max="0.5" value={r.wastage_rate} onChange={(e) => set(i, "wastage_rate", e.target.value)} /></td>
            <td><button type="button" className="link cursor-pointer" aria-label={`Remove line ${i + 1}`} onClick={() => setRows(rows.filter((_, n) => n !== i))}>Remove</button></td>
          </tr>)}</tbody></table>}</Load>
        <button type="button" className="btn mb-3" onClick={() => setRows([...rows, { material_id: "", qty_per_unit: "", wastage_rate: "0" }])}>Add material</button>
        <Field label="Reason for the change">{(p) => <input {...p} className="input" required value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
        {error && <Problem error={error} />}
        <div className="mt-4 flex justify-end gap-2"><button type="button" className="btn" onClick={close}>Back</button><button className="btn btn-main" disabled={busy}>{busy ? "Saving…" : "Save bill of materials"}</button></div>
      </form>
    </Dialog>
  );
}

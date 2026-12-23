"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Decision } from "@/components/decision";
import { useUser } from "@/components/shell";
import { Confirm, Heading, Load, Problem, Sheet, Tag } from "@/components/ui";
import { api, type ApiError, dateTime, number, useApi, words } from "@/lib/api";

const NAMES: Record<string, string> = { buyer_po_ref: "Buyer reference", buyer_name: "Buyer", order_date: "Order date", delivery_date: "Delivery date", currency: "Currency", total: "Order total", sku_code: "SKU", color: "Colour", size: "Size", quantity: "Quantity", unit_price: "Unit price", amount: "Amount" };

export default function DocumentPage() {
  const { id } = useParams<{ id: string }>();
  const user = useUser();
  const from = useApi<any>(`/documents/${id}`);
  const [doc, setDoc] = useState<any>();
  const [error, setError] = useState<ApiError>();
  const [rejecting, setRejecting] = useState(false);
  useEffect(() => setDoc(from.data), [from.data]);
  async function change(path: string, body: object) {
    setError(undefined);
    try { setDoc(await api(`/documents/${id}/${path}`, { version: doc.version, ...body })); } catch (err) { setError(err as ApiError); throw err; }
  }
  return (
    <Load from={{ ...from, data: doc }}>{(d) => {
      const lines = [...new Set<string>(d.fields.filter((f: any) => f.path.startsWith("lines.")).map((f: any) => f.path.split(".")[1]))];
      const show = (f: any) => <FieldRow key={f.path + f.value} field={f} editable={d.editable} change={change} />;
      return (
        <>
          <Heading title={d.filename} note={<><Tag value={d.status} /> <span className="ml-1">{words(d.doc_type)}, uploaded by {d.uploaded_by} on {dateTime(d.uploaded_at)}</span></>}>
            {d.editable && <><button className="btn btn-main" disabled={d.open_fields > 0} onClick={() => change("submit", {}).catch(() => {})}>{d.open_fields ? `${d.open_fields} to check` : "Send for approval"}</button>
              <button className="btn btn-bad" onClick={() => setRejecting(true)}>Reject document</button></>}
            {d.approval_id && user.permissions.includes("order.approve") && <Decision approvalId={d.approval_id} version={d.version} done={from.reload} />}
            {d.order && <Link className="btn btn-main" href={`/orders/${d.order.id}`}>Open {d.order.order_no}</Link>}
          </Heading>
          {error && <div className="mb-4"><Problem error={error} /></div>}
          {d.error && <p className="mb-4 rounded border border-bad/40 bg-bad-wash p-3 text-bad">{d.error}</p>}
          <div className="grid items-start gap-4 lg:grid-cols-2">
            <div className="min-w-0 lg:sticky lg:top-4"><Sheet title="Document" action={<a className="link" href={`/api/v1/documents/${id}/file`} target="_blank" rel="noreferrer">Open the original</a>}><Preview doc={d} /></Sheet></div>
            <div className="min-w-0">
              {d.fields.length ? <>
                <Sheet title="Order details"><ul className="divide-y divide-line">{d.fields.filter((f: any) => !f.path.startsWith("lines.")).map(show)}</ul></Sheet>
                {lines.length ? lines.map((n) => <Sheet key={n} title={`Line ${n}`}><ul className="divide-y divide-line">{d.fields.filter((f: any) => f.path.startsWith(`lines.${n}.`)).map(show)}</ul></Sheet>)
                  : <p className="mb-4 rounded border border-bad/40 bg-bad-wash p-3 text-bad">No order lines were found, so this document cannot become an order. Enter the order by hand instead.</p>}
                {d.materials.length > 0 && <Sheet title="What this order needs from stock" note="Calculated from the lines above with the bill of materials"><table className="grid-table">
                  <thead><tr><th>Material</th><th className="num">Required</th><th className="num">Free stock</th><th className="num">Short</th></tr></thead>
                  <tbody>{d.materials.map((m: any) => <tr key={m.code}><td>{m.name} <span className="text-dim">({m.uom})</span></td><td className="num">{number(m.required, 2)}</td><td className="num">{number(m.available, 2)}</td><td className={`num ${Number(m.shortage) > 0 ? "font-medium text-bad" : "text-dim"}`}>{number(m.shortage, 2)}</td></tr>)}</tbody></table></Sheet>}
              </> : <Sheet title="Fields"><p className="p-3 text-dim">{d.status === "FAILED" ? "Nothing could be read from this file." : "The file is stored and its type was recognised. Only purchase orders are read into fields so far."}</p></Sheet>}
            </div>
          </div>
          {rejecting && <Confirm title="Reject this document?" body="No order will be created from it." label="Reject document" bad reason="required" onClose={() => setRejecting(false)} run={(reason) => change("reject", { reason })} />}
        </>
      );
    }}</Load>
  );
}

function Preview({ doc }: { doc: any }) {
  const url = `/api/v1/documents/${doc.id}/file`;
  if (doc.media_type === "application/pdf") return <iframe src={url} title={doc.filename} className="h-[70vh] w-full" />;
  if (doc.media_type.startsWith("image/")) return <img src={url} alt={`Scan of ${doc.filename}`} className="w-full" />;
  return <pre className="max-h-[70vh] overflow-auto p-3 font-mono text-xs leading-relaxed">{doc.text || "This file has no text."}</pre>;
}

function FieldRow({ field, editable, change }: { field: any; editable: boolean; change: (path: string, body: object) => Promise<void> }) {
  const [value, setValue] = useState(field.value ?? "");
  const [busy, setBusy] = useState(false);
  const label = NAMES[field.path.split(".").at(-1)];
  const line = field.path.startsWith("lines.") ? `Line ${field.path.split(".")[1]} ` : "";
  const dirty = value !== (field.value ?? "");
  const open = !field.confirmed && field.status !== "VALID";
  const send = (body: object) => { setBusy(true); change("fields", { path: field.path, ...body }).catch(() => {}).finally(() => setBusy(false)); };
  return (
    <li className={`px-3 py-2 ${open ? "bg-warn-wash/40" : ""}`}>
      <form className="grid grid-cols-[7rem_1fr_auto] items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (dirty) send({ value }); }}>
        <span className="text-dim">{label}</span>
        {editable ? <input aria-label={`${line}${label}`} aria-invalid={field.status === "INVALID" || field.status === "MISSING"} className="input" disabled={busy} value={value} onChange={(e) => setValue(e.target.value)} /> : <span>{field.value ?? "–"}</span>}
        <span className="flex min-w-20 justify-end">{dirty ? <button className="btn" disabled={busy}>Save</button>
          : editable && open && field.status === "UNCERTAIN" ? <button type="button" className="btn" disabled={busy} onClick={() => send({ confirm: true })}>Confirm</button>
          : field.confirmed ? <Tag value="Confirmed" tone="good" /> : !field.value && field.status === "VALID" ? <Tag value="Not given" tone="plain" /> : <Tag value={field.status} />}</span>
      </form>
      {field.message && <p className={`mt-1 text-xs ${field.status === "UNCERTAIN" ? "text-warn" : "text-bad"}`}>{field.message}</p>}
      {(field.source || field.corrections.length > 0) && <details className="mt-1 text-xs text-dim"><summary className="cursor-pointer">Source{field.corrections.length ? ` and ${field.corrections.length} correction${field.corrections.length > 1 ? "s" : ""}` : ""}</summary>
        {field.source && <p className="mt-1 break-words">{field.page ? `Page ${field.page}, ` : ""}{field.source}</p>}
        <p className="mt-1">Read as: {field.extracted_value ?? "nothing"}</p>
        {field.corrections.map((c: any, i: number) => <p key={i} className="mt-1">{c.who} changed “{c.from ?? "nothing"}” to “{c.to ?? "nothing"}”, {dateTime(c.at)}</p>)}</details>}
    </li>
  );
}

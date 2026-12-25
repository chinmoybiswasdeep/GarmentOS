import { Link, useParams } from "react-router";
import { useState } from "react";
import { Decision } from "@/components/decision";
import { useUser } from "@/components/shell";
import { Confirm, Dialog, Field, Heading, Load, Problem, Sheet, Tag } from "@/components/ui";
import { api, type ApiError, date, dateTime, money, number, useApi, words } from "@/lib/api";
import { DECISION_TEXT, DECISION_TONE, DISPOSITION_TEXT } from "@/pages/quality";

const ACTIONS: Record<string, { label: string; body: string }> = {
  submit: { label: "Submit for validation", body: "The order leaves draft." },
  request_approval: { label: "Request approval", body: "Someone else has to approve the order before it can go ahead." },
  check_materials: { label: "Check and reserve materials", body: "Reserves all required material if there is enough. If anything is short, nothing is reserved and the order waits." },
  start_production: { label: "Start production", body: "Issues the reserved material from the raw material store to work in progress." },
  finish_production: { label: "Finish production", body: "Consumes the material in work in progress and books the finished pieces." },
  pass_quality: { label: "Pass quality control", body: "Records that final inspection passed." },
  send_to_rework: { label: "Send to rework", body: "Sends the order back to the sewing line. Stock does not move; the reason is recorded in the history." },
  finish_packing: { label: "Finish packing", body: "Marks the order ready to ship." },
  ship: { label: "Ship", body: "Takes the finished pieces out of stock and records today as the shipping date." },
  complete: { label: "Complete", body: "Closes the order." },
  cancel: { label: "Cancel order", body: "Releases reservations and returns unused material to stock. This cannot be undone." },
};

export default function OrderPage() {
  const { id } = useParams<{ id: string }>();
  const user = useUser();
  const order = useApi<any>(`/orders/${id}`);
  const [action, setAction] = useState<string>();
  const [amending, setAmending] = useState(false);
  return (
    <Load from={order}>{(o) => (
      <>
        <Heading title={`${o.order_no} for ${o.buyer}`} note={<><Tag value={o.status} /> <span className="ml-1">Buyer reference {o.buyer_po_ref}, version {o.version}</span></>}>
          {o.actions.filter((a: string) => a !== "cancel").map((a: string) => <button key={a} className="btn btn-main" onClick={() => setAction(a)}>{ACTIONS[a].label}</button>)}
          {o.approval_id && user.permissions.includes("order.approve") && <Decision approvalId={o.approval_id} version={o.version} done={order.reload} />}
          <Link className="btn" to={`/timeline?order=${encodeURIComponent(o.order_no)}`}>Timeline</Link>
          {o.amendable && <button className="btn" onClick={() => setAmending(true)}>Amend</button>}
          {o.actions.includes("cancel") && <button className="btn btn-bad" onClick={() => setAction("cancel")}>Cancel order</button>}
        </Heading>
        <div className="grid items-start gap-4 xl:grid-cols-[2fr_1fr]">
          <div className="min-w-0">
            <Sheet title="Order lines"><table className="grid-table">
              <thead><tr><th>Line</th><th>SKU</th><th>Colour</th><th>Size</th><th className="num">Quantity</th><th className="num">Unit price</th><th className="num">Amount</th></tr></thead>
              <tbody>{o.lines.map((l: any) => <tr key={l.line_no}><td>{l.line_no}</td><td>{l.sku}</td><td>{l.color}</td><td>{l.size}</td><td className="num">{number(l.quantity)}</td><td className="num">{money(l.unit_price, o.currency)}</td><td className="num">{money(l.quantity * l.unit_price, o.currency)}</td></tr>)}</tbody>
            </table></Sheet>
            <Sheet title="Material requirement" note="Quantity × consumption × (1 + wastage), from the bill of materials"><table className="grid-table">
              <thead><tr><th>Material</th><th className="num">Required</th><th className="num">Reserved here</th><th className="num">Free stock</th><th className="num">Short</th></tr></thead>
              <tbody>{o.materials.map((m: any) => <tr key={m.code}><td>{m.name} <span className="text-muted">({m.uom})</span></td><td className="num">{number(m.required, 2)}</td><td className="num">{number(m.reserved, 2)}</td><td className="num">{number(m.available, 2)}</td>
                <td className={`num ${Number(m.shortage) > 0 && ["APPROVED", "MATERIAL_PENDING", "PRODUCTION_READY"].includes(o.status) ? "font-medium text-bad" : "text-muted"}`}>{number(m.shortage, 2)}</td></tr>)}</tbody>
            </table></Sheet>
            <FloorAndQuality o={o} canFloor={user.floor.includes("floor.read")} canQuality={user.quality.includes("quality.read")} />
            {o.amendments.length > 0 && <Sheet title="Amendments"><ul className="divide-y divide-line">{o.amendments.map((a: any) => (
              <li key={a.version} className="p-3"><p className="font-medium">Version {a.version} by {a.who}, {dateTime(a.at)}</p><p>{a.reason}</p>
                <ul className="mt-1 text-muted">{a.changes.map((c: any) => <li key={c.field}>{words(c.field)}: {c.from} to {c.to}</li>)}</ul></li>))}</ul></Sheet>}
          </div>
          <div className="min-w-0">
            <Sheet title="Dates and progress"><dl className="grid grid-cols-2 gap-y-2 p-3 [&_dt]:text-muted">
              <dt>Ordered</dt><dd>{date(o.order_date)}</dd><dt>Delivery date</dt><dd>{date(o.delivery_date)}</dd><dt>Shipped</dt><dd>{date(o.shipped_date)}</dd>
              <dt>Pieces from line records</dt><dd className="tabular-nums">{number(o.production.good)} good, {number(o.production.defect)} defective</dd>
              {o.source_document_id && <><dt>Source</dt><dd><Link className="link" to={`/documents/${o.source_document_id}`}>Purchase order document</Link></dd></>}
            </dl></Sheet>
            {o.margin && <Sheet title="Gross margin" note={o.margin.basis === "actual" ? "Actual material and line hours, in USD" : "Estimate from standard costs and minutes, in USD"}><table className="grid-table"><tbody>
              <tr><td>Revenue</td><td className="num">{number(o.margin.revenue_usd, 2)}</td></tr><tr><td>Material</td><td className="num">−{number(o.margin.material_usd, 2)}</td></tr>
              <tr><td>Labour</td><td className="num">−{number(o.margin.labour_usd, 2)}</td></tr><tr><td>Overhead</td><td className="num">−{number(o.margin.overhead_usd, 2)}</td></tr>
              <tr className="font-semibold"><td>Margin ({number(Number(o.margin.margin_rate) * 100, 1)}%)</td><td className="num">{number(o.margin.margin_usd, 2)}</td></tr></tbody></table></Sheet>}
            <Sheet title="History"><ol className="divide-y divide-line">{[...o.history].reverse().map((h: any, i: number) => (
              <li key={i} className="px-3 py-2"><Tag value={h.to} /><p className="mt-1">{h.reason}</p><p className="text-xs text-muted">{h.who ?? "Dataset history"}, {dateTime(h.at)}</p></li>))}</ol></Sheet>
          </div>
        </div>
        {action && <Confirm title={`${ACTIONS[action].label}?`} body={ACTIONS[action].body} label={ACTIONS[action].label} bad={action === "cancel"} reason={action === "cancel" || action === "send_to_rework" ? "required" : "optional"}
          onClose={() => { setAction(undefined); order.reload(); }} run={(reason) => api(`/orders/${id}/actions/${action}`, { version: o.version, reason })} />}
        {amending && <Amend order={o} close={() => { setAmending(false); order.reload(); }} />}
      </>
    )}</Load>
  );
}

/** Copies of what FactoryTrack and VisionQC reported about this order, received as events. Read-only here. */
function FloorAndQuality({ o, canFloor, canQuality }: { o: any; canFloor: boolean; canQuality: boolean }) {
  const held = (o.floor ?? []).filter((b: any) => b.status === "QUARANTINED").length;
  return (
    <>
      <Sheet title="On the floor" note="Batches FactoryTrack has registered for this order, as its last events reported them">
        {held > 0 && <p role="alert" className="border-b border-line bg-bad-wash px-3 py-2 text-bad">{held === 1 ? "One batch is" : `${held} batches are`} on hold: a person rejected it in fabric inspection.</p>}
        {o.floor === null ? <p className="p-3 text-muted">Not shown: your role does not read FactoryTrack's batches.</p> : o.floor.length === 0 ? <p className="p-3 text-muted">FactoryTrack has reported no batch for this order.</p> : <table className="grid-table">
          <thead><tr><th>Batch</th><th>Description</th><th className="num">Quantity</th><th>Station</th><th>Status</th><th>Last moved</th></tr></thead>
          <tbody>{o.floor.map((b: any) => <tr key={b.batch_code}>
            <td className="whitespace-nowrap">{canFloor ? <Link className="link" to={`/floor/batches/${b.batch_code}`}>{b.batch_code}</Link> : b.batch_code}</td>
            <td>{b.description ?? ""}</td><td className="num whitespace-nowrap">{b.quantity === null ? "" : `${number(b.quantity, 3)} ${b.uom}`}</td><td>{b.station}</td>
            <td><Tag value={b.status === "QUARANTINED" ? `On hold (inspection ${b.hold_inspection_id})` : words(b.status)} tone={b.status === "QUARANTINED" ? "bad" : "plain"} /></td>
            <td className="whitespace-nowrap">{dateTime(b.last_moved_at)}{b.status !== "QUARANTINED" && b.hold_reason && <div className="text-xs text-muted">Hold released: {b.hold_reason}</div>}</td></tr>)}</tbody>
        </table>}
      </Sheet>
      <Sheet title="Fabric inspection" note="VisionQC results for this order or its batches. The model recommends; a person decides.">
        {o.quality === null ? <p className="p-3 text-muted">Not shown: your role does not read VisionQC's inspections.</p> : o.quality.length === 0 ? <p className="p-3 text-muted">VisionQC has reported no inspection for this order.</p> : <table className="grid-table">
          <thead><tr><th>Inspection</th><th>Batch</th><th>Model</th><th className="num">Score</th><th>Person's decision</th><th>Inspected</th></tr></thead>
          <tbody>{o.quality.map((q: any) => <tr key={q.inspection_id}>
            <td>{canQuality ? <Link className="link" to={`/quality/${q.inspection_id}`}>{q.inspection_id}</Link> : q.inspection_id}</td><td>{q.batch_ref ?? ""}</td>
            <td>{q.status === "UNUSABLE" ? <Tag value={DECISION_TEXT.UNUSABLE} tone="bad" /> : q.decision ? <Tag value={DECISION_TEXT[q.decision]} tone={DECISION_TONE[q.decision]} /> : ""}</td>
            <td className="num">{q.score === null ? "" : number(q.score, 3)}</td>
            <td>{q.disposition ? <Tag value={DISPOSITION_TEXT[q.disposition] ?? words(q.disposition)} tone={q.disposition === "ACCEPT" ? "good" : "bad"} /> : <span className="text-muted">Not reviewed</span>}</td>
            <td className="whitespace-nowrap">{q.inspected_at ? dateTime(q.inspected_at) : ""}</td></tr>)}</tbody>
        </table>}
      </Sheet>
    </>
  );
}

function Amend({ order, close }: { order: any; close: () => void }) {
  const [delivery, setDelivery] = useState(order.delivery_date);
  const [lines, setLines] = useState(order.lines.map((l: any) => ({ line_no: l.line_no, sku: l.sku, quantity: String(l.quantity), unit_price: String(Number(l.unit_price)) })));
  const [reason, setReason] = useState("");
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api(`/orders/${order.id}/amendments`, { version: order.version, reason, delivery_date: delivery === order.delivery_date ? null : delivery,
        lines: lines.map((l: any) => ({ line_no: l.line_no, quantity: Number(l.quantity), unit_price: l.unit_price })) });
      close();
    } catch (err) { setError(err as ApiError); setBusy(false); }
  }
  const set = (i: number, patch: object) => setLines(lines.map((l: any, n: number) => (n === i ? { ...l, ...patch } : l)));
  return (
    <Dialog title={`Amend ${order.order_no}`} onClose={close}><form onSubmit={submit}>
      <p className="mb-3 text-muted">This creates version {order.version + 1}. Reserved material is released, and an order that was already submitted needs approval again.</p>
      <Field label="Delivery date">{(p) => <input {...p} type="date" min={order.order_date} required className="input" value={delivery} onChange={(e) => setDelivery(e.target.value)} />}</Field>
      {lines.map((l: any, i: number) => <div key={l.line_no} className="mb-2 grid grid-cols-[1fr_6.5rem_6.5rem] items-center gap-2"><span>{l.sku}</span>
        <input aria-label={`Quantity of ${l.sku}`} type="number" min={1} required className="input" value={l.quantity} onChange={(e) => set(i, { quantity: e.target.value })} />
        <input aria-label={`Unit price of ${l.sku}`} type="number" min={0} step="0.0001" required className="input" value={l.unit_price} onChange={(e) => set(i, { unit_price: e.target.value })} /></div>)}
      <Field label="Reason">{(p) => <textarea {...p} required minLength={3} rows={2} className="input" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      {error && <Problem error={error} />}
      <div className="mt-4 flex justify-end gap-2"><button type="button" className="btn" onClick={close}>Back</button><button className="btn btn-main" disabled={busy}>Save amendment</button></div>
    </form></Dialog>
  );
}

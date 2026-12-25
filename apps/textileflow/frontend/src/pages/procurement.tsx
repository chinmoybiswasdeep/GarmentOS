import { useNavigate, useSearchParams } from "react-router";
import { useState } from "react";
import { useUser } from "@/components/shell";
import { Dialog, Empty, Field, Heading, Load, Pager, Problem, Sheet, Tag } from "@/components/ui";
import { api, type ApiError, date, number, type Paged, useApi } from "@/lib/api";

/** Unit prices of trims run below a cent, so they keep four decimals; totals use two. */
const unitPrice = (v: any, currency: string) => `${currency} ${number(v, 4)}`;

const TABS = [["", "Shortages"], ["requisitions", "Requisitions"], ["receipts", "Receipts"]];
const CRITERIA = [["price", "Price"], ["lead_time", "Lead time"], ["quality", "Quality"], ["reliability", "Reliability"]] as const;

export default function Procurement() {
  const navigate = useNavigate();
  const view = useSearchParams()[0].get("view") ?? "";
  return (
    <>
      <Heading title="Procurement" note="GarmentOS ranks quotations and drafts requisitions. It never sends an order to a supplier: a person does that after approval." />
      <nav aria-label="Procurement views" className="mb-3 flex flex-wrap gap-1 border-b border-line">{TABS.map(([key, label]) => (
        <button key={key} aria-current={view === key ? "page" : undefined} onClick={() => navigate(key ? `/procurement?view=${key}` : "/procurement", { replace: true })} className={`-mb-px cursor-pointer border-b-2 px-3 py-2 ${view === key ? "border-primary font-medium" : "border-transparent text-muted hover:text-ink"}`}>{label}</button>))}</nav>
      {view === "requisitions" ? <Requisitions /> : view === "receipts" ? <Receipts /> : <Shortages />}
    </>
  );
}

function Shortages() {
  const rows = useApi<any[]>("/procurement/shortages");
  const [chosen, setChosen] = useState<any>();
  return <>
    <Load from={rows}>{(list) => <Sheet title="Materials short of demand" note="Open demand + safety stock − (on hand − reserved) − on order">{list.length ? <table className="grid-table">
      <thead><tr><th>Material</th><th className="num">On hand</th><th className="num">Reserved</th><th className="num">On order</th><th className="num">Demand</th><th className="num">Safety stock</th><th className="num">Short</th><th /></tr></thead>
      <tbody>{list.map((m) => <tr key={m.id}><td><span className="font-medium">{m.code}</span><br /><span className="text-muted">{m.name}</span></td>
        {["on_hand", "reserved", "incoming", "demand", "safety_stock"].map((k) => <td key={k} className="num">{number(m[k], 2)}</td>)}
        <td className="num font-medium text-bad">{number(m.shortage, 2)} {m.uom}</td>
        <td><button className="btn" onClick={() => setChosen(m)}>Compare suppliers</button></td></tr>)}</tbody></table> : <Empty>No material is short.</Empty>}</Sheet>}</Load>
    {chosen && <Ranking material={chosen} close={() => setChosen(undefined)} />}
  </>;
}

function Ranking({ material, close }: { material: any; close: () => void }) {
  const user = useUser();
  const [quantity, setQuantity] = useState(String(Math.ceil(Number(material.shortage))));
  const [neededBy, setNeededBy] = useState(() => { const d = new Date(`${user.today}T00:00:00Z`); d.setUTCDate(d.getUTCDate() + 45); return d.toISOString().slice(0, 10); });
  const [weights, setWeights] = useState<Record<string, string>>({ price: "40", lead_time: "20", quality: "20", reliability: "20" });
  const [result, setResult] = useState<any>();
  const [error, setError] = useState<ApiError>();
  const [propose, setPropose] = useState<any>();
  async function run(e?: React.FormEvent) {
    e?.preventDefault();
    setError(undefined);
    try { setResult(await api("/procurement/rankings", { material_id: material.id, quantity, needed_by: neededBy, weights })); } catch (err) { setError(err as ApiError); }
  }
  return (
    <Dialog title={`Suppliers for ${material.code}`} onClose={close} wide>
      <form onSubmit={run} className="mb-3 grid grid-cols-2 gap-x-3 md:grid-cols-6">
        <Field label={`Quantity (${material.uom})`}>{(p) => <input {...p} type="number" min={0} step="0.0001" required className="input" value={quantity} onChange={(e) => setQuantity(e.target.value)} />}</Field>
        <Field label="Needed by">{(p) => <input {...p} type="date" required className="input" value={neededBy} onChange={(e) => setNeededBy(e.target.value)} />}</Field>
        {CRITERIA.map(([k, label]) => <Field key={k} label={`${label} weight`}>{(p) => <input {...p} type="number" min={0} max={100} step="1" required className="input" value={weights[k]} onChange={(e) => setWeights({ ...weights, [k]: e.target.value })} />}</Field>)}
        <div className="col-span-full flex justify-end"><button className="btn btn-main">Rank quotations</button></div>
      </form>
      {error && <Problem error={error} />}
      {result && <>
        <p className="mb-2 text-xs text-muted">{result.method} Weights used: {CRITERIA.map(([k, l]) => `${l} ${number(Number(result.weights[k]) * 100)} %`).join(", ")}. Prices as of {date(result.as_of)}.</p>
        {result.options.length ? <div className="overflow-x-auto"><table className="grid-table">
          <thead><tr><th>Rank</th><th>Supplier</th><th className="num">Unit price</th><th className="num">Buy</th><th className="num">Total (USD)</th><th className="num">Lead time</th><th className="num">Accepted</th><th className="num">On time</th><th className="num">Score</th><th>Notes</th><th /></tr></thead>
          <tbody>{result.options.map((o: any) => <tr key={o.quotation_id}><td className="num">{o.rank}</td><td>{o.supplier}</td><td className="num">{unitPrice(o.unit_price, o.currency)}</td><td className="num">{number(o.order_qty, 2)}</td><td className="num">{number(o.total_usd, 2)}</td>
            <td className={`num ${o.late ? "text-bad" : ""}`}>{o.lead_time_days} days</td><td className="num">{o.acceptance === null ? "–" : `${number(Number(o.acceptance) * 100, 1)} %`}</td><td className="num">{o.on_time === null ? "–" : `${number(Number(o.on_time) * 100, 1)} %`}</td>
            <td className="num font-medium" title={CRITERIA.map(([k, l]) => `${l} ${o.scores[k]}`).join(", ")}>{number(o.total_score, 3)}</td>
            <td className="text-xs">{o.notes.join(". ")}</td>
            <td>{user.permissions.includes("procurement.write") && <button className="btn" onClick={() => setPropose(o)}>Propose</button>}</td></tr>)}</tbody></table></div>
          : <Empty>No eligible quotation for this material.</Empty>}
        {result.excluded.length > 0 && <p className="mt-2 text-xs text-muted">Not eligible: {result.excluded.map((x: any) => `${x.supplier} (${x.reason})`).join("; ")}.</p>}
      </>}
      {propose && <Propose material={material} option={propose} quantity={quantity} neededBy={neededBy} weights={weights} close={() => setPropose(undefined)} done={close} />}
    </Dialog>
  );
}

function Propose({ material, option, quantity, neededBy, weights, close, done }: { material: any; option: any; quantity: string; neededBy: string; weights: Record<string, string>; close: () => void; done: () => void }) {
  const navigate = useNavigate();
  const [reason, setReason] = useState("");
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      await api("/procurement/requisitions", { material_id: material.id, quantity, needed_by: neededBy, weights, quotation_id: option.quotation_id, reason });
      done();
      navigate("/procurement?view=requisitions");
    } catch (err) { setError(err as ApiError); setBusy(false); }
  }
  return (
    <Dialog title="Propose a requisition" onClose={close}>
      <form onSubmit={submit}>
        <p className="mb-3">Buy {number(option.order_qty, 2)} {material.uom} of {material.code} from {option.supplier} at {unitPrice(option.unit_price, option.currency)}. A manager other than you approves it; GarmentOS then records an internal supplier order and sends nothing.</p>
        <Field label="Reason" hint={option.rank === 1 ? undefined : "This is not the first-ranked option: say why you chose it"}>{(p) => <textarea {...p} required minLength={option.rank === 1 ? 5 : 15} rows={2} className="input" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
        {error && <Problem error={error} />}
        <div className="mt-4 flex justify-end gap-2"><button type="button" className="btn" onClick={close}>Back</button><button className="btn btn-main" disabled={busy}>Request approval</button></div>
      </form>
    </Dialog>
  );
}

function Requisitions() {
  const [page, setPage] = useState(1);
  const rows = useApi<Paged<any>>(`/procurement/requisitions?page=${page}`);
  return <Load from={rows}>{(d) => <Sheet>{d.items.length ? <table className="grid-table">
    <thead><tr><th>Requisition</th><th>Material</th><th className="num">Quantity</th><th>Supplier</th><th className="num">Unit price</th><th>Needed by</th><th>Requested by</th><th>Status</th><th>Supplier order</th></tr></thead>
    <tbody>{d.items.map((r) => <tr key={r.id}><td className="font-medium">{r.req_no}</td><td>{r.material.code}</td><td className="num">{number(r.quantity, 2)} {r.material.uom}</td><td>{r.supplier.name}</td><td className="num">{unitPrice(r.unit_price, r.currency)}</td><td>{date(r.needed_by)}</td><td>{r.requested_by}</td>
      <td><Tag value={r.status} /></td><td>{r.supplier_po_no ? <>{r.supplier_po_no}<br /><span className="text-xs text-muted">Not sent by GarmentOS</span></> : "–"}</td></tr>)}</tbody></table>
    : <Empty>No requisitions yet. Compare suppliers for a short material to propose one.</Empty>}<Pager {...d} go={setPage} /></Sheet>}</Load>;
}

function Receipts() {
  const user = useUser();
  const [page, setPage] = useState(1);
  const [pending, setPending] = useState(false);
  const rows = useApi<Paged<any>>(`/procurement/receipts?page=${page}${pending ? "&pending=true" : ""}`);
  const [receiving, setReceiving] = useState(false);
  const [inspect, setInspect] = useState<any>();
  const canInspect = user.permissions.includes("quarantine.decide");
  return <>
    <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
      <label className="flex items-center gap-2"><input type="checkbox" checked={pending} onChange={(e) => { setPending(e.target.checked); setPage(1); }} /> Only receipts waiting for inspection</label>
      {user.permissions.includes("stock.write") && <button className="btn btn-main" onClick={() => setReceiving(true)}>Record a receipt</button>}
    </div>
    <Load from={rows}>{(d) => <Sheet>{d.items.length ? <table className="grid-table">
      <thead><tr><th>Receipt</th><th>Supplier order</th><th>Material</th><th>Batch</th><th>Received</th><th className="num">Quantity</th><th className="num">Accepted</th><th className="num">Rejected</th><th>Inspection</th><th /></tr></thead>
      <tbody>{d.items.map((g) => <tr key={g.id}><td className="font-medium">{g.grn_no}</td><td>{g.po_no}<br /><span className="text-muted">{g.supplier}</span></td><td>{g.material}</td><td>{g.batch_no}</td><td>{date(g.received_date)}</td>
        <td className="num">{number(g.received, 2)} {g.uom}</td><td className="num">{g.inspection_status === "DONE" ? number(g.accepted, 2) : "–"}</td><td className="num">{g.inspection_status === "DONE" ? number(g.rejected, 2) : "–"}</td>
        <td><Tag value={g.inspection_status === "DONE" ? "Inspected" : "Waiting"} tone={g.inspection_status === "DONE" ? "good" : "warn"} />{g.inspection_note && <><br /><span className="text-xs text-muted">{g.inspection_note}</span></>}</td>
        <td>{g.inspection_status === "PENDING" && canInspect && g.received_by !== user.id && <button className="btn" onClick={() => setInspect(g)}>Record inspection</button>}</td></tr>)}</tbody></table>
      : <Empty>No receipts match.</Empty>}<Pager {...d} go={setPage} /></Sheet>}</Load>
    {receiving && <Receive close={() => { setReceiving(false); rows.reload(); }} />}
    {inspect && <Inspect receipt={inspect} close={() => { setInspect(undefined); rows.reload(); }} />}
  </>;
}

function Receive({ close }: { close: () => void }) {
  const lines = useApi<any[]>("/procurement/open-lines");
  const [line, setLine] = useState("");
  const [quantity, setQuantity] = useState("");
  const [batch, setBatch] = useState("");
  const [error, setError] = useState<ApiError>();
  const [done, setDone] = useState("");
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(undefined);
    try { const r = await api("/procurement/receipts", { supplier_po_line_id: Number(line), quantity, batch_no: batch }); setDone(r.grn_no); } catch (err) { setError(err as ApiError); }
  }
  return <Dialog title="Record a receipt" onClose={close}>
    {done ? <><p role="status">{done} is booked into quarantine. It becomes usable when someone with quality rights, other than you, records the inspection.</p><div className="mt-4 flex justify-end"><button className="btn btn-main" onClick={close}>Close</button></div></> :
      <Load from={lines}>{(list) => <form onSubmit={submit}>
        <Field label="Supplier order line">{(p) => <select {...p} required className="input" value={line} onChange={(e) => setLine(e.target.value)}><option value="">Choose a line</option>
          {list.map((l) => <option key={l.line_id} value={l.line_id}>{l.po_no}, {l.supplier}: {l.material}, {number(l.received, 2)} of {number(l.ordered, 2)} {l.uom} received{l.from_requisition ? " (from a requisition)" : ""}</option>)}</select>}</Field>
        <Field label="Quantity received">{(p) => <input {...p} type="number" min={0} step="0.0001" required className="input" value={quantity} onChange={(e) => setQuantity(e.target.value)} />}</Field>
        <Field label="Batch or roll number">{(p) => <input {...p} required maxLength={60} pattern="[A-Za-z0-9._/\-]+" className="input" value={batch} onChange={(e) => setBatch(e.target.value)} />}</Field>
        {error && <Problem error={error} />}
        <div className="mt-4 flex justify-end gap-2"><button type="button" className="btn" onClick={close}>Back</button><button className="btn btn-main">Book receipt</button></div>
      </form>}</Load>}
  </Dialog>;
}

function Inspect({ receipt, close }: { receipt: any; close: () => void }) {
  const [accepted, setAccepted] = useState(String(receipt.received));
  const [rejected, setRejected] = useState("0");
  const [note, setNote] = useState("");
  const [error, setError] = useState<ApiError>();
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(undefined);
    try { await api(`/procurement/receipts/${receipt.id}/inspection`, { accepted, rejected, note }); close(); } catch (err) { setError(err as ApiError); }
  }
  return <Dialog title={`Inspection of ${receipt.grn_no}`} onClose={close}>
    <form onSubmit={submit}>
      <p className="mb-3 text-muted">{number(receipt.received, 2)} {receipt.uom} of {receipt.material}, batch {receipt.batch_no}. Accepted material moves to the raw store; rejected material stays in quarantine for a return or write-off.</p>
      <Field label={`Accepted (${receipt.uom})`}>{(p) => <input {...p} type="number" min={0} step="0.0001" required className="input" value={accepted} onChange={(e) => setAccepted(e.target.value)} />}</Field>
      <Field label={`Rejected (${receipt.uom})`}>{(p) => <input {...p} type="number" min={0} step="0.0001" required className="input" value={rejected} onChange={(e) => setRejected(e.target.value)} />}</Field>
      <Field label="Finding">{(p) => <textarea {...p} required minLength={5} rows={2} className="input" value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
      {error && <Problem error={error} />}
      <div className="mt-4 flex justify-end gap-2"><button type="button" className="btn" onClick={close}>Back</button><button className="btn btn-main">Record inspection</button></div>
    </form>
  </Dialog>;
}


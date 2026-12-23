import { useNavigate, useSearchParams } from "react-router";
import { Suspense, useState } from "react";
import { useUser } from "@/components/shell";
import { Dialog, Empty, Field, Heading, Load, Loading, Pager, Problem, Sheet, useSettled } from "@/components/ui";
import { api, type ApiError, date, dateTime, number, type Paged, useApi, words } from "@/lib/api";

const TABS = [["", "Materials"], ["short", "Short materials"], ["quarantine", "Quarantine"], ["finished", "Finished goods"], ["movements", "Movement ledger"], ["counts", "Count differences"]];

function Inventory() {
  const navigate = useNavigate();
  const view = useSearchParams()[0].get("view") ?? "";
  const user = useUser();
  return (
    <>
      <Heading title="Inventory" note={`Balances are always the sum of the movement ledger. Stock source: ${user.stock_source.label}`} />
      <nav aria-label="Inventory views" className="mb-3 flex flex-wrap gap-1 border-b border-line">{TABS.map(([key, label]) => (
        <button key={key} aria-current={view === key ? "page" : undefined} onClick={() => navigate(key ? `/inventory?view=${key}` : "/inventory", { replace: true })} className={`-mb-px cursor-pointer border-b-2 px-3 py-2 ${view === key ? "border-indigo font-medium" : "border-transparent text-dim hover:text-ink"}`}>{label}</button>))}</nav>
      {view === "finished" ? <Finished /> : view === "movements" ? <Movements /> : view === "counts" ? <Counts /> : <Materials view={view} />}
    </>
  );
}
export default function Page() { return <Suspense fallback={<Loading />}><Inventory /></Suspense>; }

function Materials({ view }: { view: string }) {
  const user = useUser();
  const materials = useApi<any[]>("/inventory/materials");
  const [q, setQ] = useState("");
  const [form, setForm] = useState<{ kind: Kind; material: any }>();
  const write = user.permissions.includes("stock.write");
  return (
    <Load from={materials}>{(all) => {
      const rows = all.filter((m) => (view === "short" ? Number(m.shortage) > 0 : view === "quarantine" ? Number(m.quarantine) > 0 : true) && `${m.code} ${m.name}`.toLowerCase().includes(q.toLowerCase()));
      return (
        <>
          <input type="search" aria-label="Filter materials" placeholder="Code or name" className="input mb-3 max-w-64" value={q} onChange={(e) => setQ(e.target.value)} />
          <Sheet>{rows.length ? <table className="grid-table">
            <thead><tr><th>Material</th><th>Unit</th><th className="num">Raw store</th><th className="num">Reserved</th><th className="num">Free</th><th className="num">In progress</th><th className="num">Quarantine</th><th className="num">On order</th><th className="num">Open demand</th><th className="num">Safety stock</th><th className="num">Short</th>{write && <th />}</tr></thead>
            <tbody>{rows.map((m) => <tr key={m.id}><td><span className="font-medium">{m.code}</span><br /><span className="text-dim">{m.name}</span></td><td>{m.uom}</td>
              {["raw", "reserved", "available", "wip", "quarantine", "incoming", "demand", "safety_stock"].map((k) => <td key={k} className="num">{number(m[k])}</td>)}
              <td className={`num ${Number(m.shortage) > 0 ? "font-medium text-bad" : "text-dim"}`}>{number(m.shortage)}</td>
              {write && <td><select aria-label={`Action for ${m.code}`} className="input w-auto" value="" onChange={(e) => setForm({ kind: e.target.value as Kind, material: m })}><option value="">Action</option><option value="count">Record a count</option><option value="adjust">Request adjustment</option><option value="transfer">Quarantine or release</option></select></td>}</tr>)}</tbody>
          </table> : <Empty>No material matches.</Empty>}</Sheet>
          {form && <StockForm {...form} close={() => { setForm(undefined); materials.reload(); }} />}
        </>
      );
    }}</Load>
  );
}

type Kind = "count" | "adjust" | "transfer";
const TITLES: Record<Kind, string> = { count: "Record a physical count", adjust: "Request a stock adjustment", transfer: "Move between store and quarantine" };

function StockForm({ kind, material, close }: { kind: Kind; material: any; close: () => void }) {
  const [quantity, setQuantity] = useState("");
  const [location, setLocation] = useState("RAW");
  const [reason, setReason] = useState("");
  const [requestId] = useState(() => crypto.randomUUID());
  const [error, setError] = useState<ApiError>();
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      if (kind === "count") {
        const r = await api("/inventory/counts", { material_id: material.id, location, counted_qty: quantity });
        setDone(Number(r.difference) === 0 ? "The count matches the ledger." : `The count differs from the ledger by ${number(r.difference, 2)} ${material.uom}. Request an adjustment if you want to correct it.`);
      } else if (kind === "adjust") {
        await api("/inventory/adjustments", { material_id: material.id, location, quantity, reason });
        setDone("The request is waiting for approval. Stock has not changed yet.");
      } else {
        await api("/inventory/transfers", { material_id: material.id, source: location, target: location === "RAW" ? "QUARANTINE" : "RAW", quantity, reason, request_id: requestId });
        setDone("The material was moved.");
      }
    } catch (err) { setError(err as ApiError); }
    setBusy(false);
  }
  return (
    <Dialog title={TITLES[kind]} onClose={close}>
      {done ? <><p role="status">{done}</p><div className="mt-4 flex justify-end"><button className="btn btn-main" onClick={close}>Close</button></div></> : <form onSubmit={submit}>
        <p className="mb-3 text-dim">{material.code}, {material.name}. The ledger shows {number(material.raw, 2)} {material.uom} in the raw store and {number(material.quarantine, 2)} in quarantine.</p>
        <Field label={kind === "transfer" ? "Direction" : "Location"}>{(p) => <select {...p} className="input" value={location} onChange={(e) => setLocation(e.target.value)}>
          <option value="RAW">{kind === "transfer" ? "Raw store to quarantine" : "Raw store"}</option><option value="QUARANTINE">{kind === "transfer" ? "Quarantine to raw store" : "Quarantine"}</option></select>}</Field>
        <Field label={`${kind === "count" ? "Counted quantity" : "Quantity"} (${material.uom})`} hint={kind === "adjust" ? "Use a minus sign to reduce stock" : undefined}>{(p) => <input {...p} type="number" step="0.0001" min={kind === "adjust" ? undefined : 0} required className="input" value={quantity} onChange={(e) => setQuantity(e.target.value)} />}</Field>
        {kind !== "count" && <Field label="Reason">{(p) => <textarea {...p} required minLength={5} rows={2} className="input" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>}
        {error && <Problem error={error} />}
        <div className="mt-4 flex justify-end gap-2"><button type="button" className="btn" onClick={close}>Back</button><button className="btn btn-main" disabled={busy}>{kind === "adjust" ? "Request adjustment" : kind === "count" ? "Record count" : "Move"}</button></div>
      </form>}
    </Dialog>
  );
}

function Finished() {
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const goods = useApi<Paged<any>>(`/inventory/finished?page=${page}&q=${encodeURIComponent(useSettled(q))}`);
  return <><input type="search" aria-label="Search SKU" placeholder="SKU" className="input mb-3 max-w-64" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
    <Load from={goods}>{(d) => <Sheet>{d.items.length ? <table className="grid-table"><thead><tr><th>SKU</th><th>Colour</th><th>Size</th><th className="num">Pieces</th></tr></thead><tbody>{d.items.map((s) => <tr key={s.id}><td>{s.code}</td><td>{s.color}</td><td>{s.size}</td><td className="num">{number(s.quantity)}</td></tr>)}</tbody></table> : <Empty>No finished goods in stock match.</Empty>}<Pager {...d} go={setPage} /></Sheet>}</Load></>;
}

function Movements() {
  const [page, setPage] = useState(1);
  const [location, setLocation] = useState("");
  const [material, setMaterial] = useState("");
  const materials = useApi<any[]>("/materials");
  const moves = useApi<Paged<any>>(`/inventory/movements?page=${page}${location && `&location=${location}`}${material && `&material_id=${material}`}`);
  return <><div className="mb-3 flex flex-wrap gap-2">
    <select aria-label="Material" className="input w-auto" value={material} onChange={(e) => { setMaterial(e.target.value); setPage(1); }}><option value="">All items</option>{materials.data?.map((m) => <option key={m.id} value={m.id}>{m.code} {m.name}</option>)}</select>
    <select aria-label="Location" className="input w-auto" value={location} onChange={(e) => { setLocation(e.target.value); setPage(1); }}><option value="">All locations</option>{["RAW", "WIP", "FINISHED", "QUARANTINE"].map((l) => <option key={l} value={l}>{words(l)}</option>)}</select></div>
    <Load from={moves}>{(d) => <Sheet>{d.items.length ? <table className="grid-table"><thead><tr><th>Time</th><th>Item</th><th>Location</th><th>Movement</th><th className="num">Quantity</th><th>Because of</th><th>Recorded by</th></tr></thead>
      <tbody>{d.items.map((m) => <tr key={m.id}><td className="whitespace-nowrap">{dateTime(m.at)}</td><td>{m.item}</td><td>{words(m.location)}</td><td>{words(m.type)}</td><td className="num">{Number(m.quantity) > 0 ? "+" : ""}{number(m.quantity, 2)} {m.uom}</td><td>{words(m.ref_type)}{m.ref_id ? ` ${m.ref_id}` : ""}{m.reason && <span className="block text-dim">{m.reason}</span>}</td><td>{m.who ?? words(m.source_system)}</td></tr>)}</tbody></table> : <Empty>No movements match.</Empty>}<Pager {...d} go={setPage} /></Sheet>}</Load></>;
}

function Counts() {
  const [page, setPage] = useState(1);
  const counts = useApi<Paged<any>>(`/inventory/counts?page=${page}`);
  return <Load from={counts}>{(d) => <Sheet title="Counts that disagree with the ledger" note="A difference is a record to investigate, not a finding about anyone.">{d.items.length ? <table className="grid-table"><thead><tr><th>Counted on</th><th>Material</th><th className="num">Counted</th><th className="num">Ledger then</th><th className="num">Difference</th><th className="num">Percent</th></tr></thead>
    <tbody>{d.items.map((c) => <tr key={c.id}><td>{date(c.at)}</td><td>{c.material} {c.name}</td><td className="num">{number(c.counted, 2)}</td><td className="num">{number(c.ledger, 2)}</td><td className="num">{Number(c.difference) > 0 ? "+" : ""}{number(c.difference, 2)} {c.uom}</td><td className="num">{Number(c.ledger) ? `${number((100 * c.difference) / c.ledger, 1)}%` : "–"}</td></tr>)}</tbody></table> : <Empty>Every count matches the ledger.</Empty>}<Pager {...d} go={setPage} /></Sheet>}</Load>;
}

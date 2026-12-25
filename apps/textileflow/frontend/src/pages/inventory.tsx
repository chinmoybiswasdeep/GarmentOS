import { ExportLink } from "@/components/figures";
import { Link, useNavigate, useSearchParams } from "react-router";
import { Suspense, useState } from "react";
import { useUser } from "@/components/shell";
import { Dialog, Empty, Field, Heading, Load, Loading, Pager, Problem, Sheet, Tag, useSettled } from "@/components/ui";
import { api, type ApiError, date, dateTime, number, type Paged, useApi, words } from "@/lib/api";

const TABS = [["", "Materials"], ["short", "Short materials"], ["quarantine", "Quarantine"], ["dispositions", "Quarantine decisions"], ["finished", "Finished goods"], ["movements", "Movement ledger"], ["counts", "Count differences"], ["floor", "Floor observations"]];

function Inventory() {
  const navigate = useNavigate();
  const view = useSearchParams()[0].get("view") ?? "";
  const user = useUser();
  return (
    <>
      <Heading title="Inventory" note={`Balances are always the sum of the movement ledger. Stock source: ${user.stock_source.label}`}><ExportLink kind="materials">Download materials (CSV)</ExportLink></Heading>
      <nav aria-label="Inventory views" className="mb-3 flex flex-wrap gap-1 border-b border-line">{TABS.map(([key, label]) => (
        <button key={key} aria-current={view === key ? "page" : undefined} onClick={() => navigate(key ? `/inventory?view=${key}` : "/inventory", { replace: true })} className={`-mb-px cursor-pointer border-b-2 px-3 py-2 ${view === key ? "border-primary font-medium" : "border-transparent text-muted hover:text-ink"}`}>{label}</button>))}</nav>
      {view === "dispositions" ? <Dispositions /> : view === "finished" ? <Finished /> : view === "movements" ? <Movements /> : view === "counts" ? <Counts /> : view === "floor" ? <FloorObservations /> : <Materials view={view} />}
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
  const dispose = write || user.permissions.includes("quarantine.decide");
  return (
    <Load from={materials}>{(all) => {
      const rows = all.filter((m) => (view === "short" ? Number(m.shortage) > 0 : view === "quarantine" ? Number(m.quarantine) > 0 : true) && `${m.code} ${m.name}`.toLowerCase().includes(q.toLowerCase()));
      return (
        <>
          <input type="search" aria-label="Filter materials" placeholder="Code or name" className="input mb-3 max-w-64" value={q} onChange={(e) => setQ(e.target.value)} />
          <Sheet>{rows.length ? <table className="grid-table">
            <thead><tr><th>Material</th><th>Unit</th><th className="num">Raw store</th><th className="num">Reserved</th><th className="num">Free</th><th className="num">In progress</th><th className="num">Quarantine</th><th className="num">On order</th><th className="num">Open demand</th><th className="num">Safety stock</th><th className="num">Short</th>{dispose && <th />}</tr></thead>
            <tbody>{rows.map((m) => <tr key={m.id}><td><span className="font-medium">{m.code}</span><br /><span className="text-muted">{m.name}</span></td><td>{m.uom}</td>
              {["raw", "reserved", "available", "wip", "quarantine", "incoming", "demand", "safety_stock"].map((k) => <td key={k} className="num">{number(m[k])}</td>)}
              <td className={`num ${Number(m.shortage) > 0 ? "font-medium text-bad" : "text-muted"}`}>{number(m.shortage)}</td>
              {dispose && <td><select aria-label={`Action for ${m.code}`} className="input w-auto" value="" onChange={(e) => setForm({ kind: e.target.value as Kind, material: m })}><option value="">Action</option>
                {write && <><option value="count">Record a count</option><option value="adjust">Request adjustment</option><option value="transfer">Move to quarantine</option></>}
                {Number(m.quarantine) > 0 && <option value="dispose">Release, return or write off</option>}</select></td>}</tr>)}</tbody>
          </table> : <Empty>No material matches.</Empty>}</Sheet>
          {form && (form.kind === "dispose"
            ? <DisposeForm material={form.material} close={() => { setForm(undefined); materials.reload(); }} />
            : <StockForm kind={form.kind} material={form.material} close={() => { setForm(undefined); materials.reload(); }} />)}
        </>
      );
    }}</Load>
  );
}

type Kind = "count" | "adjust" | "transfer" | "dispose";
const TITLES: Record<Exclude<Kind, "dispose">, string> = { count: "Record a physical count", adjust: "Request a stock adjustment", transfer: "Move material into quarantine" };

function StockForm({ kind, material, close }: { kind: Exclude<Kind, "dispose">; material: any; close: () => void }) {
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
        await api("/inventory/transfers", { material_id: material.id, source: "RAW", target: "QUARANTINE", quantity, reason, request_id: requestId });
        setDone("The material is in quarantine. It can leave only through a release, return or write-off that someone with quality rights approves.");
      }
    } catch (err) { setError(err as ApiError); }
    setBusy(false);
  }
  return (
    <Dialog title={TITLES[kind]} onClose={close}>
      {done ? <><p role="status">{done}</p><div className="mt-4 flex justify-end"><button className="btn btn-main" onClick={close}>Close</button></div></> : <form onSubmit={submit}>
        <p className="mb-3 text-muted">{material.code}, {material.name}. The ledger shows {number(material.raw, 2)} {material.uom} in the raw store and {number(material.quarantine, 2)} in quarantine.</p>
        {kind === "count" && <Field label="Location">{(p) => <select {...p} className="input" value={location} onChange={(e) => setLocation(e.target.value)}>
          <option value="RAW">Raw store</option><option value="QUARANTINE">Quarantine</option></select>}</Field>}
        {kind === "adjust" && <p className="mb-3 text-muted">Adjusts the raw store. Quarantined stock changes only by a release, return or write-off under Quarantine.</p>}
        <Field label={`${kind === "count" ? "Counted quantity" : "Quantity"} (${material.uom})`} hint={kind === "adjust" ? "Use a minus sign to reduce stock" : undefined}>{(p) => <input {...p} type="number" step="0.0001" min={kind === "adjust" ? undefined : 0} required className="input" value={quantity} onChange={(e) => setQuantity(e.target.value)} />}</Field>
        {kind !== "count" && <Field label="Reason">{(p) => <textarea {...p} required minLength={5} rows={2} className="input" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>}
        {error && <Problem error={error} />}
        <div className="mt-4 flex justify-end gap-2"><button type="button" className="btn" onClick={close}>Back</button><button className="btn btn-main" disabled={busy}>{kind === "adjust" ? "Request adjustment" : kind === "count" ? "Record count" : "Move to quarantine"}</button></div>
      </form>}
    </Dialog>
  );
}

const DISPOSITIONS: Record<string, string> = { RELEASE: "Release to the raw store", RETURN: "Return to the supplier", WRITE_OFF: "Write off" };

function DisposeForm({ material, close }: { material: any; close: () => void }) {
  const [action, setAction] = useState("RELEASE");
  const [quantity, setQuantity] = useState("");
  const [supplier, setSupplier] = useState("");
  const [reason, setReason] = useState("");
  const [evidence, setEvidence] = useState("");
  const [error, setError] = useState<ApiError>();
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const suppliers = useApi<Paged<any>>(action === "RETURN" ? "/suppliers?size=100" : null);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      await api("/inventory/quarantine/dispositions", { material_id: material.id, action, quantity, reason, supplier_id: action === "RETURN" ? Number(supplier) : null, evidence: evidence || null });
      setDone(true);
    } catch (err) { setError(err as ApiError); }
    setBusy(false);
  }
  return (
    <Dialog title="Decide what happens to quarantined material" onClose={close}>
      {done ? <><p role="status">The request is waiting for someone with quality rights other than you. Stock has not changed yet.</p><div className="mt-4 flex justify-end"><button className="btn btn-main" onClick={close}>Close</button></div></> : <form onSubmit={submit}>
        <p className="mb-3 text-muted">{material.code}, {material.name}: {number(material.quarantine, 2)} {material.uom} in quarantine.</p>
        <Field label="Decision">{(p) => <select {...p} className="input" value={action} onChange={(e) => setAction(e.target.value)}>{Object.entries(DISPOSITIONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}</Field>
        {action === "RETURN" && <Field label="Supplier">{(p) => <select {...p} required className="input" value={supplier} onChange={(e) => setSupplier(e.target.value)}><option value="">Choose the supplier</option>{suppliers.data?.items.map((s) => <option key={s.id} value={s.id}>{s.code}, {s.name}</option>)}</select>}</Field>}
        <Field label={`Quantity (${material.uom})`}>{(p) => <input {...p} type="number" step="0.0001" min={0} max={material.quarantine} required className="input" value={quantity} onChange={(e) => setQuantity(e.target.value)} />}</Field>
        <Field label="Reason">{(p) => <textarea {...p} required minLength={5} rows={2} className="input" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
        <Field label="Evidence" hint="Optional: an inspection number, batch or roll card the reviewer should look at">{(p) => <input {...p} maxLength={200} className="input" value={evidence} onChange={(e) => setEvidence(e.target.value)} />}</Field>
        {error && <Problem error={error} />}
        <div className="mt-4 flex justify-end gap-2"><button type="button" className="btn" onClick={close}>Back</button><button className="btn btn-main" disabled={busy}>Request approval</button></div>
      </form>}
    </Dialog>
  );
}

function Dispositions() {
  const [page, setPage] = useState(1);
  const rows = useApi<Paged<any>>(`/inventory/quarantine/dispositions?page=${page}`);
  return <Load from={rows}>{(d) => <Sheet>{d.items.length ? <table className="grid-table"><thead><tr><th>Requested</th><th>Material</th><th>Decision</th><th className="num">Quantity</th><th>Reason</th><th>Requested by</th><th>Approval</th><th>Ledger</th></tr></thead>
    <tbody>{d.items.map((x) => <tr key={x.id}><td>{dateTime(x.requested_at)}</td><td>{x.material}</td><td>{DISPOSITIONS[x.action]}{x.supplier ? `: ${x.supplier}` : ""}</td><td className="num">{number(x.quantity, 2)} {x.uom}</td><td>{x.reason}{x.evidence && <><br /><span className="text-muted">Evidence: {x.evidence}</span></>}</td><td>{x.requested_by}</td><td>{x.approval_status ? words(x.approval_status) : "–"}</td><td>{x.posted ? "Posted" : "Not posted"}</td></tr>)}</tbody></table>
    : <Empty>No quarantine decisions yet. Use "Release, return or write off" on a material held in quarantine.</Empty>}<Pager {...d} go={setPage} /></Sheet>}</Load>;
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
      <tbody>{d.items.map((m) => <tr key={m.id}><td className="whitespace-nowrap">{dateTime(m.at)}</td><td>{m.item}</td><td>{words(m.location)}</td><td>{words(m.type)}</td><td className="num">{Number(m.quantity) > 0 ? "+" : ""}{number(m.quantity, 2)} {m.uom}</td><td>{words(m.ref_type)}{m.ref_id ? ` ${m.ref_id}` : ""}{m.reason && <span className="block text-muted">{m.reason}</span>}</td><td>{m.who ?? words(m.source_system)}</td></tr>)}</tbody></table> : <Empty>No movements match.</Empty>}<Pager {...d} go={setPage} /></Sheet>}</Load></>;
}

const OBSERVED: Record<string, string> = { "material.received": "Registered at ", "material.moved": "", "quality.batch.quarantined": "Held at ", "quality.batch.released": "Released at " };
const FLOOR_TONE: Record<string, "good" | "plain" | "bad"> = { POSTED: "good", NO_EFFECT: "plain", REJECTED: "bad" };

/** TextileFlow's decision on each movement FactoryTrack observed. A rejection is an exception for a person. */
function FloorObservations() {
  const [page, setPage] = useState(1);
  const [decision, setDecision] = useState("REJECTED");
  const [q, setQ] = useState("");
  const rows = useApi<Paged<any>>(`/inventory/floor-observations?page=${page}${decision && `&decision=${decision}`}&q=${encodeURIComponent(useSettled(q))}`);
  return <><div className="mb-3 flex flex-wrap gap-2">
    <select aria-label="Decision" className="input w-auto" value={decision} onChange={(e) => { setDecision(e.target.value); setPage(1); }}><option value="">All decisions</option>{["REJECTED", "NO_EFFECT", "POSTED"].map((x) => <option key={x} value={x}>{words(x)}</option>)}</select>
    <input type="search" aria-label="Search batch" placeholder="Batch" className="input max-w-64" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} /></div>
    <Load from={rows}>{(d) => <Sheet note="FactoryTrack reports where batches physically are. Most movements are already in the ledger through a receipt or a production start, so they change nothing here. A batch held after a rejected inspection is moved to quarantine once; releasing it on the floor does not take it out. A rejected observation needs someone to check it.">{d.items.length ? <table className="grid-table"><thead><tr><th>Observed</th><th>Batch</th><th>Material</th><th>Order</th><th>Movement</th><th>Decision</th><th>Reason</th></tr></thead>
      <tbody>{d.items.map((o) => <tr key={o.id}><td className="whitespace-nowrap">{dateTime(o.observed_at)}</td><td className="whitespace-nowrap"><Link className="link" to={`/floor/batches/${o.batch_code}`}>{o.batch_code}</Link></td><td className="whitespace-nowrap">{o.material_ref ?? "–"}</td><td className="whitespace-nowrap">{o.order_ref ?? "–"}</td><td className="whitespace-nowrap">{OBSERVED[o.event_type] ?? ""}{o.from_station ? `${o.from_station} → ` : ""}{o.to_station}</td><td><Tag value={o.decision} tone={FLOOR_TONE[o.decision]} />{o.ledger_ref ? <span className="block text-xs text-muted whitespace-nowrap">{o.ledger_ref}</span> : null}</td><td>{o.reason}</td></tr>)}</tbody></table>
      : <Empty>{decision === "REJECTED" ? "No rejected floor observations." : "No floor observations match."}</Empty>}<Pager {...d} go={setPage} /></Sheet>}</Load></>;
}

function Counts() {
  const [page, setPage] = useState(1);
  const counts = useApi<Paged<any>>(`/inventory/counts?page=${page}`);
  return <Load from={counts}>{(d) => <Sheet title="Counts that disagree with the ledger" note="A difference is a record to investigate, not a finding about anyone.">{d.items.length ? <table className="grid-table"><thead><tr><th>Counted on</th><th>Material</th><th className="num">Counted</th><th className="num">Ledger then</th><th className="num">Difference</th><th className="num">Percent</th></tr></thead>
    <tbody>{d.items.map((c) => <tr key={c.id}><td>{date(c.at)}</td><td>{c.material} {c.name}</td><td className="num">{number(c.counted, 2)}</td><td className="num">{number(c.ledger, 2)}</td><td className="num">{Number(c.difference) > 0 ? "+" : ""}{number(c.difference, 2)} {c.uom}</td><td className="num">{Number(c.ledger) ? `${number((100 * c.difference) / c.ledger, 1)}%` : "–"}</td></tr>)}</tbody></table> : <Empty>Every count matches the ledger.</Empty>}<Pager {...d} go={setPage} /></Sheet>}</Load>;
}

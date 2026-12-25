import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { useEffect, useState } from "react";
import { useUser } from "@/components/shell";
import { Empty, Heading, Load, Problem, Sheet, Tag } from "@/components/ui";
import { Replay } from "@/components/replay";
import { GenealogyCheck, Lineage } from "@/components/genealogy";
import { api, type ApiError, dateTime, number, useApi, words } from "@/lib/api";

const F = "/ft/api/v1";
const HEALTH_TONE: Record<string, "good" | "bad" | "plain"> = { ONLINE: "good", OFFLINE: "bad", NEVER_SEEN: "plain" };
const OUTCOME_TONE: Record<string, "good" | "warn" | "bad" | "plain"> = { MOVED: "good", SAME_PLACE: "plain", LATE: "warn", UNKNOWN_LABEL: "bad", HELD: "bad", GONE: "bad" };
const SOURCE_TEXT: Record<string, string> = { REGISTERED: "Registered", SCAN: "Device scan", MANUAL: "Recorded by hand", LINEAGE: "Made here" };
const GONE = ["SPLIT", "MERGED", "CONSUMED", "SHIPPED"];
const POSTING_TONE: Record<string, "good" | "warn" | "bad" | "plain"> = { POSTED: "good", NO_EFFECT: "plain", PENDING: "warn", REJECTED: "bad", NOT_SENT: "plain" };

/** TextileFlow's answer on one movement: the stock ledger owns the decision, FactoryTrack only shows it. */
function Posting({ p }: { p: { status: string; reason: string | null; ledger_ref: string | null } }) {
  return <span title={p.reason ?? undefined}><Tag value={p.status} tone={POSTING_TONE[p.status] ?? "plain"} />{p.ledger_ref ? <span className="ml-1 text-xs text-muted">{p.ledger_ref}</span> : null}</span>;
}
const KIND_TEXT: Record<string, string> = { QR_SCANNER: "QR scanner", RFID_GATE: "RFID gate" };

/** Re-read a path every few seconds, so scans sent by the virtual readers appear without a reload. */
function usePolling(reload: () => unknown, ms = 5000) {
  useEffect(() => { const t = setInterval(() => reload(), ms); return () => clearInterval(t); }, [reload, ms]);
}

/** FactoryTrack's floor: where batches are, what the virtual readers reported, and what looks wrong. */
export function Floor() {
  const user = useUser();
  const navigate = useNavigate();
  const params = useSearchParams()[0];
  const station = params.get("station") ?? "";
  const q = params.get("q") ?? "";
  const floor = useApi<any>(`${F}/floor`);
  const list = useApi<any[]>(`${F}/batches?${new URLSearchParams({ q, station })}`);
  usePolling(floor.reload);
  usePolling(list.reload);
  const set = (k: string, v: string) => { const next = new URLSearchParams(params); if (v) next.set(k, v); else next.delete(k); navigate(`/floor?${next}`, { replace: true }); };
  return (
    <>
      <Heading title="Floor and movements" note="FactoryTrack follows labelled batches from station to station. Every reader on this floor is virtual: scans come from the device simulator (python -m factorytrack.devices), not from hardware.">
        <Link className="btn" to="/floor/transport">Transport tasks</Link><Link className="btn" to="/floor/simulation">Transport simulation</Link>
      </Heading>
      <Load from={floor}>{(f) => (
        <>
          <Sheet title="Floor map" note={`${f.layout.name}. ${f.layout.note} Numbers are batches at each station; select a station to list them.`}>
            <FloorMap stations={f.stations} aisles={f.aisles} selected={station} pick={(c) => set("station", c === station ? "" : c)} />
          </Sheet>
          {f.alerts.length > 0 && (
            <Sheet title="Alerts" note="From the last 24 hours. A late or unknown read is stored but moves nothing; it may mean a missed scan or a mislabelled batch, not a fault by anyone.">
              <ul className="divide-y divide-line">{f.alerts.map((a: any, i: number) => (
                <li key={i} className="flex flex-wrap items-center gap-2 px-3 py-2"><Tag value={a.kind} tone={a.kind === "LATE" ? "warn" : "bad"} /><span>{a.message}</span>{a.at && <span className="text-xs text-muted">{dateTime(a.at)}</span>}</li>))}</ul>
            </Sheet>
          )}
        </>
      )}</Load>
      {user.floor.includes("floor.move") && <Register stations={floor.data?.stations ?? []} done={(code) => navigate(`/floor/batches/${code}`)} />}
      <div className="mb-3 flex flex-wrap gap-2">
        <input aria-label="Search batches" placeholder="Batch, description or order" className="input w-64" defaultValue={q}
          onKeyDown={(e) => e.key === "Enter" && set("q", e.currentTarget.value)} />
        <select aria-label="Station" className="input w-auto" value={station} onChange={(e) => set("station", e.target.value)}>
          <option value="">All stations</option>{floor.data?.stations.map((s: any) => <option key={s.code} value={s.code}>{s.name}</option>)}</select>
      </div>
      <Load from={list}>{(rows) => (
        <Sheet title="Batches">
          {rows.length ? <table className="grid-table">
            <thead><tr><th>Batch</th><th>Description</th><th className="num">Quantity</th><th>Station</th><th>Status</th><th>Order</th><th>Last moved</th></tr></thead>
            <tbody>{rows.map((b) => <tr key={b.code}>
              <td><Link className="link" to={`/floor/batches/${b.code}`}>{b.code}</Link></td><td>{b.description}</td>
              <td className="num">{number(b.quantity, b.uom === "KG" || b.uom === "M" ? 3 : 0)} {b.uom}</td><td>{b.station}</td>
              <td><Tag value={b.status} tone={b.status === "QUARANTINED" ? "bad" : "plain"} /></td><td>{b.order_ref ?? ""}</td><td className="whitespace-nowrap">{dateTime(b.last_moved_at)}</td></tr>)}</tbody>
          </table> : <Empty>No batch matches.</Empty>}
        </Sheet>
      )}</Load>
      <GenealogyCheck />
      <Load from={floor}>{(f) => (
        <div className="grid gap-4 lg:grid-cols-2">
          <Sheet title="Latest movements">
            {f.recent.length ? <table className="grid-table">
              <thead><tr><th>Batch</th><th>From</th><th>To</th><th>How</th><th>Stock ledger</th><th>When</th></tr></thead>
              <tbody>{f.recent.map((m: any, i: number) => <tr key={i}><td className="whitespace-nowrap"><Link className="link" to={`/floor/batches/${m.batch}`}>{m.batch}</Link></td><td className="whitespace-nowrap">{m.from ?? "–"}</td><td className="whitespace-nowrap">{m.to}</td><td>{SOURCE_TEXT[m.source]}</td><td><Posting p={m.posting} /></td><td className="whitespace-nowrap">{dateTime(m.at)}</td></tr>)}</tbody>
            </table> : <Empty>No movement yet.</Empty>}
          </Sheet>
          <Sheet title="Readers" note="Simulated. Online means a heartbeat or scan in the last two minutes.">
            <table className="grid-table">
              <thead><tr><th>Reader</th><th>Kind</th><th>Station</th><th>State</th><th>Last heard</th></tr></thead>
              <tbody>{f.devices.map((d: any) => <tr key={d.code}><td className="whitespace-nowrap">{d.code}</td><td className="whitespace-nowrap">{KIND_TEXT[d.kind] ?? words(d.kind)}</td><td className="whitespace-nowrap">{d.station}</td><td><Tag value={d.health} tone={HEALTH_TONE[d.health]} /></td><td className="whitespace-nowrap">{d.last_seen_at ? dateTime(d.last_seen_at) : "–"}</td></tr>)}</tbody>
            </table>
          </Sheet>
        </div>
      )}</Load>
    </>
  );
}

function FloorMap({ stations, aisles, selected, pick }: { stations: any[]; aisles: any[]; selected: string; pick: (code: string) => void }) {
  const xs = stations.map((s) => s.x_m), ys = stations.map((s) => s.y_m);
  const scale = 6, pad = 46, minX = Math.min(...xs), minY = Math.min(...ys);
  const W = (Math.max(...xs) - minX) * scale + pad * 2, H = (Math.max(...ys) - minY) * scale + pad * 2;
  const at = (s: any) => [pad + (s.x_m - minX) * scale, pad + (s.y_m - minY) * scale];
  const by = Object.fromEntries(stations.map((s) => [s.code, s]));
  return (
    <div className="overflow-x-auto p-3">
      <svg viewBox={`0 0 ${W} ${H}`} role="group" aria-label="Floor map: stations joined by aisles, with the number of batches at each" className="mx-auto block w-full max-w-[52rem]">
        {aisles.map((a) => { const [x1, y1] = at(by[a.from]), [x2, y2] = at(by[a.to]); return (
          <g key={`${a.from}-${a.to}`}><line x1={x1} y1={y1} x2={x2} y2={y2} stroke="var(--color-control)" strokeWidth={6} strokeLinecap="round" />
            <text x={(x1 + x2) / 2} y={(y1 + y2) / 2 - 6} textAnchor="middle" fontSize="9" fill="var(--color-muted)" stroke="var(--color-surface)" strokeWidth={3} paintOrder="stroke">{number(a.metres)} m</text></g>); })}
        {stations.map((s) => { const [x, y] = at(s), on = s.code === selected; return (
          <g key={s.code} role="button" tabIndex={0} aria-pressed={on} aria-label={`${s.code} ${s.kind === "CHARGING" ? "vehicles" : `${s.batches} batch${s.batches === 1 ? "" : "es"}`}, ${s.name}`} className="cursor-pointer"
            onClick={() => pick(s.code)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), pick(s.code))}>
            <rect x={x - 38} y={y - 17} width={76} height={34} rx={4} fill={on ? "var(--color-primary)" : s.kind === "CHARGING" ? "var(--color-surface-muted)" : "var(--color-surface)"} stroke={on ? "var(--color-primary-hover)" : "var(--color-control)"} />
            <text x={x} y={y - 2} textAnchor="middle" fontSize="11" fontWeight="600" fill={on ? "var(--color-surface)" : "var(--color-ink)"}>{s.code}{" "}</text>
            <text x={x} y={y + 11} textAnchor="middle" fontSize="10" fill={on ? "var(--color-surface)" : "var(--color-muted)"}>{s.kind === "CHARGING" ? "vehicles" : `${s.batches} batch${s.batches === 1 ? "" : "es"}`}</text>
            <title>{s.name}</title>
          </g>); })}
      </svg>
    </div>
  );
}

function Register({ stations, done }: { stations: any[]; done: (code: string) => void }) {
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    setBusy(true); setError(undefined);
    try { done((await api<any>(`${F}/batches`, { ...f, order_ref: f.order_ref || null, material_ref: f.material_ref || null })).code); } catch (err) { setError(err as ApiError); }
    setBusy(false);
  }
  return (
    <Sheet title="Register a batch" note="Gives a labelled lot a place on the floor. The label carries the batch code; QR images are not generated in this demo.">
      <form className="flex flex-wrap items-end gap-3 p-3.5" onSubmit={submit}>
        <label className="grid gap-1"><span>Batch code</span><input name="code" required className="input w-36" placeholder="ROLL-24101" maxLength={40} /></label>
        <label className="grid gap-1"><span>Description</span><input name="description" required className="input w-64" maxLength={200} /></label>
        <label className="grid gap-1"><span>Quantity</span><input name="quantity" required inputMode="decimal" className="input w-28" /></label>
        <label className="grid gap-1"><span>Unit</span><select name="uom" className="input w-auto">{["KG", "M", "PCS", "BUNDLE", "CTN", "ROLL"].map((u) => <option key={u}>{u}</option>)}</select></label>
        <label className="grid gap-1"><span>Station</span><select name="station" className="input w-auto">{stations.filter((s) => s.kind !== "CHARGING").map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}</select></label>
        <label className="grid gap-1"><span>Material</span><input name="material_ref" className="input w-36" placeholder="MAT-005" maxLength={60} /></label>
        <label className="grid gap-1"><span>Order</span><input name="order_ref" className="input w-32" maxLength={60} /></label>
        <button className="btn btn-main" disabled={busy || !stations.length}>{busy ? "Registering…" : "Register"}</button>
      </form>
      {error && <div className="px-3.5 pb-3.5"><Problem error={error} /></div>}
    </Sheet>
  );
}

export function FloorBatch() {
  const code = useParams().code!;
  const user = useUser();
  const batch = useApi<any>(`${F}/batches/${encodeURIComponent(code)}`);
  const floor = useApi<any>(`${F}/floor`);
  return (
    <Load from={batch}>{(b) => (
      <>
        <Heading title={`Batch ${b.code}`} note={b.description}><Link className="btn" to={`/timeline?batch=${encodeURIComponent(b.code)}`}>Timeline</Link><Link className="btn" to="/floor">Floor</Link></Heading>
        {b.status === "QUARANTINED" && <p role="alert" className="mb-4 rounded border border-bad/40 bg-bad-wash p-3 text-bad">On hold: a person rejected this batch in fabric inspection {b.held_inspections.join(", ")}. It can go only to inspection until someone with quality rights releases it.</p>}
        {b.status === "QUARANTINED" && user.floor.includes("floor.release") && <Release code={b.code} done={() => batch.reload()} />}
        {(b.status === "AVAILABLE" || b.status === "QUARANTINED") && user.floor.includes("floor.release") && <Hold code={b.code} done={() => batch.reload()} />}
        <Sheet>
          <dl className="grid grid-cols-2 gap-x-6 gap-y-2 p-3.5 sm:grid-cols-4">
            {[["Station now", b.station], ["Quantity", `${number(b.quantity, b.uom === "KG" || b.uom === "M" ? 3 : 0)} ${b.uom}`], ["Status", words(b.status)], ["Order", !b.order ? "–" : b.order.known ? `${b.order.order_no} (${words(b.order.status)})` : `${b.order.order_no} (not yet reported by TextileFlow)`],
              ["Material", b.material_ref ?? "–"], ["Registered by", b.registered_by], ["Last moved", dateTime(b.last_moved_at)]].map(([k, v]) => (
              <div key={k}><dt className="text-xs text-muted">{k}</dt><dd>{v}</dd></div>))}
          </dl>
        </Sheet>
        <Sheet title="Where it has been" note="Movements are never edited; a correction is a new movement. TextileFlow decides whether each one changes the stock ledger; Pending means its answer has not arrived.">
          <table className="grid-table">
            <thead><tr><th>From</th><th>To</th><th>How</th><th>Note</th><th>Stock ledger</th><th>When</th></tr></thead>
            <tbody>{b.movements.map((m: any) => <tr key={m.id}><td className="whitespace-nowrap">{m.from ?? "–"}</td><td className="whitespace-nowrap">{m.to}</td><td>{SOURCE_TEXT[m.source]}</td><td>{m.note ?? ""}</td><td><Posting p={m.posting} />{m.posting.reason ? <div className="text-xs text-muted">{m.posting.reason}</div> : null}</td><td className="whitespace-nowrap">{dateTime(m.at)}</td></tr>)}</tbody>
          </table>
        </Sheet>
        <Sheet title="Reads of its label" note="Every read is kept, including repeats the server recognised, late reads and reads at the same place.">
          {b.scans.length ? <table className="grid-table">
            <thead><tr><th>Reader</th><th>Station</th><th>Outcome</th><th>Read at</th><th>Received</th></tr></thead>
            <tbody>{b.scans.map((s: any) => <tr key={s.id}><td>{s.device}</td><td>{s.station}</td><td><Tag value={s.outcome} tone={OUTCOME_TONE[s.outcome]} /></td><td className="whitespace-nowrap">{dateTime(s.scanned_at)}</td><td className="whitespace-nowrap">{dateTime(s.received_at)}</td></tr>)}</tbody>
          </table> : <Empty>No reader has reported this label.</Empty>}
        </Sheet>
        {floor.data && <Lineage key={b.code} code={b.code} here={b.station} stations={floor.data.stations} canMove={user.floor.includes("floor.move")} done={() => batch.reload()} />}
        {GONE.includes(b.status) && <p className="mb-4 text-muted">This batch no longer exists on the floor ({words(b.status).toLowerCase()}). A read of its label is kept but moves nothing.</p>}
        {user.floor.includes("floor.move") && floor.data && !GONE.includes(b.status) && <MoveByHand code={b.code} here={b.station} stations={floor.data.stations} done={() => batch.reload()} />}
      </>
    )}</Load>
  );
}

function Release({ code, done }: { code: string; done: () => void }) {
  const [error, setError] = useState<ApiError>();
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(undefined);
    try { await api(`${F}/batches/${encodeURIComponent(code)}/release`, Object.fromEntries(new FormData(e.currentTarget))); done(); } catch (err) { setError(err as ApiError); }
  }
  return (
    <Sheet title="Release the hold" note="Accepting another image does not release a batch. Say why it may be used again; this is audited and sent to TextileFlow.">
      <form className="flex flex-wrap items-end gap-3 p-3.5" onSubmit={submit}>
        <label className="grid gap-1"><span>Why it may be used</span><input name="reason" required minLength={5} className="input w-96" maxLength={500} /></label>
        <button className="btn">Release</button>
      </form>
      {error && <div className="px-3.5 pb-3.5"><Problem error={error} /></div>}
    </Sheet>
  );
}

function Hold({ code, done }: { code: string; done: () => void }) {
  const [error, setError] = useState<ApiError>();
  const asked = new URLSearchParams(window.location.search).get("inspection") ?? "";
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(undefined);
    const f = new FormData(e.currentTarget);
    try { await api(`${F}/batches/${encodeURIComponent(code)}/hold`, { inspection_id: Number(f.get("inspection_id")), reason: f.get("reason") }); done(); } catch (err) { setError(err as ApiError); }
  }
  return (
    <Sheet title="Hold for a missed rejection" note="Use this when the reconciliation report shows an inspection rejected in fabric inspection that the floor never held. It is audited and sent to TextileFlow; only a release lifts it.">
      <form className="flex flex-wrap items-end gap-3 p-3.5" onSubmit={submit}>
        <label className="grid gap-1"><span>Inspection</span><input name="inspection_id" type="number" min={1} required defaultValue={asked} className="input w-32" /></label>
        <label className="grid gap-1"><span>Why it is held</span><input name="reason" required minLength={5} className="input w-96" maxLength={500} /></label>
        <button className="btn">Hold</button>
      </form>
      {error && <div className="px-3.5 pb-3.5"><Problem error={error} /></div>}
    </Sheet>
  );
}

function MoveByHand({ code, here, stations, done }: { code: string; here: string; stations: any[]; done: () => void }) {
  const [error, setError] = useState<ApiError>();
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const f = Object.fromEntries(new FormData(form));
    setError(undefined);
    try { await api(`${F}/batches/${encodeURIComponent(code)}/move`, f); form.reset(); done(); } catch (err) { setError(err as ApiError); }
  }
  return (
    <Sheet title="Record a move by hand" note="For a move no reader saw. It is marked as recorded by hand and audited.">
      <form className="flex flex-wrap items-end gap-3 p-3.5" onSubmit={submit}>
        <label className="grid gap-1"><span>To station</span><select name="station" className="input w-auto">{stations.filter((s) => s.code !== here && s.kind !== "CHARGING").map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}</select></label>
        <label className="grid gap-1"><span>Reason</span><input name="note" required className="input w-72" maxLength={500} /></label>
        <button className="btn">Record move</button>
      </form>
      {error && <div className="px-3.5 pb-3.5"><Problem error={error} /></div>}
    </Sheet>
  );
}

// --- transport simulation ---------------------------------------------------------------------------------
const METRICS: [string, string, number, number, string][] = [
  ["throughput_per_hour", "Requests completed per hour", 1, 1, ""],
  ["wait_mean_s", "Mean wait for a vehicle", 1 / 60, 2, " min"],
  ["wait_p95_s", "95th percentile wait", 1 / 60, 2, " min"],
  ["wait_max_s", "Longest wait", 1 / 60, 1, " min"],
  ["lead_mean_s", "Mean time from request to delivery", 1 / 60, 2, " min"],
  ["on_time_share", "Delivered by the due time", 100, 1, "%"],
  ["tardiness_mean_s", "Mean lateness", 1 / 60, 2, " min"],
  ["starved", "Requests waiting longer than the starvation limit", 1, 1, ""],
  ["travel_m", "Distance travelled", 1 / 1000, 2, " km"],
  ["empty_share", "Travel done empty", 100, 1, "%"],
  ["utilization", "Time on jobs", 100, 1, "%"],
  ["charging_share", "Time charging", 100, 1, "%"],
  ["dock_wait_mean_s", "Mean wait for a free dock", 1, 1, " s"],
  ["queue_mean", "Mean requests waiting", 1, 2, ""],
  ["wip_mean", "Mean requests open (work in progress)", 1, 2, ""],
  ["queued_at_end", "Requests still waiting at the end", 1, 1, ""],
];
const COLOUR: Record<string, string> = { MANUAL: "var(--series-1)", FIFO: "var(--series-2)", NEAREST: "var(--series-3)", OPTIMISED: "var(--series-4)" };
const SIM_NOTE = "A simulation of a made-up floor: demand, speeds, handling times and batteries are assumptions, not measurements. It compares dispatch rules under those assumptions, says nothing about physical safety, and controls no vehicle.";
const RULES = "All rules run on the same seeds, so each faces exactly the same requests. MANUAL: the same number of people with trolleys (slower, no charging), oldest request first. FIFO: the oldest request goes to the vehicle idle longest. NEAREST: the closest idle vehicle and waiting request are matched first. OPTIMISED: all idle vehicles and waiting requests are matched at once to minimise empty driving less a credit for waiting (OR-Tools).";

export function Simulation() {
  const user = useUser();
  const navigate = useNavigate();
  const runs = useApi<any[]>(`${F}/simulations`);
  const floor = useApi<any>(`${F}/floor`);
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const n = Number(form.get("seeds"));
    const body = {
      name: form.get("name"),
      scenario: { vehicles: Number(form.get("vehicles")), tasks_per_hour: Number(form.get("tasks_per_hour")), hours: Number(form.get("hours")),
        docks_per_station: Number(form.get("docks")), due_minutes: Number(form.get("due")), manual_speed_m_s: Number(form.get("manual_speed")),
        blocked: form.getAll("blocked").map((v) => String(v).split("|")) },
      seeds: Array.from({ length: n }, (_, i) => i + 1),
    };
    setBusy(true); setError(undefined);
    try { navigate(`/floor/simulation/${(await api<any>(`${F}/simulations`, body)).id}`); } catch (err) { setError(err as ApiError); setBusy(false); }
  }
  return (
    <>
      <Heading title="Transport simulation" note={SIM_NOTE}><Link className="btn" to="/floor">Floor</Link></Heading>
      {user.floor.includes("floor.simulate") && (
        <Sheet title="Compare dispatch rules" note={RULES}>
          <form className="grid gap-3 p-3.5" onSubmit={submit}>
            <div className="flex flex-wrap items-end gap-3">
              <label className="grid gap-1"><span>Name</span><input name="name" className="input w-56" maxLength={120} placeholder="Three vehicles, normal day" /></label>
              <label className="grid gap-1"><span>Vehicles</span><input name="vehicles" type="number" min={1} max={20} defaultValue={3} required className="input w-24" /></label>
              <label className="grid gap-1"><span>Requests per hour</span><input name="tasks_per_hour" type="number" min={1} max={600} step="any" defaultValue={36} required className="input w-28" /></label>
              <label className="grid gap-1"><span>Shift length (hours)</span><input name="hours" type="number" min={1} max={24} step="any" defaultValue={8} required className="input w-28" /></label>
              <label className="grid gap-1"><span>Docks per station</span><input name="docks" type="number" min={1} max={10} defaultValue={2} required className="input w-24" /></label>
              <label className="grid gap-1"><span>Due after (minutes)</span><input name="due" type="number" min={1} max={480} step="any" defaultValue={15} required className="input w-24" /></label>
              <label className="grid gap-1"><span>Walking speed, manual (m/s)</span><input name="manual_speed" type="number" min={0.1} max={3} step="any" defaultValue={0.8} required className="input w-24" /></label>
              <label className="grid gap-1"><span>Seeds</span><input name="seeds" type="number" min={2} max={30} defaultValue={10} required className="input w-24" /></label>
            </div>
            {floor.data && <fieldset><legend className="mb-1">Close aisles (optional)</legend>
              <div className="flex flex-wrap gap-x-4 gap-y-1">{floor.data.aisles.map((a: any) => (
                <label key={`${a.from}|${a.to}`} className="flex items-center gap-1.5"><input type="checkbox" name="blocked" value={`${a.from}|${a.to}`} />{a.from} to {a.to}</label>))}</div></fieldset>}
            <div><button className="btn btn-main" disabled={busy}>{busy ? "Running…" : "Run simulation"}</button></div>
          </form>
          {error && <div className="px-3.5 pb-3.5"><Problem error={error} /></div>}
        </Sheet>
      )}
      <Load from={runs}>{(rows) => (
        <Sheet title="Saved simulations">
          {rows.length ? <table className="grid-table">
            <thead><tr><th>Name</th><th className="num">Vehicles</th><th className="num">Requests per hour</th><th className="num">Seeds</th><th>By</th><th>When</th></tr></thead>
            <tbody>{rows.map((r) => <tr key={r.id}><td><Link className="link" to={`/floor/simulation/${r.id}`}>{r.name}</Link></td><td className="num">{r.vehicles}</td>
              <td className="num">{number(r.tasks_per_hour, 0)}</td><td className="num">{r.seeds}</td><td>{r.created_by}</td><td className="whitespace-nowrap">{dateTime(r.created_at)}</td></tr>)}</tbody>
          </table> : <Empty>No simulation has been run yet.</Empty>}
        </Sheet>
      )}</Load>
    </>
  );
}

// Rounding can leave "-0.0"; show it as "0.0".
const fixed = (v: number, digits: number) => { const s = number(v, digits); return /^-0(\.0+)?$/.test(s) ? s.slice(1) : s; };
const show = (x: any, scale: number, digits: number, unit: string) => `${fixed(x.mean * scale, digits)}${unit}`;
const range = (x: any, scale: number, digits: number) => `${fixed(x.low * scale, digits)} to ${fixed(x.high * scale, digits)}`;

export function SimulationRun() {
  const id = useParams().id;
  const run = useApi<any>(`${F}/simulations/${id}`);
  const floor = useApi<any>(`${F}/floor`);
  const [metric, setMetric] = useState("wait_mean_s");
  return (
    <Load from={run}>{(r) => {
      const sc = r.scenario, policies: string[] = r.order;
      const shown = METRICS.filter(([k]) => r.summary[policies[0]][k] !== undefined);  // older runs lack the newer measures
      const m = shown.find(([k]) => k === metric) ?? shown[0];
      return (
        <>
          <Heading title={r.name} note={SIM_NOTE}><Link className="btn" to="/floor/simulation">All simulations</Link></Heading>
          <Sheet>
            <dl className="grid grid-cols-2 gap-x-6 gap-y-2 p-3.5 sm:grid-cols-4">
              {[["Vehicles", sc.vehicles], ["Requests per hour", number(sc.tasks_per_hour, 0)], ["Shift", `${sc.hours} h, first ${number(sc.warmup_hours * 60)} min not counted`],
                ["Seeds", `${r.seeds.length} (1 to ${r.seeds.length})`], ["Speed", `${sc.speed_m_s} m/s${sc.manual_speed_m_s ? `; people ${sc.manual_speed_m_s} m/s` : ""}`],
                ["Docks per station", sc.docks_per_station ?? "Not modelled (older engine)"], ["Due after", sc.due_minutes ? `${sc.due_minutes} min` : "Not modelled (older engine)"], ["Closed aisles", sc.blocked.length ? sc.blocked.map((b: string[]) => b.join("–")).join(", ") : "None"],
                ["Checks", r.checks.conservation && r.checks.chronology ? "Every request accounted for, in order" : "FAILED: see the engine tests"],
                ["Computed", `${number(r.seconds, 2)} s by ${r.created_by}, ${dateTime(r.created_at)}`]].map(([k, v]) => (
                <div key={k}><dt className="text-xs text-muted">{k}</dt><dd>{v}</dd></div>))}
            </dl>
          </Sheet>
          <Sheet title="Compare one measure" note="Dot: mean across seeds. Line: 95% interval." action={
            <select aria-label="Measure" className="input w-auto" value={metric} onChange={(e) => setMetric(e.target.value)}>{shown.map(([k, label]) => <option key={k} value={k}>{label}</option>)}</select>}>
            <IntervalChart label={m[1]} rows={policies.map((p) => ({ name: p, colour: COLOUR[p], ...r.summary[p][m[0]] }))} scale={m[2]} digits={m[3]} unit={m[4]} />
          </Sheet>
          <Sheet title="All measures" note={`Mean across seeds, 95% interval below it. The last columns are each rule minus ${r.baseline}, seed by seed.`}>
            <div className="overflow-x-auto"><table className="grid-table">
              <thead><tr><th>Measure</th>{policies.map((p) => <th key={p} className="num">{p}</th>)}{policies.slice(1).map((p) => <th key={p} className="num">{p} minus {r.baseline}</th>)}</tr></thead>
              <tbody>{shown.map(([k, label, scale, digits, unit]) => <tr key={k}><td>{label}</td>
                {policies.map((p) => <td key={p} className="num">{show(r.summary[p][k], scale, digits, unit)}<div className="text-xs text-muted">{range(r.summary[p][k], scale, digits)}</div></td>)}
                {policies.slice(1).map((p) => <td key={p} className="num">{show(r.paired[p][k], scale, digits, unit)}<div className="text-xs text-muted">{range(r.paired[p][k], scale, digits)}</div></td>)}</tr>)}</tbody>
            </table></div>
          </Sheet>
          {r.engine === "transport-sim-2" && floor.data
            ? <Replay runId={r.id} policies={policies} seeds={r.seeds} stations={floor.data.stations} aisles={floor.data.aisles} />
            : r.engine !== "transport-sim-2" && <p className="mb-4 text-muted">This run was computed by an older engine ({r.engine}), so it cannot be replayed step by step. Run the scenario again to replay it.</p>}
          <details className="sheet mb-4"><summary className="cursor-pointer px-3 py-2.5 font-semibold">Each seed</summary>
            <table className="grid-table">
              <thead><tr><th>Seed</th><th>Rule</th><th className="num">Requests</th><th className="num">Completed</th><th className="num">Mean wait (min)</th><th className="num">Longest wait (min)</th><th className="num">On time</th><th className="num">Travel empty</th><th className="num">Waiting at end</th></tr></thead>
              <tbody>{r.runs.map((x: any) => <tr key={`${x.seed}-${x.policy}`}><td>{x.seed}</td><td>{x.policy}</td><td className="num">{x.requests}</td><td className="num">{x.completed}</td>
                <td className="num">{number(x.wait_mean_s / 60, 2)}</td><td className="num">{number(x.wait_max_s / 60, 1)}</td><td className="num">{x.on_time_share === undefined ? "–" : `${number(x.on_time_share * 100, 1)}%`}</td><td className="num">{number(x.empty_share * 100, 1)}%</td><td className="num">{x.queued_at_end}</td></tr>)}</tbody>
            </table>
          </details>
          <p className="text-xs text-muted">Not modelled: vehicles blocking each other in aisles, station buffers filling up, breakdowns, shifts and breaks (which flatters MANUAL), loads needing more than one trip, and physical safety. Engine {r.engine}, layout {r.layout.code} version {r.layout.version}.</p>
        </>
      );
    }}</Load>
  );
}

type IntervalRow = { name: string; colour: string; mean: number; low: number; high: number };

/** Mean and 95% interval per dispatch rule, on one axis starting at zero. */
function IntervalChart({ label, rows, scale, digits, unit }: { label: string; rows: IntervalRow[]; scale: number; digits: number; unit: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 640, left = 84, right = 150, row = 40, top = 8, axis = 26, H = top + rows.length * row + axis;
  const peak = Math.max(...rows.map((r) => Math.max(r.high, r.mean) * scale), 1e-9);
  const step = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000].find((s) => peak / s <= 5) ?? 2000;
  const ceiling = Math.ceil(peak / step) * step;
  const x = (v: number) => left + (W - left - right) * (Math.max(0, v) / ceiling);
  const ticks = Array.from({ length: Math.round(ceiling / step) + 1 }, (_, i) => i * step);
  return (
    <div className="p-3">
      <ul className="mb-2 flex gap-4 text-xs text-muted">{rows.map((r) => <li key={r.name}><span className="mr-1.5 inline-block size-2.5 rounded-full" style={{ background: r.colour }} />{r.name}</li>)}</ul>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${label}: ${rows.map((r) => `${r.name} ${number(r.mean * scale, digits)}${unit}, interval ${number(r.low * scale, digits)} to ${number(r.high * scale, digits)}`).join("; ")}`} className="block w-full max-w-[40rem]">
        {ticks.map((t) => <g key={t}><line x1={x(t)} x2={x(t)} y1={top} y2={H - axis} stroke="var(--color-line)" /><text x={x(t)} y={H - 8} textAnchor="middle" fontSize="11" fill="var(--color-muted)">{number(t, step < 1 ? 1 : 0)}</text></g>)}
        {rows.map((r, i) => { const y = top + i * row + row / 2; return (
          <g key={r.name} opacity={hover === null || hover === i ? 1 : 0.45} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <rect x={0} y={y - row / 2} width={W} height={row} fill="transparent" />
            <text x={left - 10} y={y + 4} textAnchor="end" fontSize="12" fill="var(--color-ink)">{r.name}</text>
            <line x1={x(r.low * scale)} x2={x(r.high * scale)} y1={y} y2={y} stroke={r.colour} strokeWidth={2} strokeLinecap="round" />
            <circle cx={x(r.mean * scale)} cy={y} r={5} fill={r.colour} stroke="var(--color-surface)" strokeWidth={2} />
            <text x={x(r.high * scale) + 10} y={y + 4} fontSize="12" fill="var(--color-ink)">{number(r.mean * scale, digits)}{unit}
              {hover === i && <tspan fill="var(--color-muted)"> ({number(r.low * scale, digits)} to {number(r.high * scale, digits)})</tspan>}</text>
          </g>); })}
      </svg>
    </div>
  );
}

import { Link, useNavigate, useSearchParams } from "react-router";
import { useState } from "react";
import { useUser } from "@/components/shell";
import { Dialog, Empty, Field, Heading, Load, Pager, Problem, Sheet, Tag } from "@/components/ui";
import { api, type ApiError, date, dateTime, number, type Paged, useApi } from "@/lib/api";

const METHODS = [["CP_SAT", "Optimised (CP-SAT)"], ["EDD", "Earliest due date"], ["FIFO", "First in, first out"]] as const;
const label = (m: string) => METHODS.find(([k]) => k === m)?.[1] ?? m;
const days = (v: any) => `${number(v, 1)} d`;

export default function Planning() {
  const user = useUser();
  const navigate = useNavigate();
  const id = useSearchParams()[0].get("plan");
  const [making, setMaking] = useState(false);
  return (
    <>
      <Heading title="Production planning" note="A plan is a proposal. The owner approves it; release announces each order's line and dates. Nothing starts on the floor until a person starts it.">
        {user.permissions.includes("order.produce") && <button className="btn btn-main" onClick={() => setMaking(true)}>Make a plan</button>}
      </Heading>
      {id ? <Plan id={Number(id)} back={() => navigate("/planning")} /> : <Plans />}
      {making && <MakePlan close={() => setMaking(false)} done={(planId) => { setMaking(false); navigate(`/planning?plan=${planId}`); }} />}
    </>
  );
}

function Plans() {
  const [page, setPage] = useState(1);
  const rows = useApi<Paged<any>>(`/planning/schedules?page=${page}`);
  return <Load from={rows}>{(d) => <Sheet>{d.items.length ? <table className="grid-table">
    <thead><tr><th>Plan</th><th>Made</th><th>Proposed method</th><th className="num">Orders</th><th className="num">Late</th><th className="num">Tardiness</th><th className="num">Makespan</th><th>Status</th></tr></thead>
    <tbody>{d.items.map((p) => { const s = p.summary[p.method]; return <tr key={p.id}>
      <td><Link className="link" to={`/planning?plan=${p.id}`}>{p.schedule_no}</Link></td><td>{dateTime(p.created_at)}<br /><span className="text-muted">{p.created_by}</span></td><td>{label(p.method)}</td>
      <td className="num">{s.orders}</td><td className="num">{s.late_orders}</td><td className="num">{days(s.total_tardiness_days)}</td><td className="num">{days(s.makespan_days)}</td><td><Tag value={p.status} /></td></tr>; })}</tbody></table>
    : <Empty>No plans yet. Make one to compare the optimised plan with the two simple rules.</Empty>}<Pager {...d} go={setPage} /></Sheet>}</Load>;
}

function MakePlan({ close, done }: { close: () => void; done: (id: number) => void }) {
  const user = useUser();
  const lines = useApi<any[]>("/planning/lines");
  const measured = useApi<any>("/planning/efficiency");
  const [setup, setSetup] = useState("90");
  const [efficiency, setEfficiency] = useState("");
  const [hard, setHard] = useState(false);
  const [limit, setLimit] = useState("10");
  const [downtime, setDowntime] = useState<{ line_code: string; starts_on: string; days: string }[]>([]);
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      const r = await api("/planning/schedules", {
        setup_minutes: Number(setup), efficiency: efficiency ? Number(efficiency) : null, hard_due_dates: hard, time_limit_s: Number(limit),
        downtime: downtime.map((d) => ({ ...d, days: Number(d.days) })),
      });
      done(r.id);
    } catch (err) { setError(err as ApiError); setBusy(false); }
  }
  const set = (k: number, patch: object) => setDowntime(downtime.map((d, i) => (i === k ? { ...d, ...patch } : d)));
  return (
    <Dialog title="Make a production plan" onClose={close} wide>
      <form onSubmit={submit}>
        <p className="mb-3">Plans every approved order from {date(user.today)}: cutting, sewing on one line, then finishing. Orders short of material start when their supplier order is due. Fridays are not worked.</p>
        <div className="grid grid-cols-2 gap-x-3 md:grid-cols-4">
          <Field label="Changeover per order (minutes)">{(p) => <input {...p} type="number" min={0} max={480} required className="input" value={setup} onChange={(e) => setSetup(e.target.value)} />}</Field>
          <Field label="Line efficiency" hint={measured.data ? `Blank: ${number(measured.data.efficiency, 3)}, measured over ${number(measured.data.line_hours)} line-hours` : undefined}>{(p) => <input {...p} type="number" min={0.21} max={1.2} step="0.01" className="input" value={efficiency} onChange={(e) => setEfficiency(e.target.value)} />}</Field>
          <Field label="Solver time limit (seconds)">{(p) => <input {...p} type="number" min={1} max={60} required className="input" value={limit} onChange={(e) => setLimit(e.target.value)} />}</Field>
          <label className="mt-6 flex items-center gap-2"><input type="checkbox" checked={hard} onChange={(e) => setHard(e.target.checked)} /> Due dates are hard limits</label>
        </div>
        <fieldset className="mt-2">
          <legend className="mb-1 font-medium">Line downtime</legend>
          <Load from={lines}>{(list) => <>
            {downtime.map((d, k) => <div key={k} className="grid grid-cols-[1fr_1fr_6rem_auto] items-end gap-2">
              <Field label="Line">{(p) => <select {...p} required className="input" value={d.line_code} onChange={(e) => set(k, { line_code: e.target.value })}><option value="">Choose</option>{list.map((l) => <option key={l.code} value={l.code}>{l.code}, {l.operators} operators</option>)}</select>}</Field>
              <Field label="From">{(p) => <input {...p} type="date" min={user.today} required className="input" value={d.starts_on} onChange={(e) => set(k, { starts_on: e.target.value })} />}</Field>
              <Field label="Working days">{(p) => <input {...p} type="number" min={1} max={30} required className="input" value={d.days} onChange={(e) => set(k, { days: e.target.value })} />}</Field>
              <button type="button" className="btn mb-3" onClick={() => setDowntime(downtime.filter((_, i) => i !== k))}>Remove</button>
            </div>)}
            <button type="button" className="btn" onClick={() => setDowntime([...downtime, { line_code: "", starts_on: user.today, days: "1" }])}>Add downtime</button>
          </>}</Load>
        </fieldset>
        {error && <Problem error={error} />}
        <div className="mt-4 flex justify-end gap-2"><button type="button" className="btn" onClick={close}>Back</button><button className="btn btn-main" disabled={busy}>{busy ? `Planning (up to ${limit} s)…` : "Make plan"}</button></div>
      </form>
    </Dialog>
  );
}

function Plan({ id, back }: { id: number; back: () => void }) {
  const user = useUser();
  const plan = useApi<any>(`/planning/schedules/${id}`);
  const [method, setMethod] = useState<string>();
  const [error, setError] = useState<ApiError>();
  async function release(p: any) {
    setError(undefined);
    try { await api(`/planning/schedules/${p.id}/release`, { version: p.version }); plan.reload(); } catch (err) { setError(err as ApiError); }
  }
  return <Load from={plan}>{(p) => {
    const shown = method ?? p.method;
    const result = p.results[shown];
    const infeasible = !["OPTIMAL", "FEASIBLE"].includes(p.results.CP_SAT.status);
    return <>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2"><button className="btn" onClick={back}>All plans</button><h2 className="text-lg font-semibold">{p.schedule_no}</h2><Tag value={p.status} />
          <span className="text-muted">from {date(p.starts_on)}, proposed: {label(p.method)}</span></div>
        <div className="flex flex-wrap items-center gap-2">
          {p.status === "PENDING" && p.approval_id && <Link className="link" to="/approvals">Waiting for approval</Link>}
          {p.status === "APPROVED" && user.permissions.includes("order.produce") && <button className="btn btn-main" onClick={() => release(p)}>Release plan</button>}
          {p.status === "RELEASED" && <span className="text-muted">Released by {p.released_by}, {dateTime(p.released_at)}</span>}
        </div>
      </div>
      {error && <Problem error={error} />}
      {infeasible && <p role="alert" className="mb-3 rounded border border-bad bg-bad-wash p-3 text-bad">The optimiser found no plan ({p.results.CP_SAT.status}){p.params.hard_due_dates ? ": the due dates cannot all be met. Make a plan without hard due dates to see the least lateness possible" : ""}. The earliest-due-date plan is proposed instead.</p>}
      <Sheet title="Methods compared" note={`Same orders, lines and calendar. Efficiency ${number(p.params.efficiency, 3)} (${p.params.efficiency_source}), changeover ${p.params.setup_minutes} min, ${p.inputs.day_minutes / 60} h days.`}>
        <table className="grid-table">
          <thead><tr><th>Method</th><th>Result</th><th className="num">Orders</th><th className="num">Late orders</th><th className="num">Total tardiness</th><th className="num">Worst lateness</th><th className="num">Makespan</th><th className="num">Line use</th><th className="num">Run time</th><th>Checks</th></tr></thead>
          <tbody>{METHODS.map(([k, name]) => { const r = p.results[k]; const m = r.metrics; return <tr key={k} aria-selected={shown === k}>
            <td><button className={`link ${shown === k ? "underline" : ""}`} onClick={() => setMethod(k)}>{name}</button>{p.method === k && <> <Tag value="Proposed" tone="info" /></>}</td>
            <td>{r.status === "OPTIMAL" ? "Optimal" : r.status === "FEASIBLE" ? (k === "CP_SAT" ? "Best found in the time limit" : "Rule-based") : r.status}</td>
            <td className="num">{m.orders}</td><td className="num">{m.late_orders}</td><td className="num">{days(m.total_tardiness_days)}</td><td className="num">{m.max_lateness_days === undefined ? "–" : days(m.max_lateness_days)}</td>
            <td className="num">{days(m.makespan_days)}</td><td className="num">{m.line_utilisation === null ? "–" : `${number(m.line_utilisation * 100, 1)} %`}</td><td className="num">{number(r.runtime_ms / 1000, 1)} s</td>
            <td>{r.violations.length ? <span className="text-bad">{r.violations.length} broken</span> : "None broken"}</td></tr>; })}</tbody>
        </table>
      </Sheet>
      {p.waiting.length > 0 && <Sheet title="Not planned" note="These orders are left out until the reason is resolved.">
        <table className="grid-table"><thead><tr><th>Order</th><th>Reason</th></tr></thead><tbody>{p.waiting.concat(result.unscheduled).map((w: any) => <tr key={w.order_no}><td>{w.order_no}</td><td>{w.reason}</td></tr>)}</tbody></table></Sheet>}
      <p className="mb-3 text-xs text-muted">Stage assumptions (not measured): cutting {p.params.cut_minutes_per_piece} min per piece on {p.params.cut_stations} tables; finishing {p.params.finish_minutes_per_piece} min per piece, teams of {p.params.finish_team} on {p.params.finish_stations} stations.</p>
      <Gantt result={result} lines={p.inputs.lines.map((l: any) => l.code)} downtime={p.inputs.downtime} startsOn={p.starts_on} dayMinutes={p.inputs.day_minutes} title={label(shown)} />
      <Sheet title={`Order schedule: ${label(shown)}`}>
        {result.assignments.length ? <table className="grid-table">
          <thead><tr><th>Order</th><th>Line</th><th>Material from</th><th>Starts</th><th>Finishes</th><th>Due</th><th className="num">Late by</th></tr></thead>
          <tbody>{[...result.assignments].sort((a: any, b: any) => a.cut_start - b.cut_start).map((a: any) => { const o = p.inputs.orders.find((x: any) => x.order_no === a.order_no); return <tr key={a.order_no}>
            <td className="font-medium">{a.order_no}<br /><span className="text-xs text-muted">{o?.pieces} pcs, {o?.category}</span></td><td>{a.line}</td><td className="text-xs">{o?.release_note}</td><td>{date(a.start_date)}</td><td>{date(a.finish_date)}</td><td>{date(o?.delivery_date)}</td>
            <td className="num">{a.late_days > 0 ? <span className="font-medium text-bad">{days(a.late_days)}</span> : "On time"}</td></tr>; })}</tbody></table> : <Empty>This method planned no orders.</Empty>}
      </Sheet>
    </>;
  }}</Load>;
}

/** Working days from `from` to `to`, skipping Fridays, as the planner counts them. */
function workingDays(from: string, to: string) {
  let n = 0;
  for (let d = new Date(`${from}T00:00:00Z`); d < new Date(`${to}T00:00:00Z`); d.setUTCDate(d.getUTCDate() + 1)) if (d.getUTCDay() !== 5) n += 1;
  return n;
}

/** Sewing time per line. Late orders carry a hatched fill and the word "late" in their label, not colour alone. */
function Gantt({ result, lines, downtime, startsOn, dayMinutes, title }: { result: any; lines: string[]; downtime: any[]; startsOn: string; dayMinutes: number; title: string }) {
  const rows = result.assignments as any[];
  if (!rows.length) return null;
  const down = downtime.map((d) => { const start = workingDays(startsOn, d.starts_on) * dayMinutes; return { line: d.line, start, end: start + d.days * dayMinutes }; });
  const end = Math.max(...rows.map((a) => a.sew_end), ...down.map((d) => d.end));
  const totalDays = Math.ceil(end / dayMinutes);
  const step = totalDays > 60 ? 10 : 5;
  const pct = (m: number) => `${(m / end) * 100}%`;
  return (
    <Sheet title={`Sewing lines: ${title}`} note="Working days from the plan's start. Hatched bars finish after their due date; grey blocks are downtime. The table below lists the same orders.">
      <div className="min-w-[720px] p-3" aria-hidden="true">
        <div className="relative ml-20 mb-1 h-4 text-xs text-muted">{Array.from({ length: Math.floor(totalDays / step) + 1 }, (_, k) => <span key={k} className="absolute -translate-x-1/2" style={{ left: pct(k * step * dayMinutes) }}>{k * step}</span>)}</div>
        {lines.map((code) => <div key={code} className="flex items-center gap-2 border-t border-line/60 py-1">
          <span className="w-18 shrink-0 text-xs font-medium">{code}</span>
          <div className="relative h-6 flex-1">{down.filter((d) => d.line === code).map((d, k) => <div key={`down-${k}`} title="Downtime" className="absolute top-0 flex h-6 items-center overflow-hidden rounded-sm border-2 border-surface bg-line px-1 text-[11px] whitespace-nowrap text-ink" style={{ left: pct(d.start), width: pct(d.end - d.start) }}>down</div>)}
            {rows.filter((a) => a.line === code).map((a) => { const late = a.late_days > 0; return (
            <div key={a.order_no} title={`${a.order_no}: sewing days ${number(a.sew_start / dayMinutes, 1)}–${number(a.sew_end / dayMinutes, 1)}${late ? `, late by ${number(a.late_days, 1)} d` : ", on time"}`}
              className={`absolute top-0 flex h-6 items-center overflow-hidden rounded-sm border-2 border-surface px-1 text-[11px] whitespace-nowrap text-white ${late ? "bg-bad" : "bg-primary"}`}
              style={{ left: pct(a.sew_start), width: pct(a.sew_end - a.sew_start), backgroundImage: late ? "repeating-linear-gradient(45deg, transparent 0 4px, rgba(255,255,255,.35) 4px 6px)" : undefined }}>
              {a.order_no}{late ? " late" : ""}</div>); })}</div>
        </div>)}
      </div>
    </Sheet>
  );
}

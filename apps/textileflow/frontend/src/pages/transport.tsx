import { Link } from "react-router";
import { useState } from "react";
import { useUser } from "@/components/shell";
import { Confirm, Empty, Heading, Load, Problem, Sheet, Tag } from "@/components/ui";
import { api, type ApiError, dateTime, number, useApi } from "@/lib/api";

const F = "/ft/api/v1";
const STATE_TONE: Record<string, "good" | "warn" | "bad" | "plain"> = { QUEUED: "warn", ASSIGNED: "plain", PICKUP: "plain", IN_TRANSIT: "plain", DELIVERED: "plain", COMPLETED: "good", CANCELLED: "plain" };
const VEHICLE_TONE: Record<string, "good" | "warn" | "bad" | "plain"> = { IDLE: "good", ON_TASK: "plain", CHARGING: "warn", OUT_OF_SERVICE: "bad" };
const STEP_LABEL: Record<string, string> = { PICKUP: "At pickup", IN_TRANSIT: "Loaded", DELIVERED: "At destination", COMPLETED: "Unloaded" };

/** Live transport tasks and the virtual fleet. Steps are reported by a person; no vehicle is driven from here. */
export function Transport() {
  const user = useUser();
  const can = user.floor.includes("floor.transport");
  const [show, setShow] = useState("open");
  const tasks = useApi<any[]>(`${F}/transport/tasks?state=${show}`);
  const fleet = useApi<any[]>(`${F}/transport/fleet`);
  const floor = useApi<any>(`${F}/floor`);
  const [error, setError] = useState<ApiError>();
  const [cancelling, setCancelling] = useState<any>();
  const reload = () => { tasks.reload(); fleet.reload(); };
  async function act(call: () => Promise<unknown>) {
    setError(undefined);
    try { await call(); } catch (err) { setError(err as ApiError); }
    reload();
  }
  return (
    <>
      <Heading title="Transport tasks" note="Trips between stations and the vehicles that make them. The vehicles are virtual: their position and charge change only when a step is reported here. Completing a task does not move a batch in the records; a reader at the destination does.">
        <Link className="btn" to="/floor">Floor</Link><Link className="btn" to="/floor/simulation">Transport simulation</Link>
      </Heading>
      {error && <div className="mb-4"><Problem error={error} /></div>}
      <Load from={fleet}>{(rows) => (
        <Sheet title="Virtual fleet" note="Charge falls by the aisle distance driven (a full charge drives 4,000 m, as in the simulation). A vehicle needs enough charge for the job and the trip to the charger, with 10% to spare.">
          <table className="grid-table">
            <thead><tr><th>Vehicle</th><th>State</th><th>At</th><th className="num">Charge</th><th>Note</th><th>Updated</th>{can && <th>Action</th>}</tr></thead>
            <tbody>{rows.map((v) => <tr key={v.code}>
              <td>{v.code}</td><td><Tag value={v.state} tone={VEHICLE_TONE[v.state]} /></td><td>{v.station}</td>
              <td className="num"><Charge pct={Number(v.battery_pct)} /></td><td>{v.note ?? ""}</td><td className="whitespace-nowrap">{dateTime(v.updated_at)}</td>
              {can && <td className="whitespace-nowrap">
                {v.state === "IDLE" && <button className="btn" onClick={() => act(() => api(`${F}/transport/fleet/${v.code}/state`, { to: "CHARGING", version: v.version }))}>Send to charge</button>}
                {v.state === "CHARGING" && <button className="btn" onClick={() => act(() => api(`${F}/transport/fleet/${v.code}/state`, { to: "IDLE", version: v.version }))}>Charged</button>}
              </td>}
            </tr>)}</tbody>
          </table>
        </Sheet>
      )}</Load>
      {can && floor.data && <NewTask stations={floor.data.stations} done={reload} />}
      <Sheet title="Task queue" action={
        <select aria-label="Show" className="input w-auto" value={show} onChange={(e) => setShow(e.target.value)}>
          <option value="open">Open</option><option value="completed">Completed</option><option value="cancelled">Cancelled</option><option value="all">All</option></select>}>
        <Load from={tasks}>{(rows) => rows.length ? (
          <table className="grid-table">
            <thead><tr><th className="num">Task</th><th>From</th><th>To</th><th>Batch</th><th>State</th><th>Vehicle</th><th>Due</th><th>Raised</th>{can && <th>Action</th>}</tr></thead>
            <tbody>{rows.map((t) => <tr key={t.id}>
              <td className="num">{t.id}</td><td>{t.origin}</td><td>{t.dest}</td><td>{t.batch ? <Link className="link" to={`/floor/batches/${t.batch}`}>{t.batch}</Link> : "–"}</td>
              <td><Tag value={t.state} tone={STATE_TONE[t.state]} />{t.late && <span className="ml-1"><Tag value="LATE" tone="bad" /></span>}</td>
              <td>{t.vehicle ? `${t.vehicle}${t.dispatch === "MANUAL" ? " (chosen)" : ""}` : "–"}</td>
              <td className="whitespace-nowrap">{dateTime(t.due_at)}</td><td className="whitespace-nowrap">{dateTime(t.created_at)} by {t.created_by}</td>
              {can && <td className="whitespace-nowrap">
                {t.state === "QUEUED" && <Dispatch task={t} fleet={fleet.data ?? []} act={act} />}
                {t.next && <button className="btn" onClick={() => act(() => api(`${F}/transport/tasks/${t.id}/step`, { to: t.next, version: t.version }))}>{STEP_LABEL[t.next]}</button>}
                {(t.state === "QUEUED" || t.state === "ASSIGNED") && <button className="btn ml-1" onClick={() => setCancelling(t)}>Cancel</button>}
              </td>}
            </tr>)}</tbody>
          </table>) : <Empty>No task here.</Empty>}</Load>
      </Sheet>
      {cancelling && <Confirm title={`Cancel task ${cancelling.id}`} label="Cancel task" bad reason="required" onClose={() => setCancelling(undefined)}
        run={(reason) => api(`${F}/transport/tasks/${cancelling.id}/cancel`, { reason, version: cancelling.version }).finally(reload)} />}
    </>
  );
}

function Charge({ pct }: { pct: number }) {
  return <span className="inline-flex items-center gap-2"><span aria-hidden className="inline-block h-2 w-16 overflow-hidden rounded bg-line"><span className="block h-full bg-primary" style={{ width: `${pct}%` }} /></span>{number(pct, 1)}%</span>;
}

function Dispatch({ task, fleet, act }: { task: any; fleet: any[]; act: (call: () => Promise<unknown>) => Promise<void> }) {
  const [vehicle, setVehicle] = useState("");
  return (
    <span className="inline-flex gap-1">
      <select aria-label={`Vehicle for task ${task.id}`} className="input w-auto" value={vehicle} onChange={(e) => setVehicle(e.target.value)}>
        <option value="">Nearest with charge</option>{fleet.filter((v) => v.state === "IDLE").map((v) => <option key={v.code} value={v.code}>{v.code} at {v.station}</option>)}</select>
      <button className="btn" onClick={() => act(() => api(`${F}/transport/tasks/${task.id}/assign`, { vehicle: vehicle || null, version: task.version }))}>Dispatch</button>
    </span>
  );
}

function NewTask({ stations, done }: { stations: any[]; done: () => void }) {
  const [error, setError] = useState<ApiError>();
  const places = stations.filter((s) => s.kind !== "CHARGING");
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const f = Object.fromEntries(new FormData(form)) as Record<string, string>;
    setError(undefined);
    try { await api(`${F}/transport/tasks`, { origin: f.origin, dest: f.dest, batch: f.batch || null, due_minutes: Number(f.due_minutes), note: f.note || null }); form.reset(); done(); } catch (err) { setError(err as ApiError); }
  }
  return (
    <Sheet title="Raise a task" note="A batch, if named, must be at the pickup station. A batch on hold may go only to inspection.">
      <form className="flex flex-wrap items-end gap-3 p-3.5" onSubmit={submit}>
        <label className="grid gap-1"><span>From</span><select name="origin" className="input w-auto">{places.map((s) => <option key={s.code} value={s.code}>{s.code}</option>)}</select></label>
        <label className="grid gap-1"><span>To</span><select name="dest" className="input w-auto" defaultValue={places[1]?.code}>{places.map((s) => <option key={s.code} value={s.code}>{s.code}</option>)}</select></label>
        <label className="grid gap-1"><span>Batch (optional)</span><input name="batch" className="input w-36" maxLength={40} placeholder="ROLL-24001" /></label>
        <label className="grid gap-1"><span>Due in (minutes)</span><input name="due_minutes" type="number" min={1} max={1440} defaultValue={15} required className="input w-24" /></label>
        <label className="grid gap-1"><span>Note</span><input name="note" className="input w-56" maxLength={500} /></label>
        <button className="btn btn-main">Raise task</button>
      </form>
      {error && <div className="px-3.5 pb-3.5"><Problem error={error} /></div>}
    </Sheet>
  );
}


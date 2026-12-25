import { type FormEvent, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { unavailable } from "@/components/figures";
import { useUser } from "@/components/shell";
import { Empty, Field, Heading, Load, Problem, Sheet, Tag } from "@/components/ui";
import { api, type ApiError, dateTime, number, useApi, words } from "@/lib/api";

const NAMES: Record<string, string> = { textileflow: "TextileFlow", factorytrack: "FactoryTrack", visionqc: "VisionQC" };
const SEVERITY_TONE: Record<string, "bad" | "warn" | "info"> = { critical: "bad", serious: "bad", warning: "warn", info: "info" };

/** Which applications could not be read. A missing source is named, never shown as "nothing happened". */
function Sources({ sources }: { sources: Record<string, { ok: boolean; error: string | null }> }) {
  const down = Object.entries(sources).filter(([, s]) => !s.ok);
  if (!down.length) return null;
  return (
    <div role="status" className="mb-4 rounded border border-warn/40 bg-warn-wash p-3 text-warn">
      <p className="font-medium">Not everything could be read, so this view is incomplete.</p>
      <ul className="mt-1 list-disc pl-5">{down.map(([app, s]) => <li key={app}>{NAMES[app] ?? app}: {s.error}</li>)}</ul>
    </div>
  );
}

// --- alerts --------------------------------------------------------------------------------------------------

export function Alerts() {
  const [show, setShow] = useState("open");
  const view = useApi<any>("/control/alerts");
  return (
    <>
      <Heading title="Alerts" note="Read now from TextileFlow, FactoryTrack and VisionQC. Acknowledging or resolving an alert records who did it; it does not change the record the alert is about.">
        <select aria-label="Show" className="input w-auto" value={show} onChange={(e) => setShow(e.target.value)}>
          <option value="open">Not resolved</option><option value="all">All</option>
        </select>
      </Heading>
      <Load from={view}>{(v) => {
        const shown = v.alerts.filter((a: any) => show === "all" || a.state !== "RESOLVED");
        return (
          <>
            <Sources sources={v.sources} />
            <Sheet title={`${shown.length} ${shown.length === 1 ? "alert" : "alerts"}`} note={`Read ${dateTime(v.as_of)}. Most severe first.`}>
              {shown.length ? <ul className="divide-y divide-line">{shown.map((a: any) => <Alert key={a.key} a={a} can={v.can_acknowledge} reload={view.reload} />)}</ul>
                : <Empty>{show === "open" ? "No open alert in the applications that could be read." : "No alert."}</Empty>}
            </Sheet>
          </>
        );
      }}</Load>
    </>
  );
}

function Alert({ a, can, reload }: { a: any; can: boolean; reload: () => void }) {
  const [resolving, setResolving] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState<ApiError>();
  const mark = (state: string) => api("/control/alerts/state", { key: a.key, state, note }).then(() => { setResolving(false); setNote(""); setError(undefined); reload(); }, setError);
  const submit = (e: FormEvent) => { e.preventDefault(); mark("RESOLVED"); };
  return (
    <li className="grid gap-2 p-3.5 md:grid-cols-[7rem_1fr_auto]" aria-label={`${a.severity} alert: ${a.text}`}>
      <div className="flex flex-wrap content-start items-start gap-1"><Tag value={a.severity} tone={SEVERITY_TONE[a.severity]} />{a.state !== "OPEN" && <Tag value={a.state} tone={a.state === "RESOLVED" ? "good" : "plain"} />}</div>
      <div className="min-w-0">
        <p><Link className="link" to={a.link}>{a.text}</Link></p>
        <p className="text-xs text-muted">{NAMES[a.source]} · {a.entity} · {dateTime(a.at)}</p>
        {a.state !== "OPEN" && <p className="mt-1 text-xs text-muted">{words(a.state)} by {a.by ?? "someone"} {a.state_at ? dateTime(a.state_at) : ""}{a.note ? `: ${a.note}` : ""}</p>}
        {error && <div className="mt-2"><Problem error={error} /></div>}
        {resolving && <form className="mt-2 grid gap-2 sm:max-w-lg" onSubmit={submit}>
          <Field label="How was it resolved?" hint="At least a few words, kept with the alert.">{(p) => <textarea {...p} className="input" rows={2} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
          <div className="flex gap-2"><button className="btn btn-main" type="submit">Mark resolved</button><button className="btn" type="button" onClick={() => setResolving(false)}>Cancel</button></div>
        </form>}
      </div>
      {can && a.state !== "RESOLVED" && !resolving && <div className="flex flex-wrap gap-2 md:justify-end">
        {a.state === "OPEN" && <button className="btn" onClick={() => mark("ACKNOWLEDGED")}>Acknowledge</button>}
        <button className="btn" onClick={() => setResolving(true)}>Resolve…</button>
      </div>}
    </li>
  );
}

// --- health --------------------------------------------------------------------------------------------------

const STATE_TONE: Record<string, "good" | "bad" | "warn" | "plain"> = { READY: "good", ONLINE: "good", NOT_READY: "bad", UNREACHABLE: "bad", OFFLINE: "warn", NEVER_SEEN: "plain", UNKNOWN: "plain" };

export function Health() {
  const user = useUser();
  const view = useApi<any>("/control/health");
  const floor = useApi<any>(user.floor.includes("floor.read") ? "/ft/api/v1/floor" : null);
  const stations = useApi<any[]>(user.quality.includes("quality.read") ? "/vqc/api/v1/stations" : null);
  const devices = [
    ...(floor.data?.devices ?? []).map((d: any) => ({ app: "FactoryTrack", code: d.code, kind: d.kind, where: d.station, seen: d.last_seen_at, health: d.health })),
    ...(stations.data ?? []).flatMap((s: any) => s.devices.filter((d: any) => d.kind !== "UPLOAD").map((d: any) => ({ app: "VisionQC", code: d.code, kind: d.kind, where: s.code, seen: d.last_seen_at, health: d.health }))),
  ];
  return (
    <>
      <Heading title="Health" note="Checked when this page loads. A service or device that cannot be checked is shown as unknown, never as working." />
      <Load from={view}>{(v) => (
        <Sheet title="Services" note={`Checked ${dateTime(v.checked_at)}`}>
          <table className="grid-table">
            <thead><tr><th>Application</th><th>State</th><th>Detail</th><th className="num">Answer time</th></tr></thead>
            <tbody>{v.services.map((s: any) => (
              <tr key={s.application}><td>{NAMES[s.application]}</td><td><Tag value={s.status} tone={STATE_TONE[s.status] ?? "plain"} /></td><td>{s.detail}</td><td className="num">{s.ms === null ? "–" : `${number(s.ms)} ms`}</td></tr>))}</tbody>
          </table>
        </Sheet>
      )}</Load>
      <Sheet title="Event delivery" note="Waiting and set-aside events per application" action={user.permissions.includes("integration.read") ? <Link className="link" to="/delivery">Details</Link> : undefined}>
        <DeliveryRow />
      </Sheet>
      <Sheet title="Readers and stations" note="Label readers on the floor and inspection stations. Upload points are not devices and are not listed.">
        {floor.error && <p className="px-3.5 pt-3 text-muted">FactoryTrack: {unavailable("FactoryTrack", floor.error)} Their readers are unknown.</p>}
        {stations.error && <p className="px-3.5 pt-3 text-muted">VisionQC: {unavailable("VisionQC", stations.error)} Their stations are unknown.</p>}
        {devices.length ? <table className="grid-table">
          <thead><tr><th>Application</th><th>Device</th><th>Kind</th><th>Where</th><th>State</th><th>Last report</th></tr></thead>
          <tbody>{devices.map((d) => <tr key={`${d.app}-${d.code}`}><td>{d.app}</td><td>{d.code}</td><td>{words(d.kind).replace(/^Rfid/, "RFID").replace(/^Qr/, "QR")}</td><td>{d.where}</td><td><Tag value={d.health} tone={STATE_TONE[d.health] ?? "plain"} /></td><td>{d.seen ? dateTime(d.seen) : "Never"}</td></tr>)}</tbody>
        </table> : !floor.loading && !stations.loading && <Empty>No device could be read.</Empty>}
      </Sheet>
    </>
  );
}

const DELIVERY = [
  { name: "TextileFlow", path: "/integration/delivery", rights: (u: any) => u.permissions as string[] },
  { name: "FactoryTrack", path: "/ft/api/v1/integration/delivery", rights: (u: any) => u.floor as string[] },
  { name: "VisionQC", path: "/vqc/api/v1/integration/delivery", rights: (u: any) => u.quality as string[] },
];

function DeliveryRow() {
  const user = useUser();
  return (
    <table className="grid-table">
      <thead><tr><th>Application</th><th className="num">Waiting</th><th className="num">Being retried</th><th className="num">Set aside</th></tr></thead>
      <tbody>{DELIVERY.map((d) => <DeliveryCells key={d.name} d={d} permitted={d.rights(user).includes("integration.read")} />)}</tbody>
    </table>
  );
}

function DeliveryCells({ d, permitted }: { d: (typeof DELIVERY)[number]; permitted: boolean }) {
  const view = useApi<any>(permitted ? d.path : null);
  if (!permitted || view.error) {
    const why = !permitted ? "Not permitted for your role" : unavailable(d.name, view.error!);
    return <tr><td>{d.name}</td><td colSpan={3} className="text-muted">Unknown. {why}</td></tr>;
  }
  const m = view.data?.metrics;
  return <tr><td>{d.name}</td><td className="num">{m ? number(m.pending) : "…"}</td><td className="num">{m ? number(m.failing) : "…"}</td><td className={`num ${m?.dead ? "font-medium text-bad" : ""}`}>{m ? number(m.dead) : "…"}</td></tr>;
}

// --- timeline ------------------------------------------------------------------------------------------------

export function Timeline() {
  const [params, setParams] = useSearchParams();
  const order = params.get("order") ?? "";
  const batch = params.get("batch") ?? "";
  const [kind, setKind] = useState(batch ? "batch" : "order");
  const [value, setValue] = useState(order || batch);
  const view = useApi<any>(order || batch ? `/control/timeline?${new URLSearchParams(order ? { order } : { batch })}` : null);
  const submit = (e: FormEvent) => { e.preventDefault(); if (value.trim()) setParams({ [kind]: value.trim() }); };
  return (
    <>
      <Heading title="Timeline" note="What happened to an order or a batch in each application, oldest first. Each line links to the record in the application that owns it." />
      <form className="sheet mb-4 flex flex-wrap items-end gap-3 p-3.5" onSubmit={submit}>
        <Field label="Look up">{(p) => <select {...p} className="input w-auto" value={kind} onChange={(e) => setKind(e.target.value)}><option value="order">Order number</option><option value="batch">Batch code</option></select>}</Field>
        <Field label={kind === "order" ? "Order number" : "Batch code"}>{(p) => <input {...p} className="input w-56" value={value} onChange={(e) => setValue(e.target.value)} placeholder={kind === "order" ? "PO-1001" : "ROLL-24001"} />}</Field>
        <button className="btn btn-main" type="submit">Show timeline</button>
      </form>
      {!order && !batch ? <Sheet><Empty>Enter an order number or a batch code.</Empty></Sheet> : <Load from={view}>{(v) => (
        <>
          <Sources sources={v.sources} />
          {v.batches && v.batches.length > 0 && <p className="mb-3 text-muted">Batches: {v.batches.map((b: any, i: number) => <span key={b.code}>{i ? ", " : ""}<Link className="link" to={`/floor/batches/${encodeURIComponent(b.code)}`}>{b.code}</Link> ({words(b.status)})</span>)}</p>}
          <Sheet title={order ? `Order ${order}` : `Batch ${batch}`} note={`${v.events.length} ${v.events.length === 1 ? "event" : "events"}`} action={v.subject.order_id ? <Link className="link" to={`/orders/${v.subject.order_id}`}>Open the order</Link> : undefined}>
            {v.events.length ? <ol className="divide-y divide-line">{v.events.map((e: any, i: number) => (
              <li key={i} className="grid gap-1 px-3.5 py-2.5 sm:grid-cols-[12rem_7rem_1fr]">
                <time className="text-muted tabular-nums" dateTime={e.at}>{dateTime(e.at)}</time>
                <span className="text-xs font-medium text-muted">{NAMES[e.source] ?? e.source}</span>
                <span>{e.link ? <Link className="link" to={e.link}>{e.text}</Link> : e.text}</span>
              </li>))}</ol> : <Empty>Nothing recorded yet in the applications that could be read.</Empty>}
          </Sheet>
        </>
      )}</Load>}
    </>
  );
}

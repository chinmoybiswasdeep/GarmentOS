import { Link } from "react-router";
import { useUser } from "@/components/shell";
import { ApiError, dateTime, number, useApi } from "@/lib/api";

/** One key figure with its definition. A figure with no value says so; it is never shown as zero. */
export function Figure({ m, source }: { m: any; source?: string }) {
  return (
    <li className="flex flex-col bg-surface p-3.5">
      <Link to={m.drilldown} className="group block">
        <span className="text-muted group-hover:underline">{m.label}</span>
        <span className="mt-0.5 block text-2xl font-semibold tabular-nums">{m.value === null || m.value === undefined ? "No data" : m.unit === "percent" ? `${number(m.value, 1)}%` : number(m.value)}</span>
        <span className="text-xs text-muted">{m.detail ?? m.time_range}</span>
      </Link>
      <details className="mt-auto pt-2 text-xs text-muted">
        <summary className="cursor-pointer">Definition</summary>
        <p className="mt-1">{m.definition}</p>
        <p className="mt-1"><b className="font-medium">Calculation:</b> {m.calculation}</p>
        <p className="mt-1"><b className="font-medium">Source:</b> {m.source}{source ? ` (${source})` : ""}</p>
        <p className="mt-1"><b className="font-medium">Period:</b> {m.time_range}</p>
      </details>
    </li>
  );
}

const SERVICES = [
  { key: "factorytrack", name: "FactoryTrack", what: "Floor and transport", path: "/ft/api/v1/kpis", read: "floor.read", rights: (u: any) => u.floor as string[] },
  { key: "visionqc", name: "VisionQC", what: "Fabric inspection", path: "/vqc/api/v1/kpis", read: "quality.read", rights: (u: any) => u.quality as string[] },
];

/** Figures that the other applications compute from their own records, read as the signed-in person. */
export function ServiceFigures() {
  const user = useUser();
  return (
    <div className="mb-4 grid gap-4 lg:grid-cols-2">
      {SERVICES.map((s) => <Service key={s.key} s={s} permitted={s.rights(user).includes(s.read)} />)}
    </div>
  );
}

function Service({ s, permitted }: { s: (typeof SERVICES)[number]; permitted: boolean }) {
  const view = useApi<any>(permitted ? s.path : null);
  const head = (note: string) => (
    <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-line px-3 py-2.5">
      <h2 className="font-semibold">{s.what} <span className="font-normal text-muted">from {s.name}</span></h2><p className="text-xs text-muted">{note}</p>
    </div>
  );
  if (!permitted) return <section className="sheet" aria-label={s.name}>{head("")}<p className="p-3.5 text-muted">Not available: {s.name} is not running, or your role cannot read it.</p></section>;
  if (view.error) return <section className="sheet" aria-label={s.name}>{head("")}<p className="p-3.5 text-muted">{unavailable(s.name, view.error)}</p></section>;
  if (!view.data) return <section className="sheet" aria-label={s.name}>{head("")}<p role="status" className="p-3.5 text-muted">Loading…</p></section>;
  return (
    <section className="sheet" aria-label={s.name}>
      {head(`${view.data.mode}. Read ${dateTime(view.data.as_of)}`)}
      <ul className="grid grid-cols-2 gap-px bg-line [&>li:last-child:nth-child(odd)]:col-span-2">{view.data.metrics.map((m: any) => <Figure key={m.key} m={m} source={s.name} />)}</ul>
    </section>
  );
}

export const unavailable = (name: string, e: ApiError) =>
  e.status === 403 ? `Not permitted: your role cannot read these figures in ${name}.` : e.status === 0 || e.status >= 500 ? `Unavailable: ${name} did not answer, so these figures are not shown.` : e.message;

/** A CSV download of what the person may already read. The server limits rows and neutralises formulas. */
const EXPORT_NEEDS: Record<string, string> = { "invoice-matches": "finance.read", audit: "audit.read" };
export function ExportLink({ kind, children = "Download CSV" }: { kind: string; children?: string }) {
  const user = useUser();
  const need = EXPORT_NEEDS[kind];
  if (need && !user.permissions.includes(need)) return null;
  return <a className="btn" href={`/api/v1/exports/${kind}`} download={`${kind}.csv`}>{children}</a>;
}

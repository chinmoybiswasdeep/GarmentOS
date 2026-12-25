import { Link } from "react-router";
import { useState } from "react";
import { Decision } from "@/components/decision";
import { unavailable } from "@/components/figures";
import { useUser } from "@/components/shell";
import { Empty, Heading, Load, Pager, Problem, Sheet, Tag } from "@/components/ui";
import { api, type ApiError, dateTime, number, type Paged, useApi, words } from "@/lib/api";

const LINKS: Record<string, (id: number) => string> = { sales_order: (id) => `/orders/${id}`, document: (id) => `/documents/${id}`, quarantine_disposition: () => "/inventory?view=dispositions", purchase_requisition: () => "/procurement?view=requisitions", production_schedule: (id) => `/planning?plan=${id}` };

export default function Approvals() {
  const [status, setStatus] = useState("PENDING");
  const [page, setPage] = useState(1);
  const approvals = useApi<Paged<any>>(`/approvals?page=${page}${status ? `&status=${status}` : ""}`);
  return (
    <>
      <Heading title="Approvals" note="Each request covers one version of one record. The person who asked cannot decide it.">
        <select aria-label="Status" className="input w-auto" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
          <option value="PENDING">Waiting</option><option value="">All</option>{["APPROVED", "REJECTED", "CHANGES_REQUESTED", "STALE"].map((s) => <option key={s} value={s}>{words(s)}</option>)}</select>
      </Heading>
      {status === "PENDING" && <Elsewhere />}
      <Load from={approvals}>{(d) => (
        <>{d.items.length ? d.items.map((a) => <Request key={a.id} a={a} reload={approvals.reload} />) : <Sheet><Empty>{status === "PENDING" ? "Nothing is waiting for a decision." : "No request has this status."}</Empty></Sheet>}
          {d.total > d.size && <Pager {...d} go={setPage} />}</>
      )}</Load>
    </>
  );
}

function Request({ a, reload }: { a: any; reload: () => void }) {
  const [comment, setComment] = useState("");
  const [error, setError] = useState<ApiError>();
  const run = (path: string, body: object) => api(`/approvals/${a.id}/${path}`, body).then(() => { setComment(""); setError(undefined); reload(); }, setError);
  return (
    <Sheet><article className="p-3.5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h2 className="font-semibold">{a.title}</h2>
          <p className="mt-0.5 text-muted"><Tag value={a.status} /> <span className="ml-1">Asked by {a.requested_by}, {dateTime(a.created_at)}. Version {a.entity_version}.</span></p>
          {a.assigned_to && <p className="text-muted">Assigned to {a.assigned_to}</p>}
          {LINKS[a.entity_type] && <Link className="link" to={LINKS[a.entity_type](a.entity_id)}>Review the record</Link>}</div>
        {a.can_decide ? <div className="flex flex-wrap gap-2"><Decision approvalId={a.id} version={a.entity_version} done={reload} /></div> : a.blocked_reason && <p className="max-w-60 text-muted">{a.blocked_reason}</p>}
      </div>
      <details className="mt-2"><summary className="cursor-pointer text-muted">History and comments ({a.events.length})</summary>
        <ol className="mt-2 space-y-1">{a.events.map((e: any, i: number) => <li key={i}><b className="font-medium">{words(e.action)}</b> by {e.who}, {dateTime(e.at)}{e.comment && <>: {e.comment}</>}</li>)}</ol>
        <form className="mt-2 flex max-w-xl gap-2" onSubmit={(e) => { e.preventDefault(); run("comments", { comment }); }}><input aria-label="Comment" required className="input" value={comment} onChange={(e) => setComment(e.target.value)} /><button className="btn">Add comment</button></form>
        {a.can_decide && a.reviewers.length > 1 && <label className="mt-2 flex items-center gap-2">Assign to <select className="input w-auto" value="" onChange={(e) => run("assignment", { user_id: Number(e.target.value) })}><option value="">Choose a reviewer</option>{a.reviewers.map((r: any) => <option key={r.id} value={r.id}>{r.name}</option>)}</select></label>}
      </details>
      {error && <div className="mt-2"><Problem error={error} /></div>}
    </article></Sheet>
  );
}

/** Decisions that wait in the other applications. They are made there, by the people those applications allow. */
function Elsewhere() {
  const user = useUser();
  const quality = useApi<any>(user.quality.includes("quality.read") ? "/vqc/api/v1/kpis" : null);
  const floor = useApi<any>(user.floor.includes("floor.read") ? "/ft/api/v1/kpis" : null);
  const row = (name: string, view: typeof quality, key: string, what: string, to: string, permitted: boolean) => {
    const m = view.data?.metrics.find((x: any) => x.key === key);
    return (
      <li className="flex flex-wrap items-baseline justify-between gap-2 px-3.5 py-2.5">
        <span>{what} <span className="text-muted">in {name}</span></span>
        {!permitted ? <span className="text-muted">Not available to your role</span>
          : view.error ? <span className="text-muted">{unavailable(name, view.error)}</span>
          : !m ? <span className="text-muted">Loading…</span>
          : <Link className="link font-medium" to={to}>{number(m.value)} waiting</Link>}
      </li>
    );
  };
  return (
    <Sheet title="Waiting in other services" note="Decided in the application that owns the record">
      <ul className="divide-y divide-line">
        {row("VisionQC", quality, "qc_waiting", "Inspections that need a person's decision", "/quality", user.quality.includes("quality.read"))}
        {row("FactoryTrack", floor, "batches_on_hold", "Batches on hold that a person may release", "/floor", user.floor.includes("floor.read"))}
      </ul>
    </Sheet>
  );
}

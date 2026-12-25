import { Link, useParams } from "react-router";
import { useState } from "react";
import { useUser } from "@/components/shell";
import { Empty, Field, Heading, Load, Pager, Problem, Sheet, Tag } from "@/components/ui";
import { api, type ApiError, dateTime, number, type Paged, useApi, words } from "@/lib/api";

const KINDS: Record<string, string> = { tool: "Read records", retrieve: "Search handbook", llm: "Model call", check: "Check" };
const WORKFLOWS: Record<string, string> = { document_answer: "Handbook answer", invoice_dispute_draft: "Invoice dispute draft" };

/** Every call to the model is recorded as a run with its steps. Others see only their own runs; auditors see all. */
export function AiRuns() {
  const user = useUser();
  const [workflow, setWorkflow] = useState("");
  const [page, setPage] = useState(1);
  const runs = useApi<Paged<any>>(`/ai/runs?page=${page}&workflow=${workflow}`);
  const status = useApi<any>("/ai/status");
  return (
    <>
      <Heading title="AI runs" note={user.permissions.includes("audit.read") ? "Every model run in this factory, with its steps." : "Your own model runs, with their steps."}>
        <select aria-label="Workflow" className="input w-auto" value={workflow} onChange={(e) => { setWorkflow(e.target.value); setPage(1); }}>
          <option value="">Any workflow</option>{Object.entries(WORKFLOWS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
      </Heading>
      <Load from={status}>{(s) => <p className="mb-3 text-muted">{s.mode === "FULL_AI" ? <>Model <code>{s.model}</code> at {s.provider}, on this machine.</> : <>Model runs are off in {words(s.mode)} mode. Earlier runs stay listed.</>}</p>}</Load>
      <Load from={runs}>{(d) => (
        <Sheet>
          {d.items.length ? <table className="grid-table">
            <thead><tr><th>Run</th><th>Workflow</th><th>Status</th><th>Subject</th><th>Asked by</th><th>Started</th><th className="num">Time</th><th className="num">Tokens</th></tr></thead>
            <tbody>{d.items.map((r) => <tr key={r.id}>
              <td><Link className="link" to={`/ai/${r.id}`}>{r.id}</Link></td><td>{WORKFLOWS[r.workflow] ?? r.workflow}</td><td><Tag value={r.status} /></td>
              <td className="max-w-80 truncate" title={r.question ?? undefined}>{r.question ?? (r.subject ? words(r.subject) : "")}</td><td>{r.user}</td>
              <td className="whitespace-nowrap">{dateTime(r.started_at)}</td><td className="num">{r.latency_ms === null ? "" : `${number(r.latency_ms / 1000, 1)} s`}</td><td className="num">{number(r.tokens)}</td></tr>)}</tbody>
          </table> : <Empty>No model run yet.</Empty>}
          <Pager {...d} go={setPage} />
        </Sheet>
      )}</Load>
    </>
  );
}

function Json({ value }: { value: unknown }) {
  return <pre className="max-h-72 overflow-auto rounded bg-surface-muted p-2 text-xs whitespace-pre-wrap">{JSON.stringify(value, null, 2)}</pre>;
}

export function AiRun() {
  const id = Number(useParams().id);
  const run = useApi<any>(`/ai/runs/${id}`);
  return (
    <Load from={run}>{(r) => (
      <>
        <Heading title={`${WORKFLOWS[r.workflow] ?? r.workflow}, run ${r.id}`} note={<><Tag value={r.status} /> Workflow version {r.workflow_version}, model <code>{r.model}</code>. Started {dateTime(r.started_at)}{r.latency_ms !== null && `, took ${number(r.latency_ms / 1000, 1)} s`}, {number(r.prompt_tokens + r.completion_tokens)} tokens.</>}>
          <Link className="btn" to="/ai">All runs</Link>
        </Heading>
        {r.error && <p role="alert" className="mb-4 rounded border border-bad/40 bg-bad-wash p-3 text-bad">{r.error}</p>}
        {r.workflow === "invoice_dispute_draft" && <Dispute r={r} reload={run.reload} />}
        {r.workflow === "document_answer" && <Sheet title="Question and answer"><div className="space-y-2 p-3.5">
          <p className="font-medium">{r.input.question}</p>
          {r.output?.answer ? <p className="whitespace-pre-line">{r.output.answer}</p> : <p className="text-muted">No answer was given.</p>}
          {r.output?.citations?.length > 0 && <p className="text-muted">Cited: {r.output.citations.map((c: any) => `[${c.anchor}] ${c.heading}`).join("; ")}</p>}
        </div></Sheet>}
        <Sheet title="Steps" note="What each step was given and what it returned. Secrets are removed before a step is stored.">
          <ol className="divide-y divide-line">{r.steps.map((s: any) => (
            <li key={s.position} className="p-3.5">
              <p><span className="font-medium">{s.position}. {KINDS[s.kind] ?? words(s.kind)}</span> <code className="text-xs text-muted">{s.name}</code><span className="text-muted">{s.latency_ms !== null && `, ${number(s.latency_ms)} ms`}{s.tokens > 0 && `, ${number(s.tokens)} tokens`}</span></p>
              {s.error && <p className="text-bad">{s.error}</p>}
              <details className="mt-1"><summary className="cursor-pointer text-muted">Input and output</summary>
                <div className="mt-2 grid gap-2 lg:grid-cols-2"><div><p className="text-xs text-muted">Input</p><Json value={s.input} /></div><div><p className="text-xs text-muted">Output</p><Json value={s.output} /></div></div>
              </details>
            </li>))}</ol>
        </Sheet>
      </>
    )}</Load>
  );
}

function Dispute({ r, reload }: { r: any; reload: () => void }) {
  const out = r.output ?? {};
  const [comment, setComment] = useState("");
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState(false);
  async function decide(decision: "approve" | "reject") {
    setBusy(true);
    try { await api(`/ai/runs/${r.id}/decision`, { decision, comment, payload_sha256: out.payload_sha256 }); setError(undefined); reload(); } catch (e) { setError(e as ApiError); }
    setBusy(false);
  }
  const draft = out.reviewer_note ? out : out.rejected_draft;
  return (
    <Sheet title={out.reviewer_note ? "Draft for approval" : "Draft"} note="Nothing here is sent to the supplier. Approving records the invoice as disputed.">
      <div className="space-y-3 p-3.5">
        {out.invoice_no && <p>Invoice <Link className="link" to={`/finance?q=${encodeURIComponent(out.invoice_no)}&review=`}>{out.invoice_no}</Link> on purchase order {out.purchase_order}. Issues: {out.issues.map(words).join(", ")}.</p>}
        {out.problems && <div><p className="font-medium text-bad">The draft failed these checks, so it cannot be approved:</p><ul className="list-disc pl-5">{out.problems.map((p: string) => <li key={p}>{p}</li>)}</ul></div>}
        {draft && <>
          <section><h3 className="font-semibold">Note for the reviewer</h3><p className="whitespace-pre-line">{draft.reviewer_note}</p></section>
          <section><h3 className="font-semibold">Letter to the supplier (not sent)</h3><p className="rounded border border-line p-3 whitespace-pre-line">{draft.supplier_letter}</p></section>
        </>}
        {out.citations?.length > 0 && <p className="text-muted">Policy cited: {out.citations.map((c: any) => `[${c.anchor}] ${c.heading} (${c.document}, version ${c.version})`).join("; ")}</p>}
        {out.payload_sha256 && <p className="text-xs text-muted">Draft fingerprint {out.payload_sha256.slice(0, 16)}…; a decision applies to this exact text only.</p>}
        {r.decided_at && <p><Tag value={r.status} /> {dateTime(r.decided_at)}: {r.decision_comment}</p>}
        {r.can_decide && <form className="border-t border-line pt-3" onSubmit={(e) => e.preventDefault()}>
          <Field label="Reason" hint="Recorded in the audit trail with the draft's fingerprint.">
            {(p) => <textarea {...p} className="input" rows={2} required minLength={5} value={comment} onChange={(e) => setComment(e.target.value)} />}
          </Field>
          {error && <div className="mt-2"><Problem error={error} /></div>}
          <div className="mt-3 flex justify-end gap-2">
            <button type="button" className="btn" disabled={busy || comment.trim().length < 5} onClick={() => decide("reject")}>Reject draft</button>
            <button type="button" className="btn btn-main" disabled={busy || comment.trim().length < 5} onClick={() => decide("approve")}>Approve and record dispute</button>
          </div>
        </form>}
        {r.status === "AWAITING_APPROVAL" && !r.can_decide && <p className="text-muted">Waiting for someone with finance rights, other than the person who asked for it, to approve or reject it.</p>}
      </div>
    </Sheet>
  );
}

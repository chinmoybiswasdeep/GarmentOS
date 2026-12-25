import { ExportLink } from "@/components/figures";
import { Link, useNavigate, useSearchParams } from "react-router";
import { Suspense, useEffect, useState } from "react";
import { useUser } from "@/components/shell";
import { Dialog, Empty, Field, Heading, Load, Loading, Pager, Problem, Sheet, Tag, useSettled } from "@/components/ui";
import { api, type ApiError, date, dateTime, money, number, type Paged, useApi, words } from "@/lib/api";

const ISSUES = ["DUPLICATE_INVOICE", "PRICE_ABOVE_ORDER", "QUANTITY_OVER_RECEIPT", "QUANTITY_OVER_ORDER", "UNSUPPORTED_CHARGE", "MISSING_RECEIPT", "TOTAL_MISMATCH", "CURRENCY_MISMATCH"];
const REVIEW: Record<string, "good" | "bad" | "warn"> = { ACCEPTED: "good", DISPUTED: "bad" };

function Matching() {
  const user = useUser();
  const navigate = useNavigate();
  const params = useSearchParams()[0];
  const [search, setSearch] = useState(params.get("q") ?? "");
  const settled = useSettled(search);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<ApiError>();
  const [open, setOpen] = useState<number | null>(null);
  const view = new URLSearchParams(params);
  if (!view.has("review") && !view.has("status")) view.set("review", "OPEN");
  function set(changes: Record<string, string>) {
    const next = new URLSearchParams(view);
    for (const [k, v] of Object.entries({ page: "", ...changes })) v || k === "review" ? next.set(k, v) : next.delete(k);
    navigate(`/finance?${next}`, { replace: true, preventScrollReset: true });
  }
  useEffect(() => { if (settled !== (params.get("q") ?? "")) set({ q: settled }); }, [settled]);
  const summary = useApi<any>("/finance/matching/summary");
  const matches = useApi<Paged<any>>(`/finance/matches?${view}`);
  const reload = () => { summary.reload(); matches.reload(); };
  async function run() {
    setRunning(true);
    try { await api("/finance/matching/run", {}); setError(undefined); reload(); } catch (e) { setError(e as ApiError); }
    setRunning(false);
  }
  return (
    <>
      <Heading title="Invoice matching" note="Each supplier invoice is checked against its purchase order and the goods received. Nothing is paid or sent to a supplier from here.">
        <ExportLink kind="invoice-matches">Download matches (CSV)</ExportLink>
        {user.permissions.includes("finance.write") && <button className="btn btn-main" disabled={running} onClick={run}>{running ? "Checking…" : "Run matching"}</button>}
      </Heading>
      {error && <div className="mb-3"><Problem error={error} /></div>}
      <Load from={summary}>{(s) => s.checked ? (
        <dl className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
          {[["Invoices checked", number(s.checked)], ["Matched", number(s.matched)], ["Discrepancies", number(s.discrepancies)], ["Awaiting review", number(s.awaiting_review)], ["Accepted / disputed", `${number(s.accepted)} / ${number(s.disputed)}`],
            ["Open amount at risk", Object.entries(s.open_amount_at_risk).map(([c, v]) => money(v, c)).join(", ") || "None"]].map(([k, v]) => (
            <div key={k} className="sheet px-3 py-2"><dt className="text-xs text-muted">{k}</dt><dd className="font-semibold tabular-nums">{v}</dd></div>))}
        </dl>
      ) : <Sheet><Empty>No invoice has been checked yet.{user.permissions.includes("finance.write") ? " Run matching to check them." : ""}</Empty></Sheet>}</Load>
      <div className="mb-3 flex flex-wrap gap-2">
        <input type="search" aria-label="Search by invoice, PO or supplier" placeholder="Invoice, PO or supplier" className="input max-w-64" value={search} onChange={(e) => setSearch(e.target.value)} />
        <select aria-label="Review" className="input w-auto" value={view.get("review") ?? ""} onChange={(e) => set({ review: e.target.value, status: "" })}>
          <option value="OPEN">Awaiting review</option><option value="ACCEPTED">Accepted</option><option value="DISPUTED">Disputed</option><option value="">Any review</option>
        </select>
        <select aria-label="Result" className="input w-auto" value={view.get("status") ?? ""} onChange={(e) => set({ status: e.target.value })}>
          <option value="">Any result</option><option value="DISCREPANCY">Discrepancy</option><option value="MATCHED">Matched</option>
        </select>
        <select aria-label="Issue" className="input w-auto" value={view.get("issue") ?? ""} onChange={(e) => set({ issue: e.target.value })}>
          <option value="">Any issue</option>{ISSUES.map((i) => <option key={i} value={i}>{words(i)}</option>)}
        </select>
      </div>
      <Load from={matches}>{(d) => (
        <Sheet>
          {d.items.length ? <table className="grid-table">
            <thead><tr><th>Invoice</th><th>Supplier</th><th>Purchase order</th><th>Issued</th><th className="num">Total</th><th>Result</th><th>Issues</th><th className="num">At risk</th><th>Review</th></tr></thead>
            <tbody>{d.items.map((m) => (
              <tr key={m.id}><td className="whitespace-nowrap"><button className="link" onClick={() => setOpen(m.id)}>{m.invoice_no}</button></td><td>{m.supplier}</td><td className="whitespace-nowrap">{m.po_no}</td><td className="whitespace-nowrap">{date(m.issue_date)}</td>
                <td className="num">{money(m.total, m.currency)}</td><td><Tag value={m.status} tone={m.status === "MATCHED" ? "good" : "warn"} /></td>
                <td>{m.issues.map((i: string) => words(i)).join(", ")}</td><td className="num">{Number(m.amount_at_risk) ? money(m.amount_at_risk, m.currency) : ""}</td>
                <td>{m.review ? <Tag value={m.review} tone={REVIEW[m.review]} /> : m.status === "DISCREPANCY" && <span className="text-muted">Open</span>}</td></tr>))}</tbody>
          </table> : <Empty>{summary.data?.checked ? "No invoice matches these filters." : "Nothing to show yet."}</Empty>}
          <Pager {...d} go={(p) => set({ page: String(p) })} />
        </Sheet>
      )}</Load>
      {open !== null && <Detail id={open} onClose={() => setOpen(null)} done={reload} />}
    </>
  );
}

function Lines({ title, rows, columns }: { title: string; rows: any[]; columns: [string, (r: any) => string, boolean?][] }) {
  return (
    <section className="min-w-0"><h3 className="mb-1 font-semibold">{title}</h3>
      {rows.length ? <div className="overflow-x-auto"><table className="grid-table text-xs">
        <thead><tr>{columns.map(([h, , num]) => <th key={h} className={num ? "num" : ""}>{h}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{columns.map(([h, f, num]) => <td key={h} className={num ? "num whitespace-nowrap" : ""} title={h === "Material" || h === "Line" ? r.name ?? r.description : undefined}>{f(r)}</td>)}</tr>)}</tbody>
      </table></div> : <p className="text-muted">None</p>}
    </section>
  );
}

function Detail({ id, onClose, done }: { id: number; onClose: () => void; done: () => void }) {
  const detail = useApi<any>(`/finance/matches/${id}`);
  const [decision, setDecision] = useState("DISPUTED");
  const [comment, setComment] = useState("");
  const [error, setError] = useState<ApiError>();
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    try { await api(`/finance/matches/${id}/review`, { decision, comment }); setError(undefined); detail.reload(); done(); } catch (err) { setError(err as ApiError); }
  }
  const material = (r: any) => r.material ?? "";
  return (
    <Dialog title={detail.data ? `Invoice ${detail.data.invoice.invoice_no}` : "Invoice"} onClose={onClose} wide>
      <Load from={detail}>{(d) => {
        const cur = d.invoice.currency;
        return (
          <div className="space-y-4">
            <p className="text-muted"><Tag value={d.status} tone={d.status === "MATCHED" ? "good" : "warn"} /> {d.purchase_order?.supplier}. Issued {date(d.invoice.issue_date)}, due {date(d.invoice.due_date)}. Total {money(d.invoice.total, cur)}.
              {d.invoice.copies_with_this_number > 1 && <> {d.invoice.copies_with_this_number} invoices on this order carry this number.</>} Checked {dateTime(d.checked_at)} with rules version {d.rules_version}.</p>
            {d.issues.length > 0 && <section><h3 className="mb-1 font-semibold">What does not match</h3>
              <table className="grid-table text-xs"><thead><tr><th>Issue</th><th>Detail</th><th>Expected</th><th>On the invoice</th><th className="num">At risk</th></tr></thead>
                <tbody>{d.issues.map((i: any, n: number) => <tr key={n}><td>{words(i.code)}</td><td>{i.message}</td><td>{i.expected}</td><td>{i.actual}</td><td className="num">{Number(i.amount_at_risk) ? money(i.amount_at_risk, cur) : ""}</td></tr>)}</tbody></table></section>}
            <div className="grid gap-4 lg:grid-cols-2">
              <Lines title={`Purchase order ${d.purchase_order?.po_no ?? ""}`} rows={d.purchase_order?.lines ?? []} columns={[["Material", material], ["Quantity", (r) => `${number(r.quantity, 2)} ${r.uom}`, true], ["Price", (r) => number(r.unit_price, 4), true]]} />
              <Lines title="Goods received" rows={d.receipts} columns={[["Receipt", (r) => r.grn_no], ["Material", material], ["Accepted", (r) => `${number(r.qty_accepted, 2)} ${r.uom}`, true]]} />
              <div className="lg:col-span-2"><Lines title="Invoice" rows={d.invoice.lines} columns={[["Line", (r) => material(r) || r.description], ["Quantity", (r) => number(r.quantity, 2), true], ["Price", (r) => number(r.unit_price, 4), true], ["Amount", (r) => number(r.amount, 2), true]]} /></div>
            </div>
            {d.review && <p><Tag value={d.review} tone={REVIEW[d.review]} /> by {d.reviewed_by}, {dateTime(d.reviewed_at)}: {d.review_comment}</p>}
            {d.can_review && d.status === "DISCREPANCY" && <Draft id={id} />}
            {d.can_review && <form onSubmit={submit} className="border-t border-line pt-3">
              <fieldset className="mb-3"><legend className="mb-1 font-medium">Decision</legend>
                <label className="mr-4"><input type="radio" name="decision" value="DISPUTED" checked={decision === "DISPUTED"} onChange={() => setDecision("DISPUTED")} /> Dispute with the supplier</label>
                <label><input type="radio" name="decision" value="ACCEPTED" checked={decision === "ACCEPTED"} onChange={() => setDecision("ACCEPTED")} /> Accept the difference</label></fieldset>
              <Field label="Reason" hint="Recorded in the audit trail. Disputing here does not contact the supplier.">
                {(p) => <textarea {...p} className="input" rows={2} required minLength={5} value={comment} onChange={(e) => setComment(e.target.value)} />}
              </Field>
              {error && <Problem error={error} />}
              <div className="mt-3 flex justify-end gap-2"><button type="button" className="btn" onClick={onClose}>Close</button><button className="btn btn-main">Record decision</button></div>
            </form>}
            {!d.can_review && <div className="flex justify-end"><button className="btn" onClick={onClose}>Close</button></div>}
          </div>
        );
      }}</Load>
    </Dialog>
  );
}

/** Ask the local model for a dispute draft. It waits for another person's approval and is never sent. */
function Draft({ id }: { id: number }) {
  const user = useUser();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<any>();
  const [error, setError] = useState<ApiError>();
  if (user.mode !== "FULL_AI") return <p className="text-muted">AI dispute drafts are off in {words(user.mode)} mode.</p>;
  async function draft() {
    setBusy(true); setError(undefined);
    try { setResult(await api(`/finance/matches/${id}/dispute-draft`, {})); } catch (e) { setError(e as ApiError); }
    setBusy(false);
  }
  return (
    <section className="rounded border border-line p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-muted">A local model can draft a note and a supplier letter from these records and the finance handbook. Someone else with finance rights must approve it.</p>
        <button className="btn" disabled={busy} onClick={draft}>{busy ? "Drafting, up to 2 minutes…" : "Draft dispute with AI"}</button>
      </div>
      {error && <div className="mt-2"><Problem error={error} /></div>}
      {result && (result.status === "AWAITING_APPROVAL"
        ? <p className="mt-2"><Tag value={result.status} /> The draft passed the checks. <Link className="link" to={`/ai/${result.run_id}`}>Read the draft (run {result.run_id})</Link></p>
        : <p className="mt-2"><Tag value={result.status} /> {result.error} <Link className="link" to={`/ai/${result.run_id}`}>See what happened</Link></p>)}
    </section>
  );
}

export default function Page() { return <Suspense fallback={<Loading />}><Matching /></Suspense>; }

import { Link } from "react-router";
import { useState } from "react";
import { Confirm, Empty, Load, Problem, Sheet, Tag } from "@/components/ui";
import { api, type ApiError, dateTime, number, useApi } from "@/lib/api";

const F = "/ft/api/v1";
const OP_TEXT: Record<string, string> = { RECEIVE: "Received", SPLIT: "Split", MERGE: "Merged", CONSUME: "Used", PRODUCE: "Made", REWORK: "Reworked", SHIP: "Shipped" };
const POSTING_TONE: Record<string, "good" | "warn" | "bad" | "plain"> = { POSTED: "good", NO_EFFECT: "plain", PENDING: "warn", REJECTED: "bad" };
const PRODUCTION = new Set(["CUTTING", "SEWING", "FINISHING", "PACKAGING"]);
const UNITS = ["PCS", "BUNDLE", "CTN", "KG", "M", "ROLL"];
const qty = (v: string, uom: string) => `${number(v, uom === "KG" || uom === "M" ? 3 : 0)} ${uom}`;

/** What a batch was made from and what became of it, its quantity line by line, and the changes a person can
 * record here. Every line is kept; TextileFlow answers for splits, merges and use. */
export function Lineage({ code, here, stations, canMove, done }: { code: string; here: string; stations: any[]; canMove: boolean; done: () => void }) {
  const lineage = useApi<any>(`${F}/batches/${encodeURIComponent(code)}/lineage`);
  const kind = stations.find((s) => s.code === here)?.kind;
  const refresh = () => { lineage.reload(); done(); };
  return (
    <Load from={lineage}>{(l) => {
      const open = !["SPLIT", "MERGED", "CONSUMED", "SHIPPED", "QUARANTINED"].includes(l.batch.status);
      return (
        <>
          <Sheet title="Made from and became" note="Each label is new, so a batch can never come from itself. Up to six steps each way.">
            <div className="grid gap-4 p-3.5 sm:grid-cols-2">
              <Links title="Made from" links={l.parents} side="from" batches={l.batches} empty="Received as it is." />
              <Links title="Became" links={l.children} side="to" batches={l.batches} empty="Nothing yet." />
            </div>
          </Sheet>
          <Sheet title="Quantity, line by line" note={l.balanced ? "The lines add up to what the batch holds now." : "The lines do not add up to what the batch holds; see the genealogy check on the floor page."}>
            <table className="grid-table">
              <thead><tr><th>What</th><th>With</th><th className="num">Change</th><th className="num">Left</th><th>Note</th><th>Stock ledger</th><th>By, when</th></tr></thead>
              <tbody>{l.history.map((h: any) => <tr key={h.id}>
                <td>{OP_TEXT[h.op]} at {h.station}</td>
                <td>{h.with.map((w: any) => <div key={w.code + w.direction}><Link className="link" to={`/floor/batches/${w.code}`}>{w.code}</Link> <span className="text-xs text-muted">{w.direction === "IN" ? "got" : "gave"} {qty(w.quantity, w.uom)}</span></div>)}</td>
                <td className="num">{h.change === "0" || h.change === "0.000" ? "–" : qty(h.change, l.batch.uom)}</td><td className="num">{qty(h.balance, l.batch.uom)}</td>
                <td>{h.note ?? ""}</td>
                <td>{h.posting ? <span title={h.posting.reason ?? undefined}><Tag value={h.posting.status} tone={POSTING_TONE[h.posting.status]} />{h.posting.reason && <div className="text-xs text-muted">{h.posting.reason}</div>}</span> : <span className="text-xs text-muted">Recorded here only</span>}</td>
                <td className="whitespace-nowrap">{h.by}<div className="text-xs text-muted">{dateTime(h.at)}</div></td></tr>)}</tbody>
            </table>
          </Sheet>
          {canMove && open && <Changes key={l.history.length} code={code} batch={l.batch} kind={kind} taken={Object.keys(l.batches)} done={refresh} />}
        </>
      );
    }}</Load>
  );
}

function Links({ title, links, side, batches, empty }: { title: string; links: any[]; side: "from" | "to"; batches: Record<string, any>; empty: string }) {
  const codes = [...new Set(links.map((x) => x[side]))];
  return (
    <div>
      <h3 className="mb-1 font-medium">{title}</h3>
      {codes.length ? <ul className="space-y-1">{codes.map((c) => <li key={c}>
        <Link className="link" to={`/floor/batches/${c}`}>{c}</Link> <span className="text-muted">{batches[c].description}</span>{" "}
        <Tag value={batches[c].status} tone={batches[c].status === "AVAILABLE" ? "good" : "plain"} /> <span className="text-xs text-muted">{qty(batches[c].quantity, batches[c].uom)} at {batches[c].station}</span></li>)}</ul>
        : <p className="text-muted">{empty}</p>}
    </div>
  );
}

function Changes({ code, batch, kind, taken, done }: { code: string; batch: any; kind: string | undefined; taken: string[]; done: () => void }) {
  const choices: [string, string][] = [["split", "Split"], ["merge", "Merge with another batch"]];
  if (kind && PRODUCTION.has(kind)) choices.push(["produce", "Use in production"]);
  if (kind && (PRODUCTION.has(kind) || kind === "QC")) choices.push(["rework", "Record rework"]);
  if (kind === "DISPATCH") choices.push(["ship", "Ship"]);
  const [what, setWhat] = useState(choices[0][0]);
  return (
    <Sheet title="Change what this batch is" note="Each change is a new line and cannot be edited. Quantities must add up: nothing appears or disappears without a line saying where it went.">
      <div className="flex flex-wrap gap-2 border-b border-line p-3.5" role="radiogroup" aria-label="Change">
        {choices.map(([k, label]) => <label key={k} className="mr-3"><input type="radio" name="change" checked={what === k} onChange={() => setWhat(k)} /> {label}</label>)}
      </div>
      {what === "split" && <Split code={code} batch={batch} taken={taken} done={done} />}
      {what === "merge" && <Merge code={code} batch={batch} done={done} />}
      {what === "produce" && <Produce code={code} batch={batch} done={done} />}
      {what === "rework" && <Rework code={code} batch={batch} done={done} />}
      {what === "ship" && <Ship code={code} batch={batch} done={done} />}
    </Sheet>
  );
}

function useSubmit(done: () => void) {
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState(false);
  const run = async (call: () => Promise<unknown>) => {
    setBusy(true); setError(undefined);
    try { await call(); done(); } catch (err) { setError(err as ApiError); }
    setBusy(false);
  };
  return { error, busy, run };
}

/** Labels CODE-A, CODE-B, … that no batch in this lineage has yet. */
function freeLabels(code: string, taken: string[], n: number, after = 0) {
  const out: string[] = [];
  for (let i = after; out.length < n && i < 26; i++) { const c = `${code}-${String.fromCharCode(65 + i)}`; if (!taken.includes(c)) out.push(c); }
  return out;
}

function Split({ code, batch, taken, done }: { code: string; batch: any; taken: string[]; done: () => void }) {
  const [parts, setParts] = useState(freeLabels(code, taken, 2).map((c) => ({ code: c, quantity: "" })));
  const [note, setNote] = useState("");
  const { error, busy, run } = useSubmit(done);
  const total = parts.reduce((s, p) => s + (Number(p.quantity) || 0), 0);
  const left = Number(batch.quantity) - total;
  const set = (i: number, k: "code" | "quantity", v: string) => setParts(parts.map((p, j) => (j === i ? { ...p, [k]: v } : p)));
  return (
    <form className="space-y-3 p-3.5" onSubmit={(e) => { e.preventDefault(); run(() => api(`${F}/batches/${encodeURIComponent(code)}/split`, { parts: parts.filter((p) => p.quantity), note })); }}>
      {parts.map((p, i) => <div key={i} className="flex flex-wrap items-end gap-3">
        <label className="grid gap-1"><span>New label {i + 1}</span><input className="input w-48" value={p.code} onChange={(e) => set(i, "code", e.target.value.toUpperCase())} required /></label>
        <label className="grid gap-1"><span>Quantity {i + 1} ({batch.uom})</span><input className="input w-32" inputMode="decimal" value={p.quantity} onChange={(e) => set(i, "quantity", e.target.value)} /></label>
      </div>)}
      <button type="button" className="btn" onClick={() => setParts([...parts, { code: freeLabels(code, [...taken, ...parts.map((p) => p.code)], 1)[0] ?? "", quantity: "" }])}>Add a part</button>
      <p className={left < 0 ? "text-bad" : "text-muted"}>Stays under {code}: {left < 0 ? "more than it holds" : qty(left.toFixed(3), batch.uom)}.</p>
      <label className="grid gap-1"><span>What was done</span><input className="input" value={note} onChange={(e) => setNote(e.target.value)} required minLength={3} maxLength={500} /></label>
      {error && <Problem error={error} />}
      <button className="btn btn-main" disabled={busy || left < 0 || total <= 0}>Record split</button>
    </form>
  );
}

function Merge({ code, batch, done }: { code: string; batch: any; done: () => void }) {
  const here = useApi<any[]>(`${F}/batches?${new URLSearchParams({ station: batch.station })}`);
  const [other, setOther] = useState("");
  const [mine, setMine] = useState(batch.quantity);
  const [theirs, setTheirs] = useState("");
  const [label, setLabel] = useState(`${code}-M`);
  const [note, setNote] = useState("");
  const { error, busy, run } = useSubmit(done);
  return (
    <Load from={here}>{(rows) => {
      const alike = rows.filter((r) => r.code !== code && r.material_ref === batch.material_ref && r.uom === batch.uom && r.status === "AVAILABLE");
      if (!alike.length) return <div className="p-3.5"><Empty>No other batch of the same material and unit is at {batch.station}.</Empty></div>;
      return (
        <form className="flex flex-wrap items-end gap-3 p-3.5" onSubmit={(e) => { e.preventDefault(); run(() => api(`${F}/genealogy/merge`, { inputs: [{ code, quantity: mine }, { code: other, quantity: theirs }], code: label, note })); }}>
          <label className="grid gap-1"><span>From {code} ({batch.uom})</span><input className="input w-32" value={mine} onChange={(e) => setMine(e.target.value)} required /></label>
          <label className="grid gap-1"><span>Other batch</span><select className="input w-auto" value={other} onChange={(e) => { setOther(e.target.value); setTheirs(alike.find((r) => r.code === e.target.value)?.quantity ?? ""); }} required>
            <option value="">Choose</option>{alike.map((r) => <option key={r.code} value={r.code}>{r.code}, {qty(r.quantity, r.uom)}</option>)}</select></label>
          <label className="grid gap-1"><span>From the other ({batch.uom})</span><input className="input w-32" value={theirs} onChange={(e) => setTheirs(e.target.value)} required /></label>
          <label className="grid gap-1"><span>New label</span><input className="input w-48" value={label} onChange={(e) => setLabel(e.target.value.toUpperCase())} required /></label>
          <label className="grid gap-1"><span>What was done</span><input className="input w-72" value={note} onChange={(e) => setNote(e.target.value)} required minLength={3} maxLength={500} /></label>
          <button className="btn btn-main" disabled={busy}>Record merge</button>
          {error && <div className="w-full"><Problem error={error} /></div>}
        </form>
      );
    }}</Load>
  );
}

function Produce({ code, batch, done }: { code: string; batch: any; done: () => void }) {
  const [used, setUsed] = useState("");
  const [make, setMake] = useState(true);
  const [out, setOut] = useState({ code: "", description: "", quantity: "", uom: "PCS" });
  const [note, setNote] = useState("");
  const { error, busy, run } = useSubmit(done);
  const body = () => ({ station: batch.station, inputs: [{ code, quantity: used }], note, output: make ? out : null });
  return (
    <form className="space-y-3 p-3.5" onSubmit={(e) => { e.preventDefault(); run(() => api(`${F}/genealogy/produce`, body())); }}>
      <div className="flex flex-wrap items-end gap-3">
        <label className="grid gap-1"><span>Used ({batch.uom})</span><input className="input w-32" value={used} onChange={(e) => setUsed(e.target.value)} required /></label>
        <label className="mb-2"><input type="checkbox" checked={make} onChange={(e) => setMake(e.target.checked)} /> Label what was made from it</label>
      </div>
      {make && <div className="flex flex-wrap items-end gap-3">
        <label className="grid gap-1"><span>New label</span><input className="input w-40" value={out.code} onChange={(e) => setOut({ ...out, code: e.target.value.toUpperCase() })} required /></label>
        <label className="grid gap-1"><span>Made</span><input className="input w-64" value={out.description} onChange={(e) => setOut({ ...out, description: e.target.value })} required maxLength={200} /></label>
        <label className="grid gap-1"><span>Made quantity</span><input className="input w-28" value={out.quantity} onChange={(e) => setOut({ ...out, quantity: e.target.value })} required /></label>
        <label className="grid gap-1"><span>Made unit</span><select className="input w-auto" value={out.uom} onChange={(e) => setOut({ ...out, uom: e.target.value })}>{UNITS.map((u) => <option key={u}>{u}</option>)}</select></label>
      </div>}
      <label className="grid gap-1"><span>What was done</span><input className="input" value={note} onChange={(e) => setNote(e.target.value)} required minLength={3} maxLength={500} /></label>
      {error && <Problem error={error} />}
      <button className="btn btn-main" disabled={busy}>Record use</button>
    </form>
  );
}

function Rework({ code, batch, done }: { code: string; batch: any; done: () => void }) {
  const [passed, setPassed] = useState(batch.quantity);
  const [note, setNote] = useState("");
  const { error, busy, run } = useSubmit(done);
  const scrap = Number(batch.quantity) - (Number(passed) || 0);
  return (
    <form className="flex flex-wrap items-end gap-3 p-3.5" onSubmit={(e) => { e.preventDefault(); run(() => api(`${F}/batches/${encodeURIComponent(code)}/rework`, { passed, note })); }}>
      <label className="grid gap-1"><span>Passed ({batch.uom})</span><input className="input w-32" value={passed} onChange={(e) => setPassed(e.target.value)} required /></label>
      <p className="mb-2 text-muted">Scrap: {scrap < 0 ? "more passed than it holds" : qty(scrap.toFixed(3), batch.uom)}</p>
      <label className="grid gap-1"><span>What was done</span><input className="input w-72" value={note} onChange={(e) => setNote(e.target.value)} required minLength={3} maxLength={500} /></label>
      <button className="btn btn-main" disabled={busy || scrap < 0}>Record rework</button>
      {error && <div className="w-full"><Problem error={error} /></div>}
    </form>
  );
}

function Ship({ code, batch, done }: { code: string; batch: any; done: () => void }) {
  const [asking, setAsking] = useState(false);
  return (
    <div className="p-3.5">
      <button className="btn btn-main" onClick={() => setAsking(true)}>Ship {qty(batch.quantity, batch.uom)}</button>
      {asking && <Confirm title={`Ship all of ${code}?`} label="Ship" reason="required" body="The whole batch leaves the factory. To ship part of it, split it first. TextileFlow books shipments by order; this records the batch only."
        onClose={() => setAsking(false)} run={async (note) => { await api(`${F}/batches/${encodeURIComponent(code)}/ship`, { note }); done(); }} />}
    </div>
  );
}

/** The factory-wide check that every quantity is accounted for and no lineage loops, and the latest changes. */
export function GenealogyCheck() {
  const check = useApi<any>(`${F}/genealogy/check`);
  const recent = useApi<any[]>(`${F}/genealogy/events?limit=10`);
  return (
    <Sheet title="Genealogy" note="Checked from the recorded lines alone: each batch holds what its lines add up to, each was made once, splits and merges lose nothing, and no lineage comes back to itself.">
      <Load from={check}>{(c) => (
        <div className="p-3.5">
          <p>{c.ok ? <Tag value="Consistent" tone="good" /> : <Tag value={`${c.problems.length} problems`} tone="bad" />} {number(c.batches)} batches, {number(c.events)} changes, {number(c.edges)} links. Checked {dateTime(c.checked_at)}.
            {" "}TextileFlow has answered {number(c.postings.announced - c.postings.pending)} of {number(c.postings.announced)} announced changes.</p>
          {!c.ok && <ul className="mt-2 list-disc pl-5 text-bad">{c.problems.slice(0, 20).map((p: string) => <li key={p}>{p}</li>)}</ul>}
        </div>
      )}</Load>
      <Load from={recent}>{(rows) => rows.length ? <table className="grid-table">
        <thead><tr><th>Change</th><th>Batches</th><th>Stock ledger</th><th>When</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.id}><td>{OP_TEXT[r.op]} at {r.station}</td>
          <td>{r.entries.map((e: any) => <span key={e.code + e.direction} className="mr-2 whitespace-nowrap"><Link className="link" to={`/floor/batches/${e.code}`}>{e.code}</Link> <span className="text-xs text-muted">{e.direction === "IN" ? "+" : "−"}{qty(e.quantity, e.uom)}</span></span>)}</td>
          <td>{r.posting ? <Tag value={r.posting.status} tone={POSTING_TONE[r.posting.status]} /> : <span className="text-xs text-muted">Recorded here only</span>}</td>
          <td className="whitespace-nowrap">{dateTime(r.at)}</td></tr>)}</tbody>
      </table> : <Empty>No split, merge or use recorded yet.</Empty>}</Load>
    </Sheet>
  );
}

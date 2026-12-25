import { Link } from "react-router";
import { useState } from "react";
import { useUser } from "@/components/shell";
import { Empty, Field, Heading, Load, Problem, Sheet, Tag } from "@/components/ui";
import { api, type ApiError, dateTime, number, useApi, words } from "@/lib/api";

type Source = { kind: string; ref: string; link: string | null; owner: string; as_of: string | null };
type Result = { id?: string; tool: string; args: Record<string, unknown>; ran_at: string; data: any; sources: Source[]; caveats: string[] };
type Answer = { run_id: number; status: string; model: string; answer: string | null; error: string | null; refused: { tool: string; reason: string }[]; results: Result[] };
type Turn = { question: string; answer?: Answer; error?: ApiError } | { tool: string; result?: Result; error?: ApiError };

/** Ask about orders, stock, suppliers, plans and inspections. Tools read the records; a model, if on, only words the answer. */
export default function Copilot() {
  const user = useUser();
  const ai = user.mode === "FULL_AI";
  const tools = useApi<any[]>("/copilot/tools");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);

  async function ask(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const q = question;
    try { const answer = await api<Answer>("/copilot/ask", { question: q }); setTurns((t) => [{ question: q, answer }, ...t]); setQuestion(""); }
    catch (err) { setTurns((t) => [{ question: q, error: err as ApiError }, ...t]); }
    setBusy(false);
  }
  return (
    <>
      <Heading title="Ask the records" note="Read-only tools look up orders, stock, suppliers, invoices, plans and inspections for your role. Nothing here changes a record." />
      {ai ? <form onSubmit={ask} className="sheet mb-4 p-3">
        <Field label="Question" hint="For example: why is PO-1139 late? What is in quarantine? How do suppliers perform on time?">{(p) => <textarea {...p} required minLength={5} maxLength={500} rows={2} className="input" value={question} onChange={(e) => setQuestion(e.target.value)} />}</Field>
        <div className="flex items-center justify-between gap-2"><p className="text-xs text-muted">A local language model chooses up to 3 tools and writes the answer. Its numbers are checked against the tool results; an answer that fails is withheld.</p><button className="btn btn-main" disabled={busy}>{busy ? "Asking…" : "Ask"}</button></div>
      </form> : <p className="mb-4 text-muted">Questions in plain words need the local model, which is off in {words(user.mode)} mode. The tools below work without it.</p>}
      <Load from={tools}>{(list) => <RunTool tools={list} add={(turn) => setTurns((t) => [turn, ...t])} />}</Load>
      {turns.map((t, k) => "question" in t ? <AskTurn key={turns.length - k} turn={t} /> : <ToolTurn key={turns.length - k} turn={t} />)}
    </>
  );
}

function RunTool({ tools, add }: { tools: any[]; add: (t: Turn) => void }) {
  const [name, setName] = useState(tools[0]?.name ?? "");
  const [args, setArgs] = useState<Record<string, string>>({});
  const tool = tools.find((t) => t.name === name);
  const props: [string, any][] = Object.entries(tool?.parameters?.properties ?? {});
  const required: string[] = tool?.parameters?.required ?? [];
  async function run(e: React.FormEvent) {
    e.preventDefault();
    const given = Object.fromEntries(Object.entries(args).filter(([k, v]) => v && props.some(([p]) => p === k)));
    try { add({ tool: name, result: await api<Result>(`/copilot/tools/${name}`, { args: given }) }); } catch (err) { add({ tool: name, error: err as ApiError }); }
  }
  return (
    <form onSubmit={run} className="sheet mb-4 p-3">
      <div className="grid gap-x-3 md:grid-cols-[16rem_1fr_auto] md:items-end">
        <Field label="Tool">{(p) => <select {...p} className="input" value={name} onChange={(e) => { setName(e.target.value); setArgs({}); }}>{tools.map((t) => <option key={t.name} value={t.name}>{words(t.name)}</option>)}</select>}</Field>
        <div className="grid gap-x-3 md:grid-cols-2">{props.map(([key, schema]) => <Field key={key} label={words(key)} hint={schema.description}>{(p) => <input {...p} required={required.includes(key)} className="input" value={args[key] ?? ""} onChange={(e) => setArgs({ ...args, [key]: e.target.value })} />}</Field>)}</div>
        <button className="btn mb-3">Run tool</button>
      </div>
      <p className="text-xs text-muted">{tool?.description} No model is used.</p>
    </form>
  );
}

function AskTurn({ turn }: { turn: { question: string; answer?: Answer; error?: ApiError } }) {
  const a = turn.answer;
  return (
    <Sheet title={turn.question} action={a && <Tag value={a.status} />}>
      <div className="p-3">
        {turn.error && <Problem error={turn.error} />}
        {a?.answer && <><p className="mb-1 whitespace-pre-wrap">{a.answer}</p><p className="mb-3 text-xs text-muted">Written by the local model {a.model} from the tool results below; every number was found in them. It can still be wrong: check the records. <Link className="link" to={`/ai/${a.run_id}`}>Trace</Link></p></>}
        {a && !a.answer && <p role="status" className="mb-3 rounded border border-warn bg-warn-wash p-2 text-warn">{a.status === "INSUFFICIENT_EVIDENCE" ? "The tools found nothing that answers this. No answer is given." : `No answer is shown: ${a.error ?? "the model's answer did not pass the checks"}`} {a.results.length > 0 && "The tool results are below."} <Link className="link" to={`/ai/${a.run_id}`}>Trace</Link></p>}
        {a && a.refused.length > 0 && <p className="mb-3 text-xs text-muted">Not run: {a.refused.map((r) => `${r.tool} (${r.reason})`).join("; ")}.</p>}
        {a?.results.map((r) => <ResultView key={r.id} result={r} />)}
      </div>
    </Sheet>
  );
}

function ToolTurn({ turn }: { turn: { tool: string; result?: Result; error?: ApiError } }) {
  return <Sheet title={`Tool: ${words(turn.tool)}`}><div className="p-3">{turn.error ? <Problem error={turn.error} /> : turn.result && <ResultView result={turn.result} />}</div></Sheet>;
}

function ResultView({ result }: { result: Result }) {
  const args = Object.entries(result.args).filter(([, v]) => v !== null && v !== "");
  return (
    <article className="mb-3 rounded border border-line">
      <header className="flex flex-wrap items-baseline justify-between gap-2 border-b border-line bg-surface-muted/60 px-3 py-1.5 text-xs">
        <span><span className="font-semibold">{result.id ? `${result.id} ` : ""}{words(result.tool)}</span>{args.length > 0 && ` (${args.map(([k, v]) => `${words(k)} ${v}`).join(", ")})`}</span>
        <span className="text-muted">ran {dateTime(result.ran_at)}</span>
      </header>
      <div className="p-3">{result.data === null ? <Empty>No data.</Empty> : <Value v={result.data} />}</div>
      {(result.sources.length > 0 || result.caveats.length > 0) && <footer className="border-t border-line px-3 py-2 text-xs">
        {result.caveats.map((c) => <p key={c} className="text-warn">{c}</p>)}
        {result.sources.length > 0 && <p className="text-muted">Sources: {result.sources.slice(0, 12).map((s, k) => <span key={k}>{k > 0 && ", "}{s.link ? <Link className="link" to={s.link}>{s.kind} {s.ref}</Link> : `${s.kind} ${s.ref}`}{s.owner !== "TextileFlow" && ` (${s.owner}${s.as_of ? `, as of ${dateTime(s.as_of)}` : ""})`}</span>)}{result.sources.length > 12 && ` and ${result.sources.length - 12} more`}.</p>}
      </footer>}
    </article>
  );
}

/** Tool data as tables and lists. Numbers keep the precision the tool returned. */
function Value({ v }: { v: any }) {
  if (v === null || v === undefined || v === "") return <span className="text-muted">–</span>;
  if (typeof v === "number") return <span className="tabular-nums">{number(v, Number.isInteger(v) ? 0 : 2)}</span>;
  if (typeof v !== "object") return <span>{String(v)}</span>;
  if (Array.isArray(v)) {
    if (!v.length) return <span className="text-muted">none</span>;
    if (typeof v[0] !== "object") return <span>{v.join(", ")}</span>;
    const keys = [...new Set(v.flatMap((row) => Object.keys(row)))].filter((k) => k !== "id");
    return <div className="overflow-x-auto"><table className="grid-table text-xs"><thead><tr>{keys.map((k) => <th key={k}>{words(k)}</th>)}</tr></thead>
      <tbody>{v.map((row, i) => <tr key={i}>{keys.map((k) => <td key={k}><Value v={row[k]} /></td>)}</tr>)}</tbody></table></div>;
  }
  return <dl className="grid grid-cols-[minmax(8rem,max-content)_1fr] gap-x-4 gap-y-1">{Object.entries(v).filter(([k]) => k !== "id").map(([k, x]) => <div key={k} className="contents"><dt className="text-muted">{words(k)}</dt><dd className="min-w-0"><Value v={x} /></dd></div>)}</dl>;
}

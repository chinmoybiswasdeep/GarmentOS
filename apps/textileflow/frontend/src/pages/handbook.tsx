import { Link } from "react-router";
import { useState } from "react";
import { useUser } from "@/components/shell";
import { Empty, Heading, Load, Problem, Sheet, Tag } from "@/components/ui";
import { api, type ApiError, number, useApi, words } from "@/lib/api";

type Hit = { anchor: string; heading: string; body: string; document: string; version: string; department: string; similarity: number | null };
type Answer = { run_id: number; status: string; answer: string | null; citations: { anchor: string; heading: string; document: string }[]; error: string | null; latency_ms: number | null; tokens: number };

/** Search the factory handbook, and in Full AI mode ask the local model for a cited answer. */
export default function Handbook() {
  const user = useUser();
  const ai = user.mode === "FULL_AI";
  const documents = useApi<any[]>("/knowledge/documents");
  const [question, setQuestion] = useState("");
  const [hits, setHits] = useState<Hit[]>();
  const [answer, setAnswer] = useState<Answer>();
  const [busy, setBusy] = useState<"search" | "ask">();
  const [error, setError] = useState<ApiError>();

  async function go(kind: "search" | "ask") {
    setBusy(kind); setError(undefined); setAnswer(undefined);
    try {
      if (kind === "ask") {
        const a = await api<Answer>("/knowledge/ask", { question });
        setAnswer(a);
      }
      const s = await api<{ hits: Hit[] }>(`/knowledge/search?q=${encodeURIComponent(question)}&k=5`);
      setHits(s.hits);
    } catch (e) { setError(e as ApiError); }
    setBusy(undefined);
  }

  return (
    <>
      <Heading title="Handbook" note="Search the factory handbook. Only the departments your role may read are searched. The handbook in this demo is synthetic." />
      <form className="mb-4 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); go(ai ? "ask" : "search"); }}>
        <input aria-label="Question" placeholder="For example: how long do we have to pay a supplier?" className="input max-w-xl flex-1" required minLength={3} maxLength={500} value={question} onChange={(e) => setQuestion(e.target.value)} />
        {ai && <button className="btn btn-main" disabled={!!busy}>{busy === "ask" ? "Asking…" : "Ask"}</button>}
        <button type={ai ? "button" : "submit"} className={ai ? "btn" : "btn btn-main"} disabled={!!busy} onClick={ai ? () => question.trim().length >= 3 && go("search") : undefined}>{busy === "search" ? "Searching…" : "Search only"}</button>
      </form>
      {!ai && <p className="mb-4 text-muted">Answers written by the model are off in {words(user.mode)} mode. Search still works; it uses a local embedding model and calls no service.</p>}
      {error && <div className="mb-4"><Problem error={error} /></div>}

      {answer && <Sheet title="Answer"><div className="space-y-2 p-3.5">
        {answer.status === "COMPLETED" && <p className="whitespace-pre-line">{answer.answer}</p>}
        {answer.status === "INSUFFICIENT_EVIDENCE" && <p><Tag value="Not in the handbook" tone="warn" /> The handbook sections you may read do not answer this. Nothing was made up.</p>}
        {answer.status === "FAILED" && <p><Tag value="No answer" tone="bad" /> {answer.error}</p>}
        {answer.citations.length > 0 && <p className="text-muted">Cited: {answer.citations.map((c) => <a key={c.anchor} className="link mr-2" href={`#${c.anchor}`}>[{c.anchor}] {c.heading}</a>)}</p>}
        <p className="text-xs text-muted">Written by a local model from the sections below, then checked: every citation must be one of them. It can still be wrong; read the sections. {answer.latency_ms !== null && `${number(answer.latency_ms)} ms, ${number(answer.tokens)} tokens. `}<Link className="link" to={`/ai/${answer.run_id}`}>Trace of this answer</Link></p>
      </div></Sheet>}

      {hits && <Sheet title={answer ? "Sections given to the model" : "Best matching sections"}>
        {hits.length ? <ol className="divide-y divide-line">{hits.map((h) => (
          <li key={h.anchor} id={h.anchor} className={`p-3.5 ${answer?.citations.some((c) => c.anchor === h.anchor) ? "bg-info-wash" : ""}`}>
            <p className="font-medium">[{h.anchor}] {h.heading}</p>
            <p className="text-xs text-muted">{h.document}, version {h.version}, {words(h.department)}{h.similarity !== null && `, similarity ${h.similarity.toFixed(2)}`}</p>
            <p className="mt-1">{h.body}</p>
          </li>))}</ol> : <Empty>No section matches.</Empty>}
      </Sheet>}

      <Load from={documents}>{(docs) => (
        <Sheet title="Documents you may read">
          {docs.length ? <table className="grid-table"><thead><tr><th>Title</th><th>Department</th><th>Version</th><th className="num">Sections</th></tr></thead>
            <tbody>{docs.map((d) => <tr key={d.id}><td>{d.title}</td><td>{words(d.department)}</td><td>{d.version}</td><td className="num">{d.sections}</td></tr>)}</tbody></table>
            : <Empty>No handbook document is open to your role, or none has been indexed. Run <code>make index</code>.</Empty>}
        </Sheet>
      )}</Load>
    </>
  );
}

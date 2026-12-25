import { Link } from "react-router";
import { Empty, Heading, Load, Sheet, Tag } from "@/components/ui";
import { dateTime, number, useApi } from "@/lib/api";

const STATUS: Record<string, ["good" | "bad" | "warn", string]> = { AGREE: ["good", "Agree"], DISCREPANCIES: ["bad", "Discrepancies"], UNAVAILABLE: ["warn", "Unavailable"] };
const SOURCE_NAME: Record<string, string> = { textileflow: "TextileFlow", factorytrack: "FactoryTrack", visionqc: "VisionQC" };

/** Do the three applications' records still agree? Read-only: every repair goes through the application
 * that owns the record, usually by replaying an event in Event delivery. */
export default function Reconciliation() {
  const r = useApi<any>("/integration/reconciliation");
  return (
    <>
      <Heading title="Reconciliation" note="Compares what each application recorded with what the others did about it. Nothing is changed here: a lost event is replayed in Event delivery, and a wrong record is corrected, with a new audited record, in the application that owns it.">
        <button className="btn" onClick={() => r.reload()} disabled={r.loading}>{r.loading ? "Checking…" : "Check again"}</button>
        <Link className="btn" to="/delivery">Event delivery</Link>
      </Heading>
      <Load from={r}>{(d) => (
        <>
          <Sheet title="Sources" note={`Answers newer than ${d.waiting_minutes} minutes count as waiting, not as discrepancies. Checked ${dateTime(d.checked_at)}.`}>
            <ul className="grid gap-2 p-3.5 sm:grid-cols-3">{Object.entries(d.sources).map(([k, s]: [string, any]) => (
              <li key={k}><span className="font-medium">{SOURCE_NAME[k]}</span>{" "}
                {s.ok ? <><Tag value="Read" tone="good" /> <span className="text-xs text-muted">as of {dateTime(s.as_of)}</span></> : <><Tag value="Unavailable" tone="warn" /><div className="text-xs text-bad">{s.error}. Its checks are not run, and are not shown as zero.</div></>}</li>))}</ul>
          </Sheet>
          <Sheet title="Checks">
            <table className="grid-table">
              <thead><tr><th>Check</th><th>Records owned by</th><th>Result</th><th className="num">Compared</th><th className="num">Waiting</th><th className="num">Discrepancies</th></tr></thead>
              <tbody>{d.checks.map((c: any) => <tr key={c.key}>
                <td><a className="link" href={`#${c.key}`}>{c.title}</a></td><td>{c.owner}</td><td><Tag value={STATUS[c.status][1]} tone={STATUS[c.status][0]} /></td>
                <td className="num">{c.unavailable ? "–" : number(c.compared)}</td><td className="num">{c.unavailable ? "–" : number(c.waiting)}</td><td className="num">{c.unavailable ? "–" : number(c.problem_count)}</td></tr>)}</tbody>
            </table>
          </Sheet>
          {d.checks.filter((c: any) => c.problems.length || c.notes.length || c.unavailable).map((c: any) => (
            <section key={c.key} id={c.key}>
              <Sheet title={c.title} note={c.notes.join(" ")}>
                {c.unavailable ? <p className="p-3.5 text-muted">Not checked: {c.unavailable}.</p>
                  : c.problems.length ? <table className="grid-table">
                    <thead><tr><th>Record</th><th>Found</th><th>What to do</th></tr></thead>
                    <tbody>{c.problems.map((p: any, i: number) => <tr key={i}><td className="whitespace-nowrap">{p.link ? <Link className="link" to={p.link}>{p.subject}</Link> : p.subject}</td><td>{p.found}</td><td>{p.action}</td></tr>)}</tbody>
                  </table> : <Empty>No discrepancy.</Empty>}
                {c.problem_count > c.problems.length && <p className="p-3.5 text-xs text-muted">Showing {c.problems.length} of {number(c.problem_count)}.</p>}
              </Sheet>
            </section>))}
        </>
      )}</Load>
    </>
  );
}

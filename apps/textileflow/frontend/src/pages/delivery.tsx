import { useState } from "react";
import { useUser } from "@/components/shell";
import { Confirm, Empty, Heading, Load, Sheet, Tag } from "@/components/ui";
import { api, dateTime, number, useApi } from "@/lib/api";

/** Each application's own outbox, read through its own API, with the rights it grants this user. */
const APPS = [
  { key: "textileflow", name: "TextileFlow", base: "/integration/delivery", rights: (u: any) => u.permissions as string[] },
  { key: "visionqc", name: "VisionQC", base: "/vqc/api/v1/integration/delivery", rights: (u: any) => u.quality as string[] },
  { key: "factorytrack", name: "FactoryTrack", base: "/ft/api/v1/integration/delivery", rights: (u: any) => u.floor as string[] },
];

const seconds = (s: number | null) => (s === null ? "–" : s < 120 ? `${number(s, 1)} s` : s < 7200 ? `${number(s / 60, 0)} min` : `${number(s / 3600, 1)} h`);

export default function Delivery() {
  const user = useUser();
  const shown = APPS.filter((a) => a.rights(user).includes("integration.read"));
  return (
    <>
      <Heading title="Event delivery" note="Each application writes its events in the same transaction as the change, and its relay sends them to the applications that subscribe. A failed delivery is retried for about a day; after that the event is set aside until an administrator replays it." />
      {shown.length ? <div className="grid gap-4">{shown.map((a) => <App key={a.key} app={a} canReplay={a.rights(user).includes("integration.replay")} />)}</div>
        : <Sheet><Empty>Your role does not include event delivery, or the services are not running.</Empty></Sheet>}
    </>
  );
}

function App({ app, canReplay }: { app: (typeof APPS)[number]; canReplay: boolean }) {
  const view = useApi<any>(app.base);
  const [replaying, setReplaying] = useState<any>();
  return (
    <Load from={view}>{(v) => {
      const m = v.metrics;
      return (
        <Sheet title={app.name} note={m.last_published_at ? `Last delivery ${dateTime(m.last_published_at)}` : "Nothing delivered yet."}>
          <dl className="grid grid-cols-2 gap-3 p-3.5 sm:grid-cols-3 lg:grid-cols-6">
            {[["Waiting", number(m.pending)], ["Being retried", number(m.failing)], ["Set aside", number(m.dead)], ["Oldest waiting", seconds(m.oldest_pending_age_s)],
              ["Median delivery time", seconds(m.lag_median_s)], ["Longest delivery time", seconds(m.lag_max_s)]].map(([k, val]) => (
              <div key={k}><dt className="text-xs text-muted">{k}</dt><dd className="text-lg">{val}</dd></div>))}
          </dl>
          {m.lag_sample > 0 && <p className="px-3.5 pb-2 text-xs text-muted">Delivery times are over the last {number(m.lag_sample)} delivered events, from writing the event to every subscriber accepting it.</p>}
          {v.problems.length ? <table className="grid-table">
            <thead><tr><th>Event</th><th>About</th><th>Written</th><th className="num">Tries</th><th>Last error</th><th>State</th>{canReplay && <th />}</tr></thead>
            <tbody>{v.problems.map((p: any) => <tr key={p.event_id}>
              <td className="whitespace-nowrap">{p.event_type}</td><td className="whitespace-nowrap">{p.entity}</td><td className="whitespace-nowrap">{dateTime(p.created_at)}</td>
              <td className="num">{number(p.attempts)}</td><td className="text-xs">{p.last_error}</td>
              <td>{p.dead_at ? <Tag value="Set aside" tone="bad" /> : <Tag value="Retrying" tone="warn" />}</td>
              {canReplay && <td>{p.dead_at && <button className="btn" onClick={() => setReplaying(p)}>Replay</button>}</td>}
            </tr>)}</tbody>
          </table> : <Empty>No event is failing.</Empty>}
          {replaying && <Confirm title={`Replay ${replaying.event_type}`} label="Replay" reason="required"
            body={<>The same event, with the same id, goes back in the queue with a fresh retry budget. A subscriber that already applied it ignores it. Last error: {replaying.last_error ?? "none"}</>}
            onClose={() => { setReplaying(undefined); view.reload(); }}
            run={(reason) => api(`${app.base}/${replaying.event_id}/replay`, { reason })} />}
        </Sheet>
      );
    }}</Load>
  );
}

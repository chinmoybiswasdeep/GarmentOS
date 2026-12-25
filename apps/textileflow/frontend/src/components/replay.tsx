import { useEffect, useMemo, useRef, useState } from "react";
import { Load, Sheet } from "@/components/ui";
import { number, useApi } from "@/lib/api";

type Segment = { t0: number; t1: number; kind: string; path: string[]; task: number | null; battery: number };
type Vehicle = { id: number; start: { node: string; battery: number }; segments: Segment[] };
type Trace = { policy: string; seed: number; engine: string; window: [number, number]; vehicles: Vehicle[]; tasks: any[]; metrics: any };

const DOING: Record<string, string> = { EMPTY: "Driving to pickup", LOADED: "Carrying a load", TO_CHARGER: "Driving to the charger", DOCK_WAIT: "Waiting for a dock", PICK: "Loading", DROP: "Unloading", CHARGE: "Charging", IDLE: "Idle" };
const SPEEDS = [30, 120, 600];
const clock = (s: number) => { const t = Math.max(0, Math.floor(s)); return `${Math.floor(t / 3600)}:${String(Math.floor(t / 60) % 60).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`; };

/** What one vehicle was doing at time t, read from the simulator's own record of the run. */
function stateAt(v: Vehicle, t: number) {
  let node = v.start.node, battery = v.start.battery;
  for (const s of v.segments) {
    if (t < s.t0) break;
    if (t < s.t1) {
      const f = s.t1 > s.t0 ? (t - s.t0) / (s.t1 - s.t0) : 1;
      return { kind: s.kind, path: s.path, f, task: s.task, battery: battery + (s.battery - battery) * f };
    }
    node = s.path[s.path.length - 1]; battery = s.battery;
  }
  return { kind: "IDLE", path: [node], f: 1, task: null, battery };
}

/** Replays one seed of a saved run on the floor map. Positions come from the simulator's trace, step by step. */
export function Replay({ runId, policies, seeds, stations, aisles }: { runId: number; policies: string[]; seeds: number[]; stations: any[]; aisles: any[] }) {
  const [policy, setPolicy] = useState(policies[policies.length - 1]);
  const [seed, setSeed] = useState(seeds[0]);
  const trace = useApi<Trace>(`/ft/api/v1/simulations/${runId}/trace?${new URLSearchParams({ policy, seed: String(seed) })}`);
  return (
    <Sheet title="Replay one seed" note="Vehicle positions, charge and queue below are read from the simulator's record of this run, not drawn by hand. Choose a rule and a seed; the clock is simulated shift time." action={
      <span className="flex gap-2">
        <select aria-label="Rule to replay" className="input w-auto" value={policy} onChange={(e) => setPolicy(e.target.value)}>{policies.map((p) => <option key={p}>{p}</option>)}</select>
        <select aria-label="Seed to replay" className="input w-auto" value={seed} onChange={(e) => setSeed(Number(e.target.value))}>{seeds.map((s) => <option key={s} value={s}>Seed {s}</option>)}</select>
      </span>}>
      <Load from={trace}>{(t) => <Player key={`${t.policy}-${t.seed}`} trace={t} stations={stations} aisles={aisles} />}</Load>
    </Sheet>
  );
}

function Player({ trace, stations, aisles }: { trace: Trace; stations: any[]; aisles: any[] }) {
  const end = trace.window[1];
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(SPEEDS[1]);
  const last = useRef<number | null>(null);
  useEffect(() => {
    if (!playing) { last.current = null; return; }
    let frame = 0;
    const tick = (now: number) => {
      const dt = last.current === null ? 0 : (now - last.current) / 1000;
      last.current = now;
      setT((x) => { const next = Math.min(end, x + dt * speed); if (next >= end) setPlaying(false); return next; });
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, speed, end]);

  const xs = stations.map((s) => s.x_m), ys = stations.map((s) => s.y_m);
  const scale = 6, pad = 46, minX = Math.min(...xs), minY = Math.min(...ys);
  const W = (Math.max(...xs) - minX) * scale + pad * 2, H = (Math.max(...ys) - minY) * scale + pad * 2;
  const by = useMemo(() => Object.fromEntries(stations.map((s) => [s.code, s])), [stations]);
  const at = (code: string) => [pad + (by[code].x_m - minX) * scale, pad + (by[code].y_m - minY) * scale];
  /** A point a share f of the way along a path of stations, by straight-line length on the map. */
  const along = (path: string[], f: number) => {
    if (path.length === 1) return at(path[0]);
    const pts = path.map(at), lens = pts.slice(1).map((p, i) => Math.hypot(p[0] - pts[i][0], p[1] - pts[i][1]));
    let left = f * lens.reduce((a, b) => a + b, 0);
    for (let i = 0; i < lens.length; i++) {
      if (left <= lens[i] || i === lens.length - 1) { const g = lens[i] ? Math.min(1, left / lens[i]) : 1; return [pts[i][0] + (pts[i + 1][0] - pts[i][0]) * g, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * g]; }
      left -= lens[i];
    }
    return pts[pts.length - 1];
  };
  const now = trace.vehicles.map((v) => ({ id: v.id, ...stateAt(v, t) }));
  const waiting = trace.tasks.filter((x) => x.created <= t && (x.assigned === null || x.assigned > t)).length;
  const open = trace.tasks.filter((x) => x.created <= t && (x.completed === null || x.completed > t)).length;
  const done = trace.tasks.filter((x) => x.completed !== null && x.completed <= t).length;
  const late = trace.tasks.filter((x) => x.due <= t && (x.completed === null || x.completed > x.due)).length;
  const fill: Record<string, string> = { LOADED: "var(--color-primary)", PICK: "var(--color-primary)", DROP: "var(--color-primary)", CHARGE: "var(--color-warn)", TO_CHARGER: "var(--color-warn)" };
  return (
    <div className="p-3">
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <button className="btn btn-main w-20" onClick={() => { if (t >= end) setT(0); setPlaying(!playing); }}>{playing ? "Pause" : "Play"}</button>
        <button className="btn" onClick={() => { setPlaying(false); setT(0); }}>Reset</button>
        <label className="flex items-center gap-1.5">Speed<select aria-label="Replay speed" className="input w-auto" value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>{SPEEDS.map((s) => <option key={s} value={s}>{s}×</option>)}</select></label>
        <input aria-label="Simulated time" type="range" min={0} max={end} step={1} value={t} onChange={(e) => setT(Number(e.target.value))} className="w-56" />
        <span role="timer" aria-live="off" className="font-mono">{clock(t)} of {clock(end)}</span>
        <span className="text-muted">{trace.policy}, seed {trace.seed}{t < trace.window[0] ? ", warm-up (not counted)" : ""}</span>
      </div>
      <dl className="mb-2 flex flex-wrap gap-x-6 text-sm">
        {[["Waiting for a vehicle", waiting], ["Open requests", open], ["Delivered so far", done], ["Overdue so far", late]].map(([k, v]) => <div key={k} className="flex gap-1.5"><dt className="text-muted">{k}</dt><dd className="font-semibold">{v}</dd></div>)}
      </dl>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Floor map at ${clock(t)}: ${now.map((v) => `vehicle ${v.id} ${DOING[v.kind].toLowerCase()}`).join("; ")}`} className="mx-auto block w-full max-w-[52rem]">
        {aisles.map((a) => { const [x1, y1] = at(a.from), [x2, y2] = at(a.to); return <line key={`${a.from}-${a.to}`} x1={x1} y1={y1} x2={x2} y2={y2} stroke="var(--color-control)" strokeWidth={6} strokeLinecap="round" />; })}
        {stations.map((s) => { const [x, y] = at(s.code); return <g key={s.code}><rect x={x - 30} y={y - 12} width={60} height={24} rx={4} fill="var(--color-surface)" stroke="var(--color-control)" /><text x={x} y={y + 4} textAnchor="middle" fontSize="10" fill="var(--color-ink)">{s.code}</text></g>; })}
        {now.map((v, i) => { const [x, y] = along(v.path, v.f); const dy = v.kind === "IDLE" || v.kind === "CHARGE" || v.kind === "DOCK_WAIT" ? 20 + (i % 3) * 4 : 0; return (
          <g key={v.id} transform={`translate(${x + (i % 3 - 1) * 9},${y + dy})`}>
            <circle r={9} fill={fill[v.kind] ?? "var(--color-surface)"} stroke="var(--color-primary)" strokeWidth={2} />
            <text y={3.5} textAnchor="middle" fontSize="9" fontWeight="700" fill={fill[v.kind] ? "var(--color-surface)" : "var(--color-primary)"}>{v.id}</text>
          </g>); })}
      </svg>
      <p className="mt-1 text-xs text-muted">Filled circle: carrying, loading or unloading (blue), or charging (amber). Open circle: empty or idle. Vehicles at one station are drawn side by side.</p>
      <table className="grid-table mt-3">
        <thead><tr><th>Vehicle</th><th>Doing</th><th>Where</th><th>Request</th><th className="num">Charge</th></tr></thead>
        <tbody>{now.map((v) => <tr key={v.id}><td>{trace.policy === "MANUAL" ? `Person ${v.id}` : `Vehicle ${v.id}`}</td><td>{DOING[v.kind]}</td>
          <td>{v.path.length > 1 ? `${v.path[0]} to ${v.path[v.path.length - 1]}` : v.path[0]}</td><td>{v.task ?? "–"}</td>
          <td className="num">{trace.policy === "MANUAL" ? "–" : `${number(v.battery * 100, 0)}%`}</td></tr>)}</tbody>
      </table>
    </div>
  );
}

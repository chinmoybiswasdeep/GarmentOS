import { useState } from "react";

type Row = { month: string; on_time: number; late: number };
const label = (m: string, long = false) => new Date(`${m}-01T00:00:00`).toLocaleDateString("en-GB", long ? { month: "long", year: "numeric" } : { month: "short" });

/** Shipped orders per month, stacked by whether they left on time. */
export function DeliveryChart({ rows }: { rows: Row[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const W = 720, H = 210, left = 34, bottom = 22, top = 8;
  const peak = Math.max(1, ...rows.map((r) => r.on_time + r.late));
  const step = [5, 10, 20, 25, 50, 100, 200, 500, 1000].find((s) => peak / s <= 4) ?? 2000;
  const ceiling = Math.ceil(peak / step) * step;
  const y = (v: number) => top + (H - top - bottom) * (1 - v / ceiling);
  const slot = (W - left) / rows.length, bar = Math.min(26, slot * 0.6);
  const shown = hover === null ? null : rows[hover];
  return (
    <div className="p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
        <ul className="flex gap-4 text-xs text-muted">
          <li><span className="mr-1.5 inline-block size-2.5 rounded-xs" style={{ background: "var(--series-1)" }} />On time</li>
          <li><span className="mr-1.5 inline-block size-2.5 rounded-xs" style={{ background: "var(--series-3)" }} />Late</li>
        </ul>
        <button className="link text-xs" aria-pressed={table} onClick={() => setTable(!table)}>{table ? "Show chart" : "Show table"}</button>
      </div>
      {table ? (
        <table className="grid-table"><thead><tr><th>Month</th><th className="num">On time</th><th className="num">Late</th></tr></thead>
          <tbody>{rows.map((r) => <tr key={r.month}><td>{label(r.month, true)}</td><td className="num">{r.on_time}</td><td className="num">{r.late}</td></tr>)}</tbody></table>
      ) : (
        <div className="relative">
          <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Orders shipped on time and late in each of the last 12 months" className="block w-full">
            {Array.from({ length: ceiling / step + 1 }, (_, i) => i * step).map((v) => (
              <g key={v}><line x1={left} x2={W} y1={y(v)} y2={y(v)} stroke="var(--color-line)" /><text x={left - 6} y={y(v) + 4} textAnchor="end" fontSize="11" fill="var(--color-muted)">{v}</text></g>
            ))}
            {rows.map((r, i) => {
              const x = left + slot * i + (slot - bar) / 2, split = y(r.on_time), gap = r.late && r.on_time ? 2 : 0;
              return (
                <g key={r.month} opacity={hover === null || hover === i ? 1 : 0.45}>
                  <path d={column(x, bar, y(0), split, r.late === 0)} fill="var(--series-1)" />
                  {r.late > 0 && <path d={column(x, bar, split - gap, y(r.on_time + r.late), true)} fill="var(--series-3)" />}
                  <text x={x + bar / 2} y={H - 6} textAnchor="middle" fontSize="11" fill="var(--color-muted)">{label(r.month)}</text>
                  <rect x={left + slot * i} y={0} width={slot} height={H} fill="transparent" onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} />
                </g>
              );
            })}
          </svg>
          {shown && <div className="pointer-events-none absolute top-0 rounded border border-line bg-surface px-2.5 py-1.5 text-xs shadow-sm"
            style={hover! > rows.length / 2 ? { right: `${100 - (100 * (left + slot * hover!)) / W}%` } : { left: `${(100 * (left + slot * (hover! + 1))) / W}%` }}>
            <p className="font-medium">{label(shown.month, true)}</p><p className="tabular-nums">{shown.on_time} on time, {shown.late} late</p></div>}
        </div>
      )}
    </div>
  );
}

function column(x: number, w: number, base: number, end: number, round: boolean) {
  const r = round ? Math.min(4, Math.max(0, base - end)) : 0;
  return `M${x} ${base}V${end + r}Q${x} ${end} ${x + r} ${end}H${x + w - r}Q${x + w} ${end} ${x + w} ${end + r}V${base}Z`;
}

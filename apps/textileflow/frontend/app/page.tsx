"use client";
import Link from "next/link";
import { DeliveryChart } from "@/components/delivery-chart";
import { Empty, Heading, Load, Sheet, Tag } from "@/components/ui";
import { date, number, useApi, words } from "@/lib/api";

const STAGES = ["DRAFT", "VALIDATION_REQUIRED", "APPROVAL_PENDING", "APPROVED", "MATERIAL_PENDING", "PRODUCTION_READY", "IN_PRODUCTION", "QUALITY_CONTROL", "PACKAGING", "READY_TO_SHIP"];

export default function Overview() {
  const dashboard = useApi("/dashboard");
  return (
    <>
      <Heading title="Overview" note="Select a figure to see the records behind it." />
      <Load from={dashboard}>{(d) => (
        <>
          <ul className="mb-4 grid grid-cols-2 gap-px overflow-hidden rounded border border-line bg-line lg:grid-cols-4">
            {d.metrics.map((m: any) => (
              <li key={m.key} className="flex flex-col bg-sheet p-3.5">
                <Link href={m.drilldown} className="group block">
                  <span className="text-dim group-hover:underline">{m.label}</span>
                  <span className="mt-0.5 block text-2xl font-semibold tabular-nums">{m.value === null ? "No data" : m.unit === "percent" ? `${number(m.value, 1)}%` : number(m.value)}</span>
                  <span className="text-xs text-dim">{m.detail ?? m.time_range}</span>
                </Link>
                <details className="mt-auto pt-2 text-xs text-dim">
                  <summary className="cursor-pointer">Definition</summary>
                  <p className="mt-1">{m.definition}</p>
                  <p className="mt-1"><b className="font-medium">Calculation:</b> {m.calculation}</p>
                  <p className="mt-1"><b className="font-medium">Source:</b> {m.source}</p>
                  <p className="mt-1"><b className="font-medium">Period:</b> {m.time_range}</p>
                </details>
              </li>
            ))}
          </ul>
          <div className="grid gap-4 xl:grid-cols-[3fr_2fr]">
            <Sheet title="Orders shipped per month" note="Last 12 months. The first and last months are partial."><DeliveryChart rows={d.delivery_by_month} /></Sheet>
            <Sheet title="Active orders by stage">
              <table className="grid-table"><tbody>
                {STAGES.map((s) => { const n = d.status_counts.find((x: any) => x.status === s)?.orders ?? 0; return (
                  <tr key={s} className={n ? "" : "text-dim"}><td className="py-1.5!">{n ? <Link className="link" href={`/orders?status=${s}`}>{words(s)}</Link> : words(s)}</td><td className="num py-1.5!">{n}</td></tr>); })}
              </tbody></table>
            </Sheet>
          </div>
          <Sheet title="Active orders due within 30 days or overdue" note="Earliest delivery date first, up to 8 orders" action={<Link className="link" href="/orders?view=open&sort=delivery">All active orders</Link>}>
            {d.attention.length ? <table className="grid-table">
              <thead><tr><th>Order</th><th>Buyer</th><th>Status</th><th>Delivery date</th><th>Time left</th></tr></thead>
              <tbody>{d.attention.map((o: any) => (
                <tr key={o.id}><td><Link className="link" href={`/orders/${o.id}`}>{o.order_no}</Link></td><td>{o.buyer}</td><td><Tag value={o.status} /></td><td>{date(o.delivery_date)}</td>
                  <td className={o.days_left < 0 ? "font-medium text-bad" : ""}>{o.days_left < 0 ? `${-o.days_left} ${o.days_left === -1 ? "day" : "days"} overdue` : `${o.days_left} ${o.days_left === 1 ? "day" : "days"}`}</td></tr>))}</tbody>
            </table> : <Empty>No active order is due in the next 30 days.</Empty>}
          </Sheet>
        </>
      )}</Load>
    </>
  );
}

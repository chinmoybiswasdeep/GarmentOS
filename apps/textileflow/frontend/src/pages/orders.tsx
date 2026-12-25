import { ExportLink } from "@/components/figures";
import { Link, useNavigate, useSearchParams } from "react-router";
import { Suspense, useEffect, useState } from "react";
import { useUser } from "@/components/shell";
import { Empty, Heading, Load, Loading, Pager, Sheet, Tag, useSettled } from "@/components/ui";
import { date, money, number, type Paged, useApi, words } from "@/lib/api";

const STATUSES = ["DRAFT", "VALIDATION_REQUIRED", "APPROVAL_PENDING", "APPROVED", "MATERIAL_PENDING", "PRODUCTION_READY", "IN_PRODUCTION", "QUALITY_CONTROL", "PACKAGING", "READY_TO_SHIP", "SHIPPED", "COMPLETED", "CANCELLED"];

function Orders() {
  const user = useUser();
  const navigate = useNavigate();
  const params = useSearchParams()[0];
  const [search, setSearch] = useState(params.get("q") ?? "");
  const settled = useSettled(search);
  function set(changes: Record<string, string>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries({ page: "", ...changes })) v ? next.set(k, v) : next.delete(k);
    navigate(`/orders?${next}`, { replace: true, preventScrollReset: true });
  }
  useEffect(() => { if (settled !== (params.get("q") ?? "")) set({ q: settled }); }, [settled]);
  const orders = useApi<Paged<any>>(`/orders?${params}`);
  return (
    <>
      <Heading title="Orders" note="Purchase orders received from buyers">
        <ExportLink kind="orders">Download orders (CSV)</ExportLink>
        {user.permissions.includes("order.write") && <><Link className="btn" to="/documents">Upload a purchase order</Link><Link className="btn btn-main" to="/orders/new">New order</Link></>}
      </Heading>
      <div className="mb-3 flex flex-wrap gap-2">
        <input type="search" aria-label="Search by order, reference or buyer" placeholder="Order, reference or buyer" className="input max-w-64" value={search} onChange={(e) => setSearch(e.target.value)} />
        <select aria-label="Group" className="input w-auto" value={params.get("view") ?? ""} onChange={(e) => set({ view: e.target.value })}>
          <option value="">All orders</option><option value="open">Active</option><option value="overdue">Overdue</option><option value="in_production">In production</option><option value="shipped">Shipped</option>
        </select>
        <select aria-label="Status" className="input w-auto" value={params.get("status") ?? ""} onChange={(e) => set({ status: e.target.value })}>
          <option value="">Any status</option>{STATUSES.map((s) => <option key={s} value={s}>{words(s)}</option>)}
        </select>
        <select aria-label="Sort" className="input w-auto" value={params.get("sort") ?? "newest"} onChange={(e) => set({ sort: e.target.value })}>
          <option value="newest">Newest first</option><option value="delivery">Delivery date</option>
        </select>
      </div>
      <Load from={orders}>{(d) => (
        <Sheet>
          {d.items.length ? <table className="grid-table">
            <thead><tr><th>Order</th><th>Buyer</th><th>Buyer reference</th><th>Status</th><th>Delivery date</th><th className="num">Pieces</th><th className="num">Value</th></tr></thead>
            <tbody>{d.items.map((o) => (
              <tr key={o.id}><td className="whitespace-nowrap"><Link className="link" to={`/orders/${o.id}`}>{o.order_no}</Link></td><td>{o.buyer}</td><td>{o.buyer_po_ref}</td><td><Tag value={o.status} /></td>
                <td className="whitespace-nowrap">{date(o.delivery_date)}{o.overdue && <span className="ml-1.5 text-xs font-medium text-bad">Overdue</span>}</td><td className="num">{number(o.quantity)}</td><td className="num">{money(o.value, o.currency)}</td></tr>))}</tbody>
          </table> : <Empty>No order matches these filters.</Empty>}
          <Pager {...d} go={(p) => set({ page: String(p) })} />
        </Sheet>
      )}</Load>
    </>
  );
}
export default function Page() { return <Suspense fallback={<Loading />}><Orders /></Suspense>; }

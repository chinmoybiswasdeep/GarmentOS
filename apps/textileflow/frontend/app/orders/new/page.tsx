"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useUser } from "@/components/shell";
import { Field, Heading, Load, Problem, Sheet, useSettled } from "@/components/ui";
import { api, type ApiError, money, type Paged, useApi } from "@/lib/api";

type Line = { sku_id: number; code: string; quantity: string; unit_price: string };

export default function NewOrder() {
  const user = useUser();
  const router = useRouter();
  const buyers = useApi<Paged<any>>("/buyers?size=100");
  const [form, setForm] = useState({ buyer_id: "", buyer_po_ref: "", order_date: user.today, delivery_date: "" });
  const [lines, setLines] = useState<Line[]>([]);
  const [search, setSearch] = useState("");
  const [productId, setProductId] = useState<number | null>(null);
  const products = useApi<Paged<any>>(`/products?size=8&q=${encodeURIComponent(useSettled(search))}`);
  const product = useApi<any>(productId ? `/products/${productId}` : null);
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState(false);
  const buyer = buyers.data?.items.find((b) => String(b.id) === form.buyer_id);
  const total = lines.reduce((sum, l) => sum + Number(l.quantity) * Number(l.unit_price), 0);
  const fieldError = (name: string) => error?.detail?.fields?.[name];
  const change = (i: number, patch: Partial<Line>) => setLines(lines.map((l, n) => (n === i ? { ...l, ...patch } : l)));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      const order = await api("/orders", { ...form, buyer_id: Number(form.buyer_id), currency: buyer.currency,
        lines: lines.map((l) => ({ sku_id: l.sku_id, quantity: Number(l.quantity), unit_price: l.unit_price })) });
      router.push(`/orders/${order.id}`);
    } catch (err) { setError(err as ApiError); setBusy(false); }
  }
  return (
    <form onSubmit={submit}>
      <Heading title="New order" note="The order is saved as a draft. It needs approval before material is reserved." />
      <Load from={buyers}>{(b) => (
        <Sheet title="Order details"><div className="grid gap-x-4 p-3 sm:grid-cols-2">
          <Field label="Buyer" hint={buyer && `Orders in ${buyer.currency}`}>{(p) => <select {...p} required className="input" value={form.buyer_id} onChange={(e) => setForm({ ...form, buyer_id: e.target.value })}>
            <option value="">Choose a buyer</option>{b.items.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select>}</Field>
          <Field label="Buyer reference" error={fieldError("buyer_po_ref")}>{(p) => <input {...p} required maxLength={100} className="input" value={form.buyer_po_ref} onChange={(e) => setForm({ ...form, buyer_po_ref: e.target.value })} />}</Field>
          <Field label="Order date">{(p) => <input {...p} type="date" required className="input" value={form.order_date} onChange={(e) => setForm({ ...form, order_date: e.target.value })} />}</Field>
          <Field label="Delivery date">{(p) => <input {...p} type="date" required min={form.order_date} className="input" value={form.delivery_date} onChange={(e) => setForm({ ...form, delivery_date: e.target.value })} />}</Field>
        </div></Sheet>
      )}</Load>
      <Sheet title="Add items" note="Choose a product, then a colour and size"><div className="p-3">
        <input type="search" aria-label="Search products" placeholder="Search products" className="input max-w-72" value={search} onChange={(e) => setSearch(e.target.value)} />
        <div className="mt-2 flex flex-wrap gap-2">{products.data?.items.map((p) => (
          <button type="button" key={p.id} aria-pressed={productId === p.id} className={`btn ${productId === p.id ? "border-indigo! bg-wash" : ""}`} onClick={() => setProductId(p.id)}>{p.code} {p.category}</button>))}</div>
        {product.data && <div className="mt-3 flex flex-wrap gap-2 border-t border-line pt-3">{product.data.skus.map((s: any) => (
          <button type="button" key={s.id} className="btn" disabled={lines.some((l) => l.sku_id === s.id)} onClick={() => setLines([...lines, { sku_id: s.id, code: s.code, quantity: "100", unit_price: product.data.list_price_usd ? Number(product.data.list_price_usd).toFixed(2) : "" }])}>Add {s.color}, {s.size}</button>))}</div>}
      </div></Sheet>
      {lines.length > 0 && <Sheet title="Order lines" note={buyer && buyer.currency !== "USD" ? `Prices start from the USD list price. Enter them in ${buyer.currency}.` : undefined}>
        <table className="grid-table"><thead><tr><th>SKU</th><th>Quantity</th><th>Unit price</th><th className="num">Amount</th><th /></tr></thead>
          <tbody>{lines.map((l, i) => (
            <tr key={l.sku_id}><td className="pt-3.5!">{l.code}</td>
              <td><input aria-label={`Quantity of ${l.code}`} type="number" min={1} step={1} required className="input w-28" value={l.quantity} onChange={(e) => change(i, { quantity: e.target.value })} /></td>
              <td><input aria-label={`Unit price of ${l.code}`} type="number" min={0} step="0.0001" required className="input w-28" value={l.unit_price} onChange={(e) => change(i, { unit_price: e.target.value })} /></td>
              <td className="num pt-3.5!">{money(Number(l.quantity) * Number(l.unit_price), buyer?.currency ?? "")}</td>
              <td><button type="button" className="btn" onClick={() => setLines(lines.filter((_, n) => n !== i))}>Remove</button></td></tr>))}</tbody></table>
      </Sheet>}
      {error && <Problem error={error} />}
      <div className="mt-4 flex items-center justify-end gap-4"><span className="font-medium">Total {money(total, buyer?.currency ?? "")}</span>
        <button className="btn btn-main" disabled={busy || !lines.length}>{busy ? "Saving…" : "Save draft"}</button></div>
    </form>
  );
}

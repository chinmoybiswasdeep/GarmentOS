"use client";
import Link from "next/link";
import { useState } from "react";
import { SimpleList } from "@/components/simple-list";
import { Dialog, Heading, Load } from "@/components/ui";
import { number, useApi, words } from "@/lib/api";

export default function Catalogue() {
  const [tab, setTab] = useState<"buyers" | "products">("buyers");
  const [open, setOpen] = useState<number>();
  return (
    <>
      <Heading title="Buyers and products" />
      <div className="mb-3 flex gap-2">{(["buyers", "products"] as const).map((t) => <button key={t} aria-pressed={tab === t} className={`btn ${tab === t ? "border-indigo! bg-wash" : ""}`} onClick={() => setTab(t)}>{words(t)}</button>)}</div>
      {tab === "buyers" ? <SimpleList key="b" path="/buyers" search="Buyer name or code" columns={[{ label: "Buyer", cell: (b) => <><Link className="link" href={`/orders?q=${encodeURIComponent(b.name)}`}>{b.name}</Link> <span className="text-dim">{b.code}</span></> }, { label: "Country", cell: (b) => b.country }, { label: "Currency", cell: (b) => b.currency },
        { label: "Payment terms", num: true, cell: (b) => `${b.payment_terms_days} days` }, { label: "Active orders", num: true, cell: (b) => number(b.open_orders) }, { label: "All orders", num: true, cell: (b) => number(b.orders) }]} />
        : <SimpleList key="p" path="/products" search="Product name or code" columns={[{ label: "Product", cell: (p) => <button className="link cursor-pointer" onClick={() => setOpen(p.id)}>{p.code}</button> }, { label: "Category", cell: (p) => p.category }, { label: "Standard minutes", num: true, cell: (p) => number(p.standard_minutes, 2) }, { label: "List price (USD)", num: true, cell: (p) => number(p.list_price_usd, 2) }]} />}
      {open && <Product id={open} close={() => setOpen(undefined)} />}
    </>
  );
}

function Product({ id, close }: { id: number; close: () => void }) {
  const product = useApi<any>(`/products/${id}`);
  return <Dialog title="Product" onClose={close}><Load from={product}>{(p) => <>
    <p className="font-medium">{p.name}</p><dl className="my-3 grid grid-cols-2 gap-1 [&_dt]:text-dim">{Object.entries(p.specification).map(([k, v]) => <div key={k} className="contents"><dt>{words(k)}</dt><dd>{String(v)}</dd></div>)}</dl>
    <h3 className="font-semibold">Bill of materials, per piece</h3><table className="grid-table"><tbody>{p.bom.map((b: any) => <tr key={b.material}><td>{b.name}</td><td className="num">{number(b.qty_per_unit, 3)} {b.uom}</td><td className="num">+{number(b.wastage_rate * 100)}% waste</td></tr>)}</tbody></table>
    <h3 className="mt-3 font-semibold">Variants</h3><p>{p.skus.map((s: any) => `${s.color} ${s.size}`).join(", ")}</p></>}</Load>
    <div className="mt-4 flex justify-end"><button className="btn" onClick={close}>Close</button></div></Dialog>;
}

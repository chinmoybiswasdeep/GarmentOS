"use client";
import { SimpleList } from "@/components/simple-list";
import { Heading } from "@/components/ui";
import { number, words } from "@/lib/api";

const percent = (v: any) => (v === null ? "–" : `${number(v, 1)}%`);
export default function Suppliers() {
  return <><Heading title="Suppliers" note="Calculated from recorded deliveries. These figures show what happened, not why." />
    <SimpleList path="/suppliers" search="Supplier name or code" columns={[{ label: "Supplier", cell: (s) => <><span className="font-medium">{s.name}</span> <span className="text-dim">{s.code}</span></> }, { label: "Country", cell: (s) => s.country }, { label: "Supplies", cell: (s) => words(s.category) },
      { label: "Deliveries", num: true, cell: (s) => number(s.receipts) }, { label: "On time", num: true, cell: (s) => percent(s.on_time_percent) }, { label: "Rejected on arrival", num: true, cell: (s) => percent(s.rejected_percent) }]} /></>;
}

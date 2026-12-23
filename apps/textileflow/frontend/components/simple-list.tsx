"use client";
import { type ReactNode, useState } from "react";
import { type Paged, useApi } from "@/lib/api";
import { Empty, Load, Pager, Sheet, useSettled } from "./ui";

export type Column = { label: string; num?: boolean; cell: (row: any) => ReactNode };

export function SimpleList({ path, columns, title, note, search }: { path: string; columns: Column[]; title?: string; note?: string; search?: string }) {
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const settled = useSettled(q);
  const rows = useApi<Paged<any>>(`${path}?page=${page}${search ? `&q=${encodeURIComponent(settled)}` : ""}`);
  return (
    <>
      {search && <input type="search" aria-label={search} placeholder={search} className="input mb-3 max-w-64" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />}
      <Load from={rows}>{(d) => <Sheet title={title} note={note}>
        {d.items.length ? <table className="grid-table"><thead><tr>{columns.map((c) => <th key={c.label} className={c.num ? "num" : ""}>{c.label}</th>)}</tr></thead>
          <tbody>{d.items.map((r) => <tr key={r.id}>{columns.map((c) => <td key={c.label} className={c.num ? "num" : ""}>{c.cell(r)}</td>)}</tr>)}</tbody></table> : <Empty>Nothing matches.</Empty>}
        <Pager {...d} go={setPage} /></Sheet>}</Load>
    </>
  );
}

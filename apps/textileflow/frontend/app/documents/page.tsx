"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { useUser } from "@/components/shell";
import { Empty, Heading, Load, Pager, Problem, Sheet, Tag } from "@/components/ui";
import { api, type ApiError, dateTime, type Paged, useApi, words } from "@/lib/api";

const METHODS: Record<string, string> = { "pdf-text": "PDF text", spreadsheet: "Spreadsheet", csv: "CSV", text: "Text", ocr: "OCR", none: "–" };

export default function Documents() {
  const user = useUser();
  const router = useRouter();
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const documents = useApi<Paged<any>>(`/documents?page=${page}${status ? `&status=${status}` : ""}`);
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError>();
  async function upload(file?: File) {
    if (!file) return;
    setBusy(true);
    setError(undefined);
    const body = new FormData();
    body.append("file", file);
    try { router.push(`/documents/${(await api("/documents", body)).id}`); }
    catch (err) { setError(err as ApiError); setBusy(false); if (input.current) input.current.value = ""; }
  }
  return (
    <>
      <Heading title="Documents" note="Upload a buyer's purchase order, check what was read, then send it for approval." />
      {user.permissions.includes("document.write") && <div className="sheet mb-4 border-dashed! p-5 text-center" onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); upload(e.dataTransfer.files[0]); }}>
        <label className={`btn btn-main focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-indigo ${busy ? "pointer-events-none opacity-50" : ""}`}>{busy ? "Reading the document…" : "Choose a file"}
          <input ref={input} type="file" className="sr-only" disabled={busy} accept=".pdf,.csv,.xlsx,.png,.jpg,.jpeg,.txt" onChange={(e) => upload(e.target.files?.[0])} /></label>
        <p className="mt-2 text-dim">or drop it here. PDF, CSV, XLSX, PNG, JPEG or TXT, up to 10 MB.</p>
      </div>}
      {error && <div className="mb-4"><Problem error={error} />{error.detail?.document_id && <Link className="link mt-1 inline-block" href={`/documents/${error.detail.document_id}`}>Open the existing document</Link>}</div>}
      <select aria-label="Status" className="input mb-3 w-auto" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
        <option value="">Any status</option>{["NEEDS_REVIEW", "APPROVAL_PENDING", "COMMITTED", "REJECTED", "FAILED", "STORED"].map((s) => <option key={s} value={s}>{words(s)}</option>)}</select>
      <Load from={documents}>{(d) => <Sheet>
        {d.items.length ? <table className="grid-table"><thead><tr><th>File</th><th>Type</th><th>Status</th><th>Read with</th><th>Uploaded by</th><th>Uploaded</th></tr></thead>
          <tbody>{d.items.map((x) => <tr key={x.id}><td><Link className="link" href={`/documents/${x.id}`}>{x.filename}</Link></td><td>{words(x.doc_type)}</td><td><Tag value={x.status} /></td><td>{METHODS[x.method]}</td><td>{x.uploaded_by}</td><td className="whitespace-nowrap">{dateTime(x.uploaded_at)}</td></tr>)}</tbody></table>
          : <Empty>{status ? "No document has this status." : "No documents yet. Sample files are in datasets/synthetic/medium/documents."}</Empty>}
        <Pager {...d} go={setPage} /></Sheet>}</Load>
    </>
  );
}

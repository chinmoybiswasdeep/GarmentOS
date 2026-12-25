import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router";
import { ApiError, words } from "@/lib/api";

const TONES: Record<string, string> = {
  good: "bg-good-wash text-good", warn: "bg-warn-wash text-warn", bad: "bg-bad-wash text-bad", info: "bg-info-wash text-info", plain: "bg-surface-muted text-muted",
};
const STATUS: Record<string, keyof typeof TONES> = {
  DRAFT: "plain", VALIDATION_REQUIRED: "warn", APPROVAL_PENDING: "warn", APPROVED: "good", MATERIAL_PENDING: "warn", PRODUCTION_READY: "info",
  IN_PRODUCTION: "info", QUALITY_CONTROL: "info", PACKAGING: "info", READY_TO_SHIP: "info", SHIPPED: "good", COMPLETED: "good", CANCELLED: "bad",
  NEEDS_REVIEW: "warn", COMMITTED: "good", REJECTED: "bad", FAILED: "bad", STORED: "plain", PENDING: "warn", CHANGES_REQUESTED: "warn", STALE: "bad",
  VALID: "good", UNCERTAIN: "warn", MISSING: "bad", INVALID: "bad",
  RUNNING: "info", AWAITING_APPROVAL: "warn", INSUFFICIENT_EVIDENCE: "warn",
};
export const Tag = ({ value, tone }: { value: string; tone?: keyof typeof TONES }) => (
  <span className={`inline-block rounded-sm px-1.5 py-0.5 text-xs font-medium whitespace-nowrap ${TONES[tone ?? STATUS[value] ?? "plain"]}`}>{words(value)}</span>
);

export const Heading = ({ title, note, children }: { title: string; note?: ReactNode; children?: ReactNode }) => (
  <header className="mb-4 flex flex-wrap items-end justify-between gap-3">
    <div><h1 className="text-2xl font-semibold tracking-tight">{title}</h1>{note && <p className="mt-0.5 text-muted">{note}</p>}</div>
    {children && <div className="flex flex-wrap gap-2">{children}</div>}
  </header>
);

export const Sheet = ({ title, note, children, action }: { title?: string; note?: string; children: ReactNode; action?: ReactNode }) => (
  <section className="sheet mb-4 min-w-0">
    {title && <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-3 py-2.5">
      <div><h2 className="text-base font-semibold">{title}</h2>{note && <p className="text-xs text-muted">{note}</p>}</div>{action}
    </div>}
    <div className="overflow-x-auto">{children}</div>
  </section>
);

export const Problem = ({ error, retry }: { error: ApiError; retry?: () => void }) => (
  <div role="alert" className="rounded-control border border-bad/40 bg-bad-wash p-3 text-bad">
    <p className="font-medium">{error.message}</p>
    {error.status === 403 && <p className="mt-1 text-sm">Ask an administrator if your work needs it.</p>}
    {error.status >= 500 && error.correlationId && <p className="mt-1 text-xs">Reference: {error.correlationId}</p>}
    {retry && error.status !== 403 && <button className="btn mt-2" onClick={retry}>Try again</button>}
  </div>
);
export const Loading = () => <p role="status" className="p-6 text-center text-muted">Loading…</p>;
export const NotFound = () => (
  <div className="p-6"><h1 className="mb-2 text-2xl font-semibold tracking-tight">Page not found</h1><p className="text-muted">There is nothing at this address. <Link className="link" to="/">Go to the overview</Link></p></div>
);
export const Empty = ({ children }: { children: ReactNode }) => <p className="p-6 text-center text-muted">{children}</p>;

export function Load<T>({ from, children }: { from: { data?: T; error?: ApiError; loading: boolean; reload: () => void }; children: (data: T) => ReactNode }) {
  if (from.error) return <Problem error={from.error} retry={from.reload} />;
  if (!from.data) return <Loading />;
  return <div aria-busy={from.loading} className={from.loading ? "opacity-60" : ""}>{children(from.data)}</div>;
}

export function Pager({ page, size, total, go }: { page: number; size: number; total: number; go: (page: number) => void }) {
  const last = Math.max(1, Math.ceil(total / size));
  return (
    <nav aria-label="Pages" className="flex items-center justify-between gap-3 border-t border-line px-3 py-2 text-muted">
      <span className="tabular-nums">{total ? `${(page - 1) * size + 1}–${Math.min(total, page * size)} of ${total.toLocaleString("en-GB")}` : "No results"}</span>
      <span className="flex gap-2">
        <button className="btn" disabled={page <= 1} onClick={() => go(page - 1)}>Previous</button>
        <button className="btn" disabled={page >= last} onClick={() => go(page + 1)}>Next</button>
      </span>
    </nav>
  );
}

export function Field({ label, error, hint, children }: { label: string; error?: string; hint?: string; children: (props: { id: string; "aria-invalid"?: boolean; "aria-describedby"?: string }) => ReactNode }) {
  const id = useId();
  return (
    <div className="mb-3">
      <label htmlFor={id} className="mb-1 block font-medium">{label}</label>
      {children({ id, "aria-invalid": error ? true : undefined, "aria-describedby": error || hint ? `${id}-note` : undefined })}
      {(error || hint) && <p id={`${id}-note`} className={`mt-1 text-xs ${error ? "text-bad" : "text-muted"}`}>{error ?? hint}</p>}
    </div>
  );
}

export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => { ref.current?.showModal(); }, []);
  return (
    <dialog ref={ref} aria-labelledby={id} onClose={onClose} className={`m-auto ${wide ? "w-[min(52rem,calc(100vw-2rem))]" : "w-[min(34rem,calc(100vw-2rem))]"} rounded border border-line bg-surface p-5 backdrop:bg-ink/40`}>
      <h2 id={id} className="mb-3 text-lg font-semibold">{title}</h2>
      {children}
    </dialog>
  );
}

/** Confirm an action, optionally asking for a reason. Errors stay in the dialog so nothing typed is lost. */
export function Confirm({ title, body, label, bad, reason, onClose, run }: {
  title: string; body?: ReactNode; label: string; bad?: boolean; reason?: "required" | "optional"; onClose: () => void; run: (reason: string) => Promise<unknown>;
}) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError>();
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try { await run(text); onClose(); } catch (err) { setError(err as ApiError); setBusy(false); }
  }
  return (
    <Dialog title={title} onClose={onClose}>
      <form onSubmit={submit}>
        {body && <div className="mb-3 text-muted">{body}</div>}
        {reason && <Field label={reason === "required" ? "Reason" : "Comment (optional)"}>
          {(p) => <textarea {...p} className="input" rows={3} required={reason === "required"} minLength={reason === "required" ? 5 : undefined} value={text} onChange={(e) => setText(e.target.value)} />}
        </Field>}
        {error && <Problem error={error} />}
        <div className="mt-4 flex justify-end gap-2">
          <button type="button" className="btn" onClick={onClose}>Back</button>
          <button className={`btn ${bad ? "btn-bad" : "btn-main"}`} disabled={busy}>{busy ? "Working…" : label}</button>
        </div>
      </form>
    </Dialog>
  );
}

/** Wait until typing pauses, so each keystroke does not start a search. */
export function useSettled<T>(value: T, ms = 250) {
  const [settled, set] = useState(value);
  useEffect(() => { const t = setTimeout(() => set(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return settled;
}

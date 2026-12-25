import { useState } from "react";
import { api, type ApiError, queryClient } from "@/lib/api";
import { Confirm, Dialog, Field, Problem } from "./ui";

export type FieldSpec = {
  name: string;
  label: string;
  type?: "text" | "number" | "date" | "email" | "select";
  options?: { value: string | number; label: string }[];
  hint?: string;
  step?: string;
  optional?: boolean;
};

/**
 * A dialog that creates or edits one record. When editing, only changed fields are sent, so a field
 * someone else changed meanwhile is not overwritten with the old value shown here.
 */
export function RecordForm({ title, fields, initial = {}, path, method, onDone, remove }: {
  title: string;
  fields: FieldSpec[];
  initial?: Record<string, any>;
  path: string;
  method: "POST" | "PATCH";
  onDone: () => void;
  remove?: { label: string; path: string; body: string };
}) {
  const [values, setValues] = useState<Record<string, string>>(
    Object.fromEntries(fields.map((f) => [f.name, initial[f.name] === null || initial[f.name] === undefined ? "" : String(initial[f.name])])),
  );
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState(false);
  const [deleting, setDeleting] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const changed = fields.filter((f) => method === "POST" || values[f.name] !== String(initial[f.name] ?? ""));
    const body = Object.fromEntries(
      changed.filter((f) => !(f.optional && values[f.name] === "")).map((f) => [f.name, f.type === "select" && typeof f.options?.[0]?.value === "number" ? Number(values[f.name]) : values[f.name]]),
    );
    if (method === "PATCH" && !Object.keys(body).length) return onDone();
    setBusy(true);
    try {
      await api(path, body, method);
      await queryClient.invalidateQueries();
      onDone();
    } catch (err) {
      setError(err as ApiError);
      setBusy(false);
    }
  }

  if (deleting && remove) {
    return <Confirm title={remove.label} body={remove.body} label={remove.label} bad onClose={() => setDeleting(false)}
      run={async () => { await api(remove.path, undefined, "DELETE"); await queryClient.invalidateQueries(); onDone(); }} />;
  }
  return (
    <Dialog title={title} onClose={onDone}>
      <form onSubmit={submit} noValidate>
        {fields.map((f) => (
          <Field key={f.name} label={f.optional ? `${f.label} (optional)` : f.label} hint={f.hint} error={error?.detail?.fields?.[f.name]}>
            {(p) => f.type === "select"
              ? <select {...p} className="input" value={values[f.name]} onChange={(e) => setValues({ ...values, [f.name]: e.target.value })}>
                  <option value="">Choose…</option>
                  {f.options!.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              : <input {...p} className="input" type={f.type ?? "text"} step={f.step} value={values[f.name]} onChange={(e) => setValues({ ...values, [f.name]: e.target.value })} />}
          </Field>
        ))}
        {error && !error.detail?.fields && <Problem error={error} />}
        {error?.detail?.fields && <p role="alert" className="mb-2 text-bad">{error.message}</p>}
        <div className="mt-4 flex items-center justify-end gap-2">
          {remove && <button type="button" className="btn btn-bad mr-auto" onClick={() => setDeleting(true)}>{remove.label}</button>}
          <button type="button" className="btn" onClick={onDone}>Back</button>
          <button className="btn btn-main" disabled={busy}>{busy ? "Saving…" : "Save"}</button>
        </div>
      </form>
    </Dialog>
  );
}

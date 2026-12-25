import { useNavigate } from "react-router";
import { useState } from "react";
import { Field, Problem } from "@/components/ui";
import { api, type ApiError } from "@/lib/api";

export default function Login() {
  const navigate = useNavigate();
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      await api("/session", new URLSearchParams(new FormData(e.currentTarget) as any));
      navigate("/", { replace: true });
    } catch (err) { setError(err as ApiError); setBusy(false); }
  }
  return (
    <main className="grid min-h-dvh place-items-center p-4">
      <form onSubmit={submit} className="sheet w-full max-w-sm p-6">
        <h1 className="text-2xl font-semibold tracking-tight">Sign in to TextileFlow</h1>
        <p className="mt-1 mb-5 text-muted">A demo factory with synthetic data. The accounts and password are listed in the README.</p>
        <Field label="Email">{(p) => <input {...p} name="email" type="email" autoComplete="username" required className="input" />}</Field>
        <Field label="Password">{(p) => <input {...p} name="password" type="password" autoComplete="current-password" required className="input" />}</Field>
        {error && <Problem error={error} />}
        <button className="btn btn-main mt-3 w-full" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </main>
  );
}

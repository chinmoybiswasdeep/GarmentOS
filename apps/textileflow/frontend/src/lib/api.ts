import { QueryClient, useQuery } from "@tanstack/react-query";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public detail: Record<string, any> = {}, public correlationId = "") {
    super(message);
  }
}

export async function api<T = any>(path: string, body?: unknown, method = body === undefined ? "GET" : "POST"): Promise<T> {
  const form = body instanceof FormData || body instanceof URLSearchParams;
  let response: Response;
  try {
    // Paths under /vqc/ and /ft/ go to the VisionQC and FactoryTrack services (see vite.config.ts); the rest to TextileFlow.
    response = await fetch(path.startsWith("/vqc/") || path.startsWith("/ft/") ? path : `/api/v1${path}`, {
      method,
      headers: { "X-Requested-With": "textileflow", ...(body && !form ? { "Content-Type": "application/json" } : {}) },
      body: body === undefined ? undefined : form ? (body as BodyInit) : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "offline", "The server cannot be reached. Check the connection and try again");
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && path !== "/session") window.dispatchEvent(new Event("signed-out"));
    throw new ApiError(response.status, data?.code ?? "error", data?.message ?? "The server did not answer properly. Try again in a moment", data?.detail, data?.correlation_id);
  }
  return data as T;
}

export const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false, staleTime: 0 } },
});

/** Read an API path. A null path waits. After a change, call reload() or invalidate the path in queryClient. */
export function useApi<T = any>(path: string | null) {
  const query = useQuery<T, ApiError>({ queryKey: [path], queryFn: () => api<T>(path!), enabled: path !== null });
  return {
    data: query.data,
    error: query.error ?? undefined,
    loading: path !== null && (query.isPending || query.isFetching),
    reload: query.refetch,
  };
}

export type Paged<T> = { items: T[]; total: number; page: number; size: number };

export const number = (v: any, digits = 0) =>
  v === null || v === undefined ? "–" : Number(v).toLocaleString("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const money = (v: any, currency: string) => `${currency} ${number(v, 2)}`;
// Times are stored in UTC and shown in the factory's own time zone, which the session supplies.
let zone = "Asia/Dhaka";
export const setTimeZone = (value: string) => { zone = value; };
export const date = (v: string | null | undefined) =>
  !v ? "–" : v.length === 10
    ? new Date(`${v}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" })
    : new Date(v).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: zone });
export const dateTime = (v: string) =>
  new Date(v).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: zone, timeZoneName: "short" });
export const words = (v: string) => { const s = v.replaceAll("_", " ").toLowerCase(); return s.charAt(0).toUpperCase() + s.slice(1); };

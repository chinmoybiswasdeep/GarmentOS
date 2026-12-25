import { Link, Outlet, useLocation, useNavigate } from "react-router";
import { createContext, useContext, useEffect, useState } from "react";
import { api, ApiError, date, queryClient, setTimeZone, words } from "@/lib/api";
import { Loading, Problem } from "./ui";

export type User = { id: number; name: string; role: string; permissions: string[]; quality: string[]; floor: string[]; factory: string; today: string; timezone: string; mode: string; stock_source: { adapter: string; label: string } };
const UserContext = createContext<User | null>(null);
export const useUser = () => useContext(UserContext)!;

// Only what works today is listed. Other GarmentOS areas appear here when they are built.
// Grouped as the Control Tower's areas. Each entry: [path, label, permission needed (if any)].
const GROUPS: [string, (readonly [string, string, string?])[]][] = [
  ["Overview", [["/", "Overview"], ["/alerts", "Alerts"], ["/timeline", "Timeline"]]],
  ["Commercial", [["/orders", "Orders"], ["/documents", "Documents"], ["/catalogue", "Buyers and products"], ["/procurement", "Procurement"], ["/finance", "Invoice matching", "finance.read"]]],
  ["Operations", [["/planning", "Production planning"], ["/inventory", "Inventory"], ["/floor", "Floor and movements", "floor.read"], ["/floor/transport", "Transport tasks", "floor.read"], ["/floor/simulation", "Transport simulation", "floor.read"]]],
  ["Quality", [["/quality", "Fabric inspection", "quality.read"], ["/suppliers", "Suppliers"]]],
  ["Intelligence", [["/copilot", "Ask the records"], ["/handbook", "Handbook"], ["/ai", "AI runs"]]],
  ["Administration", [["/approvals", "Approvals"], ["/health", "Health"], ["/delivery", "Event delivery", "integration.read"], ["/reconciliation", "Reconciliation", "integration.read"], ["/audit", "Audit trail", "audit.read"]]],
];
const NAV = GROUPS.flatMap(([, items]) => items);

const MODES: Record<string, string> = { OFFLINE_DEMO: "Offline demo", FULL_AI: "Full AI", FACTORY_PILOT: "Factory pilot" };

export function Shell() {
  const path = useLocation().pathname;
  const navigate = useNavigate();
  const [user, setUser] = useState<User | null>(null);
  const [error, setError] = useState<ApiError>();
  const [open, setOpen] = useState(false);
  const atLogin = path === "/login";
  useEffect(() => {
    if (atLogin) { setUser(null); return; }
    // VisionQC and FactoryTrack own their permissions; if one is not running, its pages are simply not offered.
    if (!user) api<User>("/session").then(async (u) => {
      const rights = (path: string) => api<{ permissions: string[] }>(path).then((q) => q.permissions, () => [] as string[]);
      const [quality, floor] = await Promise.all([rights("/vqc/api/v1/session"), rights("/ft/api/v1/session")]);
      setTimeZone(u.timezone); setUser({ ...u, quality, floor });
    }, (e: ApiError) => (e.status === 401 ? navigate("/login", { replace: true }) : setError(e)));
    const leave = () => { setUser(null); queryClient.clear(); navigate("/login", { replace: true }); };
    window.addEventListener("signed-out", leave);
    return () => window.removeEventListener("signed-out", leave);
  }, [atLogin, user, navigate]);
  useEffect(() => setOpen(false), [path]);

  if (atLogin) return <Outlet />;
  if (error) return <main className="p-6"><Problem error={error} retry={() => location.reload()} /></main>;
  if (!user) return <Loading />;
  return (
    <UserContext value={user}>
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:p-2">Skip to content</a>
      <div className="min-h-dvh md:grid md:grid-cols-[13.5rem_1fr]">
        <div className="bg-sidebar">{/* fills the column however long the page; the navigation inside stays in view */}
        <aside className="bg-sidebar text-sidebar-text md:sticky md:top-0 md:h-dvh md:overflow-y-auto">
          <div className="flex items-center justify-between px-4 py-3.5">
            <Link to="/" className="leading-tight"><span className="block font-semibold">TextileFlow</span><span className="text-xs text-sidebar-text/70">GarmentOS</span></Link>
            <button className="rounded border border-white/40 px-3 py-1.5 md:hidden" aria-expanded={open} aria-controls="nav" onClick={() => setOpen(!open)}>Menu</button>
          </div>
          <nav id="nav" aria-label="Main" className={`${open ? "block" : "hidden"} pb-4 md:block`}>
            {GROUPS.map(([group, items]) => {
              const shown = items.filter(([, , need]) => !need || [...user.permissions, ...user.quality, ...user.floor].includes(need));
              return shown.length > 0 && <div key={group} role="group" aria-labelledby={`nav-${group}`} className="mt-1.5 first:mt-0">
                <p id={`nav-${group}`} className="px-4 pt-1.5 pb-0.5 text-[0.7rem] font-semibold tracking-wide text-sidebar-text/60 uppercase">{group}</p>
                {shown.map(([href, label]) => {
                  // The longest matching entry is the current one, so /floor/simulation does not also mark /floor.
                  const here = href === "/" ? path === "/" : href === NAV.map(([h]) => h).filter((h) => h !== "/" && (path === h || path.startsWith(`${h}/`))).sort((a, b) => b.length - a.length)[0];
                  return <Link key={href} to={href} aria-current={here ? "page" : undefined}
                    className={`block border-l-3 px-4 py-1 ${here ? "border-sidebar-mark bg-white/10 font-medium" : "border-transparent text-sidebar-text/80 hover:bg-white/5"}`}>{label}</Link>;
                })}
              </div>;
            })}
          </nav>
        </aside>
        </div>
        <div className="min-w-0">
          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-line bg-surface px-4 py-2 md:px-6">
            <p className="text-muted"><strong className="font-medium text-warn">{MODES[user.mode] ?? user.mode} mode, synthetic data.</strong> The demo clock is set to {date(user.today)}. Times are shown in {user.timezone}.</p>
            <p className="flex items-center gap-3"><span>{user.name} <span className="text-muted">({words(user.role)})</span></span>
              <button className="link" onClick={() => api("/session", undefined, "DELETE").finally(() => { queryClient.clear(); navigate("/login", { replace: true }); })}>Sign out</button></p>
          </div>
          <main id="main" className="mx-auto max-w-[88rem] p-4 md:p-6"><Outlet /></main>
        </div>
      </div>
    </UserContext>
  );
}

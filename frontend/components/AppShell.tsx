"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ALERTS_CHANGED, api, loadSession, SESSION_EXPIRED } from "@/lib/api";
import NavBar from "@/components/NavBar";
import PrototypeNotice from "@/components/PrototypeNotice";
import Icon from "@/components/icons";
import { Avatar } from "@/components/ui";

// Signing in and password recovery have no navigation.
const BARE = ["/login", "/forgot-password", "/reset-password"];

export function Brand() {
  return (
    <Link href="/" className="flex items-center gap-2.5">
      <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-neuro-accent text-sm font-bold text-white">N</span>
      <span>
        <span className="block text-sm font-bold leading-tight">NEURO-MAS</span>
        <span className="block text-[10px] font-semibold uppercase tracking-wider text-neuro-muted">Neurological care</span>
      </span>
    </Link>
  );
}

function ResearchNote() {
  return (
    <div className="rounded-xl bg-neuro-lav p-3 text-xs text-neuro-text">
      <p className="font-semibold text-neuro-accentdark">Clinical decision support</p>
      <p className="mt-1">A prototype, not a diagnostic device. Research outputs are labelled.</p>
    </div>
  );
}

function PatientSearch() {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [patients, setPatients] = useState<any[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  // Loaded again each time the box is focused, so a newly added patient is found.
  function focus() {
    setOpen(true);
    setFailed(false);
    api.listPatients().then((p: any) => setPatients(Array.isArray(p) ? p : [])).catch(() => setFailed(true));
  }
  function go(id: string) {
    setOpen(false);
    setQuery("");
    router.push(`/patient/${id}`);
  }
  const q = query.trim().toLowerCase();
  const matches = q ? (patients ?? []).filter((p) => String(p.full_name).toLowerCase().includes(q)).slice(0, 6) : [];

  return (
    <div ref={box} className="relative w-full max-w-sm"
      onBlur={(e) => { if (!box.current?.contains(e.relatedTarget as Node)) setOpen(false); }}>
      <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-neuro-muted"><Icon name="search" className="h-4 w-4" /></span>
      <input type="search" aria-label="Search patients by name" placeholder="Search patients" value={query}
        className="input w-full pl-9" onFocus={focus} onChange={(e) => { setQuery(e.target.value); setOpen(true); }}
        onKeyDown={(e) => {
          if (e.key === "Escape") setOpen(false);
          if (e.key === "Enter" && matches[0]) go(matches[0].id);
        }} />
      {open && q && (
        <ul className="absolute z-30 mt-1 w-full overflow-hidden rounded-xl border border-neuro-border bg-neuro-panel shadow-card">
          {matches.map((p) => (
            <li key={p.id}>
              <button type="button" className="block w-full px-4 py-2 text-left text-sm hover:bg-neuro-lav" onClick={() => go(p.id)}>
                {p.full_name}
              </button>
            </li>
          ))}
          {!matches.length && (
            <li className="px-4 py-2 text-sm text-neuro-muted">
              {failed ? "Patients could not be loaded." : patients === null ? "Searching…" : "No patient has that name."}
            </li>
          )}
        </ul>
      )}
    </div>
  );
}

export default function AppShell({ children }: { children: React.ReactNode }) {
  const path = usePathname() ?? "/";
  const router = useRouter();
  const [role, setRole] = useState<string | null>(null);
  const [alerts, setAlerts] = useState<number | null>(null);
  const [menu, setMenu] = useState(false);
  const bare = BARE.includes(path);

  useEffect(() => {
    const expired = () => router.replace("/login?expired=1");
    window.addEventListener(SESSION_EXPIRED, expired);
    return () => window.removeEventListener(SESSION_EXPIRED, expired);
  }, [router]);

  const [changes, setChanges] = useState(0);
  useEffect(() => {
    const changed = () => setChanges((n) => n + 1);
    window.addEventListener(ALERTS_CHANGED, changed);
    return () => window.removeEventListener(ALERTS_CHANGED, changed);
  }, []);

  useEffect(() => {
    setMenu(false);
    const session = loadSession();
    setRole(session.role);
    if (bare || !session.token || session.role === "caregiver") return;
    let live = true;
    api.listAlerts("open")
      .then((a: any) => live && setAlerts(Array.isArray(a) ? a.length : null))
      .catch(() => live && setAlerts(null)); // unknown, not zero: no badge is shown and the bell says so
    return () => { live = false; };
  }, [path, bare, changes]);

  if (bare) return <main className="min-h-screen"><PrototypeNotice />{children}</main>;

  return (
    <div className="min-h-screen">
      <a href="#content" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 btn btn-primary">Skip to content</a>
      <aside className="fixed inset-y-0 left-0 z-20 hidden w-[238px] flex-col gap-5 overflow-y-auto border-r border-neuro-border bg-neuro-side px-3 pb-10 pt-4 lg:flex">
        <div className="px-2"><Brand /></div>
        <NavBar role={role} openAlerts={alerts} />
        <div className="mt-auto"><ResearchNote /></div>
      </aside>

      {menu && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Menu"
          onKeyDown={(e) => e.key === "Escape" && setMenu(false)}>
          <button type="button" aria-label="Close menu" className="absolute inset-0 bg-neuro-text/30" onClick={() => setMenu(false)} />
          <div className="absolute inset-y-0 left-0 flex w-72 max-w-[85vw] flex-col gap-5 overflow-y-auto bg-neuro-side px-3 py-4">
            <div className="flex items-center justify-between px-2">
              <Brand />
              <button type="button" autoFocus aria-label="Close" className="btn btn-secondary btn-sm" onClick={() => setMenu(false)}>
                <Icon name="close" className="h-4 w-4" />
              </button>
            </div>
            <NavBar role={role} openAlerts={alerts} onNavigate={() => setMenu(false)} />
            <ResearchNote />
          </div>
        </div>
      )}

      <div className="app-main lg:pl-[238px]">
        <header className="sticky top-0 z-10 flex items-center gap-3 border-b border-neuro-border bg-neuro-side/90 px-4 py-3 backdrop-blur sm:px-6">
          <button type="button" aria-label="Open menu" aria-expanded={menu} className="btn btn-secondary px-2.5 lg:hidden" onClick={() => setMenu(true)}>
            <Icon name="menu" />
          </button>
          {role !== "caregiver" && <PatientSearch />}
          <div className="ml-auto flex shrink-0 items-center gap-2">
            {role !== "caregiver" && (
              <Link href="/notifications" className="btn btn-secondary relative px-2.5"
                aria-label={alerts === null ? "Notifications (alert count unavailable)" : `Notifications, ${alerts} open alerts`}>
                <Icon name="bell" />
                {!!alerts && <span className="absolute -right-1 -top-1 rounded-full bg-neuro-critical px-1.5 text-[10px] font-bold text-white">{alerts}</span>}
              </Link>
            )}
            <Link href="/account" className="flex items-center gap-2 rounded-xl px-1 py-1" aria-label="Your account">
              <Avatar name={role ?? "?"} size="sm" />
              <span className="hidden text-xs sm:block">
                <span className="block font-semibold capitalize">{role ?? "Not signed in"}</span>
                <span className="block text-neuro-muted">Workspace</span>
              </span>
            </Link>
          </div>
        </header>
        <PrototypeNotice />
        <main id="content" className="mx-auto max-w-[1360px] px-4 py-6 sm:px-6">{children}</main>
      </div>
    </div>
  );
}

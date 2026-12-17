"use client";

// Alerts across patients (GET /alerts). Only a clinician can acknowledge one; the server enforces that.

import { readableText } from "@/lib/format";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { PendingApprovals } from "@/components/PendingApprovals";
import { api, loadSession } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";
import { EmptyState, ErrorState, Loading, PageHeader } from "@/components/ui";

const SEVERITY: Record<string, string> = { low: "badge-ok", medium: "badge-warn", high: "badge-high", critical: "badge-critical" };

export default function NotificationsPage() {
  const router = useRouter();
  const [alerts, setAlerts] = useState<any[] | null>(null);
  const [names, setNames] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [filter, setFilter] = useState<"open" | "all">("open");
  const [busy, setBusy] = useState<string | null>(null);
  const [clinician, setClinician] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      setAlerts(await api.listAlerts());
    } catch (e: any) {
      setError(friendlyMessage(e.message));
    }
  }, []);

  useEffect(() => {
    const { token, role } = loadSession();
    if (!token) return router.push("/login");
    if (role === "caregiver") return router.push("/caregiver");
    setClinician(role === "clinician");
    load();
    // Names are a convenience; alerts stay readable without them.
    api.listPatients().then((p: any) => setNames(Object.fromEntries(p.map((x: any) => [x.id, x.full_name])))).catch(() => {});
  }, [router, load]);

  async function acknowledge(id: string) {
    setBusy(id);
    setActionError(null);
    try {
      await api.acknowledgeAlert(id);
      await load();
    } catch (e: any) {
      setActionError(`The alert was not acknowledged. ${friendlyMessage(e.message)}`);
    } finally {
      setBusy(null);
    }
  }

  const shown = (alerts ?? []).filter((a) => filter === "all" || a.status === "open");

  return (
    <div className="max-w-4xl">
      <PageHeader title="Notifications" subtitle="Alerts raised for your patients. Acknowledging one records that it was seen; it does not resolve the cause."
        actions={(["open", "all"] as const).map((f) => (
          <button key={f} type="button" aria-pressed={filter === f} onClick={() => setFilter(f)}
            className={`btn btn-sm capitalize ${filter === f ? "btn-primary" : "btn-secondary"}`}>{f}</button>
        ))} />
      {actionError && <p role="alert" className="notice notice-critical mb-3">{actionError}</p>}
      {clinician && <PendingApprovals />}
      <div className="card">
        {error ? <ErrorState message={`Alerts could not be loaded. ${error}`} onRetry={load} />
          : alerts === null ? <Loading label="Loading alerts…" />
          : !shown.length ? <EmptyState icon="bell" title={filter === "open" ? "No open alerts" : "No alerts"}>Only recorded alerts appear here.</EmptyState>
          : (
            <ul className="divide-y divide-neuro-border">
              {shown.map((a) => (
                <li key={a.id} className="flex flex-wrap items-start justify-between gap-3 py-3 first:pt-0 last:pb-0">
                  <div className="w-full min-w-0 sm:w-auto sm:flex-1">
                    <p className="flex flex-wrap items-center gap-2">
                      <span className={`badge ${SEVERITY[a.severity] ?? "badge-info"}`}>{a.severity}</span>
                      <Link href={`/patient/${a.patient_id}`} className="font-semibold hover:text-neuro-accent">{names[a.patient_id] ?? "Open patient"}</Link>
                      <span className="text-xs text-neuro-muted">{a.created_at ? new Date(a.created_at).toLocaleString() : ""}</span>
                    </p>
                    <p className="mt-1 text-sm">{readableText(a.reason)}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="badge badge-info">{a.status}</span>
                    {clinician && a.status === "open" && (
                      <button type="button" className="btn btn-secondary btn-sm" disabled={busy !== null} onClick={() => acknowledge(a.id)}>
                        {busy === a.id ? "Saving…" : "Acknowledge"}
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
      </div>
    </div>
  );
}

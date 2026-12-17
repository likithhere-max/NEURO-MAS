"use client";

// Actions waiting for this clinician's decision (GET /alerts/actions/pending). Approving records the decision only.

import { readableText } from "@/lib/format";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";
import { EmptyState, ErrorState, Loading } from "@/components/ui";

type Item = {
  action_id: string; patient_id: string; patient_name: string | null; raised_at: string | null;
  action_type: string; reason: string | null; risk_level: string | null;
};

export function PendingApprovals() {
  const [items, setItems] = useState<Item[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setItems(await api.listPendingActions());
    } catch (e: any) {
      setError(friendlyMessage(e?.message ?? ""));
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  async function approve(id: string) {
    setBusy(id);
    setActionError(null);
    try {
      await api.approveAction(id);
    } catch (e: any) {
      setActionError(`Not approved. ${friendlyMessage(e?.message ?? "")}`);
    } finally {
      await load();
      setBusy(null);
    }
  }

  return (
    <section className="card mb-4" aria-label="Waiting for your approval">
      <h2 className="font-semibold">Waiting for your approval</h2>
      <p className="mb-3 text-xs text-neuro-muted">Approving records your decision. It does not send a message or carry anything out.</p>
      {actionError && <p role="alert" className="notice notice-critical mb-3">{actionError}</p>}
      {error ? <ErrorState message={`The review list could not be loaded. ${error}`} onRetry={load} />
        : items === null ? <Loading label="Loading actions…" />
        : !items.length ? <EmptyState icon="check" title="Nothing is waiting">New actions that need a clinician appear here.</EmptyState>
        : (
          <ul className="divide-y divide-neuro-border">
            {items.map((a) => (
              <li key={a.action_id} className="flex flex-wrap items-start justify-between gap-3 py-3 first:pt-0 last:pb-0">
                <div className="w-full min-w-0 sm:w-auto sm:flex-1">
                  <p className="flex flex-wrap items-center gap-2">
                    <Link href={`/patient/${a.patient_id}`} className="font-semibold hover:text-neuro-accent">{a.patient_name ?? "Open patient"}</Link>
                    <span className="text-sm">{a.action_type.replaceAll("_", " ")}</span>
                    <span className="text-xs text-neuro-muted">{a.raised_at ? new Date(a.raised_at).toLocaleString() : ""}</span>
                  </p>
                  {a.reason && <p className="mt-1 text-sm">{readableText(a.reason)}</p>}
                </div>
                <button type="button" className="btn btn-primary btn-sm" disabled={busy !== null} onClick={() => approve(a.action_id)}>
                  {busy === a.action_id ? "Saving…" : "Approve"}
                </button>
              </li>
            ))}
          </ul>
        )}
    </section>
  );
}

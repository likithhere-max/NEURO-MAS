"use client";

import { readableText } from "@/lib/format";
import { useState } from "react";
import { api } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";

const SEV_BADGE: Record<string, string> = {
  low: "badge-ok",
  medium: "badge-warn",
  high: "badge-high",
  critical: "badge-critical",
};

export default function AlertCenter({ alerts, onChanged, unavailable }: { alerts: any[]; onChanged: () => void; unavailable?: boolean }) {
  const [error, setError] = useState<string | null>(null);
  async function ack(id: string) {
    setError(null);
    try {
      await api.acknowledgeAlert(id);
      onChanged();
    } catch (e: any) {
      setError(`The alert was not acknowledged. ${friendlyMessage(e.message)}`);
    }
  }
  return (
    <div className="card">
      <h2 className="font-semibold mb-3">Alert Center</h2>
      {error && <p role="alert" className="mb-2 text-sm text-neuro-critical">{error}</p>}
      {(!alerts || alerts.length === 0) && (
        <div className="text-sm text-neuro-muted">{unavailable ? "Alerts are unavailable." : "No alerts for this patient."}</div>
      )}
      <div className="space-y-2">
        {alerts?.map((a) => (
          <div key={a.id} className="rounded-xl border border-neuro-border px-3 py-2">
            <div className="flex items-center justify-between">
              <span className={`badge ${SEV_BADGE[a.severity] || "badge-info"}`}>{a.severity}</span>
              <span className="text-xs text-neuro-muted">{a.status}</span>
            </div>
            <div className="text-sm mt-1">{readableText(a.reason)}</div>
            {a.status === "open" && (
              <button onClick={() => ack(a.id)} className="btn btn-secondary btn-sm mt-2">
                Acknowledge
              </button>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

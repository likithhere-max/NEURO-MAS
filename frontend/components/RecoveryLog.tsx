"use client";

// Parts that failed or needed help in this run (backend/app/services/ai_recovery.py). Nothing here is shown as a success.

const STATE: Record<string, { label: string; badge: string }> = {
  recovered: { label: "recovered", badge: "badge-info" },
  partial: { label: "partly recovered", badge: "badge-warn" },
  unresolved: { label: "not resolved", badge: "badge-critical" },
};

export default function RecoveryLog({ entries }: { entries?: any[] }) {
  if (!entries?.length) return null;
  return (
    <section className="card text-sm" aria-label="Parts that failed or needed help">
      <h3 className="card-title">Parts that failed or needed help</h3>
      <p className="card-sub mb-3">Recovered information is less certain than the rest. A clinician should check it.</p>
      <ul className="space-y-2">
        {entries.map((e, i) => (
          <li key={i} className="row">
            <span className={`badge ${STATE[e.status]?.badge ?? "badge-warn"} mr-2`}>{STATE[e.status]?.label ?? e.status}</span>
            <span className="font-medium first-letter:uppercase">{String(e.component).replace(/_/g, " ")}</span>
            {e.ai_assisted && <span className="badge badge-info ml-2">with AI help</span>}
            <p className="mt-1">{e.detail}</p>
            {e.statement && <p className="text-neuro-muted">&ldquo;{e.statement}&rdquo;</p>}
          </li>
        ))}
      </ul>
    </section>
  );
}

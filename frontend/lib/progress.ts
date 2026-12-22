// Turns the backend's real progress events into one row per agent.
export type Step = { agent: string; status: string; ms?: number };

/** Steps of the run that are not agents. The server sends them as "stage" events while it works. */
export const RUN_STAGES: { id: string; name: string; does: string }[] = [
  { id: "reading", name: "Reading your words", does: "Finds what is present, denied, past or uncertain" },
  { id: "recovery", name: "Search help", does: "Only when the knowledge search found nothing" },
  { id: "rule_checks", name: "Rule checks", does: "Compares every result with your exact words" },
  { id: "ai_review", name: "Independent AI review", does: "A second AI looks for mistakes and omissions" },
  { id: "explanation", name: "Final AI explanation", does: "Written by AI, checked sentence by sentence" },
];

const STAGE_TEXT: Record<string, { label: string; badge: string }> = {
  completed: { label: "done", badge: "badge-ok" },
  recovered_terms: { label: "found more", badge: "badge-info" },
  nothing_found: { label: "nothing found", badge: "badge-warn" },
  fixed_text: { label: "fixed text used", badge: "badge-warn" },
  built_in_reader: { label: "built-in reader used", badge: "badge-warn" },
  skipped_ai_off: { label: "AI is off", badge: "badge-warn" },
  skipped_opted_out: { label: "AI is off for this patient", badge: "badge-warn" },
  skipped_no_consent: { label: "no consent, not run", badge: "badge-warn" },
  skipped_disabled: { label: "switched off", badge: "badge-warn" },
  skipped_emergency: { label: "fixed text, emergency first", badge: "badge-warn" },
  skipped_urgent: { label: "skipped, emergency first", badge: "badge-warn" },
  rejected_unsafe: { label: "refused by the checks", badge: "badge-critical" },
  rejected_incomplete: { label: "refused by the checks", badge: "badge-critical" },
  failed_timeout: { label: "timed out", badge: "badge-critical" },
  unavailable_not_configured: { label: "AI not available", badge: "badge-warn" },
  not_configured: { label: "AI not available", badge: "badge-warn" },
};

export function stageStyle(status: string): { label: string; badge: string } {
  if (status === "started") return { label: "working", badge: "badge-info" };
  return STAGE_TEXT[status] ?? (status.startsWith("skipped") || status === "not_permitted"
    ? { label: "not run", badge: "badge-warn" } : { label: "did not finish", badge: "badge-critical" });
}

export function applyStage(rows: Record<string, string>, e: { event: string; agent?: string; status?: string }): Record<string, string> {
  return e.event === "stage" && e.agent && e.status ? { ...rows, [e.agent]: e.status } : rows;
}

export function applyStep(rows: Step[], e: { event: string; agent?: string; status?: string; duration_ms?: string | number }): Step[] {
  if (!e.agent || !["agent_started", "agent_completed", "agent_failed", "agent_timed_out"].includes(e.event)) return rows;
  const status = e.event === "agent_started" ? "running" : e.event === "agent_failed" ? "failed"
    : e.event === "agent_timed_out" ? "timed_out" : e.status ?? "completed";
  const ms = e.duration_ms === undefined ? undefined : Number(e.duration_ms);
  const next: Step = { agent: e.agent, status, ...(Number.isFinite(ms) ? { ms } : {}) };
  return rows.some((r) => r.agent === e.agent)
    ? rows.map((r) => (r.agent === e.agent ? next : r))
    : [...rows, next];
}

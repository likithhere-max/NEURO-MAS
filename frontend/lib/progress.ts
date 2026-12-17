// Turns the backend's real progress events into one row per agent.
export type Step = { agent: string; status: string; ms?: number };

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

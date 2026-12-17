// Turns the backend's real progress events into one row per agent.
export type Step = { agent: string; status: string };

export function applyStep(rows: Step[], e: { event: string; agent?: string; status?: string }): Step[] {
  if (!e.agent || !["agent_started", "agent_completed", "agent_failed", "agent_timed_out"].includes(e.event)) return rows;
  const status = e.event === "agent_started" ? "running" : e.event === "agent_failed" ? "failed"
    : e.event === "agent_timed_out" ? "timed_out" : e.status ?? "completed";
  return rows.some((r) => r.agent === e.agent)
    ? rows.map((r) => (r.agent === e.agent ? { agent: r.agent, status } : r))
    : [...rows, { agent: e.agent, status }];
}

"use client";

// The orchestrator drawn as stages. Statuses and times are the ones the server reported; nothing is simulated.
// A run can take milliseconds, so it can be replayed slowly, one stage at a time (the screen says when it is).
import { useEffect, useState } from "react";
import { AGENT_STAGES } from "@/lib/agents";
import { agentStatusStyle } from "@/lib/labels";
import { REVIEW_BADGE, reviewState, type ReviewState } from "@/lib/review";
import { RUN_STAGES, stageStyle, type Step } from "@/lib/progress";

function timeText(ms: number | undefined) {
  if (ms === undefined) return "";
  return ms < 1000 ? `${Math.max(1, Math.round(ms))} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export default function AgentPipeline({ steps, running, stages, verification }: {
  steps: Step[]; running: boolean; stages?: Record<string, string>; verification?: any;
}) {
  const [shown, setShown] = useState<number | null>(null); // stages revealed while replaying
  const replaying = shown !== null;
  useEffect(() => {
    if (shown === null) return;
    const timer = setTimeout(() => setShown(shown >= AGENT_STAGES.length ? null : shown + 1), 1100);
    return () => clearTimeout(timer);
  }, [shown]);
  useEffect(() => { if (running) setShown(null); }, [running]);

  const visible = replaying ? new Set(AGENT_STAGES.slice(0, shown).flatMap((s) => s.agents.map((a) => a.id))) : null;
  const byId = new Map(steps.filter((s) => !visible || visible.has(s.agent)).map((s) => [s.agent, s]));
  const finished = [...byId.values()].filter((s) => s.status !== "running").length;
  const total = AGENT_STAGES.reduce((n, s) => n + s.agents.length, 0);
  return (
    <section className="card" aria-label="Agent pipeline">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="card-title">{running ? "Agents at work" : "How the agents worked together"}</h2>
        <div className="flex items-center gap-3">
          <p className="card-sub" role="status">
            {replaying ? "Replay, slowed down · " : ""}Orchestrator:{" "}
            {running || replaying ? `coordinating, ${finished} of ${total} finished` : `${finished} of ${total} agents reported`}
          </p>
          {!running && steps.length > 0 && (
            <button type="button" className="btn btn-soft btn-sm" onClick={() => setShown(replaying ? null : 1)}>
              {replaying ? "Stop replay" : "Replay step by step"}
            </button>
          )}
        </div>
      </div>
      {stages && Object.keys(stages).length > 0 && (
        <ul aria-label="Steps of this run" className="mb-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
          {RUN_STAGES.filter((s) => s.id !== "recovery" || stages.recovery).map((s) => {
            const status = stages[s.id];
            let style = status ? stageStyle(status) : null;
            if (s.id === "ai_review" && status && status !== "started") {       // the four review states, never a success that did not happen
              const state: ReviewState = verification ? reviewState(verification) : status === "completed" ? "Completed" : "Not completed";
              style = { label: state, badge: REVIEW_BADGE[state] };
            }
            return (
              <li key={s.id} data-stage={s.id} data-status={status ?? "waiting"}
                className={`rounded-xl border px-3 py-2 ${status === "started" ? "border-neuro-accent bg-neuro-lav" : status ? "border-neuro-border" : "border-dashed border-neuro-border bg-neuro-panel2"}`}>
                <p className="text-sm font-semibold">{s.name}</p>
                <p className="text-xs text-neuro-muted">{s.does}</p>
                <p className="mt-1">{style ? <span className={`badge ${style.badge} ${status === "started" ? "animate-pulse" : ""}`}>{style.label}</span>
                  : <span className="text-xs text-neuro-muted">{running ? "waiting" : "not reached"}</span>}</p>
              </li>
            );
          })}
        </ul>
      )}
      <ol className="space-y-3">
        {AGENT_STAGES.map((stage) => (
          <li key={stage.title}>
            <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-neuro-muted">{stage.title}</p>
            <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {stage.agents.map((agent) => {
                const step = byId.get(agent.id);
                const style = step ? agentStatusStyle(step.status) : null;
                const active = step?.status === "running";
                return (
                  <li
                    key={agent.id}
                    data-agent={agent.id}
                    data-status={step?.status ?? "waiting"}
                    className={`rounded-xl border px-3 py-2 transition-colors duration-300 ${
                      active ? "border-neuro-accent bg-neuro-lav" : step ? "border-neuro-border bg-neuro-panel" : "border-dashed border-neuro-border bg-neuro-panel2"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-semibold">{agent.name}</span>
                      {style ? (
                        <span className={`badge ${style.badge} ${active ? "animate-pulse" : ""}`}>
                          {style.icon} {style.label}
                        </span>
                      ) : (
                        <span className="text-xs text-neuro-muted">{running || replaying ? "waiting" : "did not report"}</span>
                      )}
                    </div>
                    <p className="mt-0.5 text-xs text-neuro-muted">
                      {agent.does}
                      {step?.ms !== undefined && <span> · {timeText(step.ms)}</span>}
                    </p>
                  </li>
                );
              })}
            </ul>
          </li>
        ))}
      </ol>
    </section>
  );
}

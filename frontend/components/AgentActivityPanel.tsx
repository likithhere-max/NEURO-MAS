"use client";

import { readableText } from "@/lib/format";
import { agentStatusStyle } from "@/lib/labels";
import { agentScore } from "@/lib/scores";

const AGENT_LABELS: Record<string, string> = {
  data_intake_agent: "Data Intake Agent",
  emergency_escalation_agent: "Emergency / Escalation Agent",
  neuro_diagnostic_agent: "Neuro-Diagnostic Agent",
  signal_analysis_agent: "Signal Analysis Agent",
  longitudinal_agent: "Longitudinal / Biomarker Agent",
  medication_safety_agent: "Medication Safety Agent",
  knowledge_agent: "Knowledge / RAG Agent",
  risk_stratification_agent: "Risk Stratification Agent",
  personalization_agent: "Personalization Agent",
};

export default function AgentActivityPanel({ agentResults, corrected = {} }: { agentResults: Record<string, any>; corrected?: Record<string, string> }) {
  const names = Object.keys(agentResults);
  return (
    <div className="card">
      <h2 className="font-semibold mb-3">Agent Activity</h2>
      {names.length === 0 && <div className="text-sm text-neuro-muted">No workflow run yet.</div>}
      <div className="space-y-2">
        {names.map((name) => {
          const r = agentResults[name];
          const st = agentStatusStyle(r.status);
          return (
            <div key={name} className="flex items-center justify-between border border-neuro-border rounded-lg px-3 py-2">
              <div>
                <div className="text-sm font-medium">{AGENT_LABELS[name] || name}</div>
                <div className="text-xs text-neuro-muted max-w-md">{readableText(corrected[name] ?? r.reasoning_summary)}</div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <span className="text-xs text-neuro-muted" title={agentScore(r).title}>
                  {agentScore(r).text}
                </span>
                <span className={`badge ${st.badge}`}>
                  {st.icon} {st.label}
                </span>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// The orchestrator's agents, in the order the backend runs them (backend/app/agents/registry.py AGENT_DEPENDENCIES;
// tests/agent_pipeline.test.tsx checks this list against that file).
export type AgentInfo = { id: string; name: string; does: string };

export const AGENT_STAGES: { title: string; agents: AgentInfo[] }[] = [
  {
    title: "1 · Read the input",
    agents: [{ id: "data_intake_agent", name: "Data Intake", does: "Organises what was reported and checks data quality" }],
  },
  {
    title: "2 · Specialists work side by side",
    agents: [
      { id: "emergency_escalation_agent", name: "Emergency Check", does: "Rule-based scan for red-flag wording" },
      { id: "neuro_diagnostic_agent", name: "Neuro-Diagnostic", does: "Finds conditions whose listed symptoms overlap" },
      { id: "medication_safety_agent", name: "Drug Interaction", does: "Checks medicines and allergies against rules" },
      { id: "longitudinal_agent", name: "Monitoring", does: "Compares readings with this patient's own history" },
      { id: "signal_analysis_agent", name: "Signal Analysis", does: "Reads wearable or signal data, if any" },
    ],
  },
  {
    title: "3 · Build on their findings",
    agents: [
      { id: "knowledge_agent", name: "Knowledge", does: "Attaches sources for the candidate conditions" },
      { id: "risk_stratification_agent", name: "Risk Level", does: "Combines findings into a risk bucket" },
    ],
  },
  {
    title: "4 · Plan next steps",
    agents: [{ id: "personalization_agent", name: "Care Plan", does: "Suggests monitoring for a clinician to approve" }],
  },
];

export const AGENT_NAMES: Record<string, string> = Object.fromEntries(
  AGENT_STAGES.flatMap((s) => s.agents).map((a) => [a.id, a.name]),
);

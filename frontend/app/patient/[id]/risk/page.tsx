"use client";

import Link from "next/link";
import { usePatient } from "@/components/PatientContext";
import { EmptyState, PageHeader } from "@/components/ui";
import RiskBadge from "@/components/RiskBadge";

// Deterministic, non-LLM urgency copy keyed off the SAME heuristic bucket
// the backend risk agent already computes (app/agents/risk.py `_bucket()`).
// This mapping never asks the model to phrase urgency -- it's a fixed
// lookup, matching section 8's "the risk engine must remain deterministic".
const URGENCY_TEXT: Record<string, string> = {
  low: "Routine follow-up as usual — no urgent action indicated by current heuristics.",
  medium: "Consider scheduling a follow-up with a clinician in the near term.",
  high: "Prompt clinical evaluation is recommended.",
  critical: "Seek immediate medical evaluation.",
};

const FACTOR_LABELS: Record<string, string> = {
  fall_risk: "Fall risk",
  seizure_risk: "Seizure risk",
  deterioration_risk: "Deterioration risk",
};

export default function RiskPage() {
  const { patientId, latestWorkflow } = usePatient();

  if (!latestWorkflow) {
    return (
      <>
        <PageHeader title="Risk" />
        <div className="card">
          <EmptyState icon="alert" title="No risk assessment yet"
            action={<Link href={`/patient/${patientId}/assessment`} className="btn btn-primary">Start Symptom Assessment</Link>}>
            Describe the symptoms in the patient&apos;s own words to get candidate conditions, rule-based risk, evidence and next steps.
          </EmptyState>
        </div>
      </>
    );
  }

  const riskResult = latestWorkflow.agent_results?.risk_stratification_agent || {};
  const risk = riskResult.raw_payload || {};
  const diagnostic = latestWorkflow.agent_results?.neuro_diagnostic_agent?.raw_payload || {};
  const dataIntake = latestWorkflow.agent_results?.data_intake_agent?.raw_payload || {};

  const elevatedFactors = Object.entries(risk.heuristic_scores || {}).filter(([, v]: any) => v > 0);
  const uncertainFactors = [
    ...(diagnostic.missing_information || []),
    ...(dataIntake.missing_data || []).map((m: string) => `missing data: ${m.replaceAll("_", " ")}`),
  ];

  return (
    <div className="max-w-3xl space-y-6">
      <PageHeader title="Risk" subtitle="A rule-based heuristic for clinician review. It is not a validated clinical risk score." />
      <div className="card text-center py-8">
        <div className="text-xs text-neuro-muted mb-2">Current risk level</div>
        <RiskBadge bucket={risk.overall_bucket} size="lg" insufficient={risk.insufficient_information} />
        <p className="text-sm text-neuro-muted mt-3 max-w-md mx-auto">
          Heuristic score, not a validated clinical risk score — for clinician review.
        </p>
        {!risk.insufficient_information && riskResult.warnings?.includes("risk_scores_low_may_reflect_missing_inputs_not_low_risk") && risk.overall_bucket === "low" && (
          <p className="text-sm text-neuro-warn mt-2 max-w-md mx-auto">
            Very little information was available. A low level here may reflect what is missing rather than low risk.
          </p>
        )}
      </div>

      {risk.ml_estimates && (
        <div className="card text-sm space-y-2">
          <h2 className="font-semibold">Trained models (research only, separate from the rules)</h2>
          {risk.level_raised_by_model?.length > 0 && (
            <p className="text-neuro-warn">
              The rules said {risk.rule_based_bucket}. The {risk.level_raised_by_model.join(" and ")} model raised it
              to {risk.overall_bucket}; a clinician should check this.
            </p>
          )}
          {Object.entries(risk.ml_estimates).map(([kind, m]: any) => (
            <div key={kind}>
              <span className="font-medium capitalize">{kind}: </span>
              {m.status === "predicted" ? (
                <span>
                  {Math.round(m.probability * 100)}% (range {Math.round(m.range_5_95[0] * 100)}–
                  {Math.round(m.range_5_95[1] * 100)}%). Moved most by{" "}
                  {m.drivers.map((d: any) => `${d.input.replace("__", " ").replaceAll("_", " ")} ${d.value}`).join(", ")}.
                </span>
              ) : (
                <span className="text-neuro-muted">not available: {String(m.reason).replaceAll("_", " ")}.</span>
              )}
            </div>
          ))}
        </div>
      )}

      <div className="card">
        <h2 className="font-semibold mb-3">Main contributing factors</h2>
        {elevatedFactors.length === 0 && (
          <div className="text-sm text-neuro-muted">
            {risk.insufficient_information ? "Risk factors could not be checked." : "No elevated risk factors detected."}
          </div>
        )}
        <div className="space-y-3">
          {elevatedFactors.map(([name, value]: any) => (
            <div key={name}>
              <div className="flex justify-between text-sm mb-1">
                <span>{FACTOR_LABELS[name] || name}</span>
                <span className="text-neuro-muted">score {Number(value).toFixed(2)} of 1</span>
              </div>
              <div className="h-2 rounded-full bg-neuro-panel2 overflow-hidden">
                <div className="h-full bg-gradient-to-r from-neuro-accent to-neuro-high" style={{ width: `${Math.round(value * 100)}%` }} />
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="card">
        <h2 className="font-semibold mb-2">Protective / uncertain factors</h2>
        {uncertainFactors.length === 0 ? (
          <div className="text-sm text-neuro-muted">No missing information flagged.</div>
        ) : (
          <ul className="list-disc list-inside text-sm space-y-1 text-neuro-muted">
            {uncertainFactors.map((f, i) => (
              <li key={i}>{f}</li>
            ))}
          </ul>
        )}
      </div>

      <div className="card">
        <h2 className="font-semibold mb-2">Why this matters</h2>
        <p className="text-sm text-neuro-text">{riskResult.reasoning_summary || "No explanation available."}</p>
      </div>

      <div className="card">
        <h2 className="font-semibold mb-2">Recommended urgency</h2>
        <p className="text-sm text-neuro-text">{risk.insufficient_information
            ? "Urgency could not be judged from what was entered. Seek urgent care for anything sudden or severe."
            : URGENCY_TEXT[risk.overall_bucket] || "Unknown."}</p>
        <div className="text-[11px] text-neuro-muted mt-2">
          This is general decision-support guidance, not a substitute for professional medical evaluation.
        </div>
      </div>
    </div>
  );
}

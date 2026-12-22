"use client";

import Link from "next/link";
import { usePatient } from "@/components/PatientContext";
import ReportSymptomsButton from "@/components/ReportSymptomsButton";
import { EmptyState, PageHeader } from "@/components/ui";
import RiskBadge from "@/components/RiskBadge";
import { RISK_LABEL, RISK_MEANING, riskOf, type RiskCategory } from "@/lib/risk";

// Fixed sentences, one per category. No model phrases urgency.
const URGENCY_TEXT: Record<RiskCategory, string> = {
  LOW: "Routine follow-up. Report again if anything changes.",
  MEDIUM: "Plan a visit to a clinician.",
  HIGH: "See a clinician soon.",
  EMERGENCY: "Call your emergency number or go to emergency care now.",
  UNASSESSABLE: "Urgency could not be judged from what was entered. Seek urgent care for anything sudden or severe.",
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
            action={<ReportSymptomsButton patientId={patientId} />}>
            Describe the symptoms in the patient&apos;s own words to get candidate conditions, rule-based risk, evidence and next steps.
          </EmptyState>
        </div>
      </>
    );
  }

  const risk = riskOf(latestWorkflow);
  const riskResult = latestWorkflow.agent_results?.risk_stratification_agent || {};
  const rules = riskResult.raw_payload || {};
  const diagnostic = latestWorkflow.agent_results?.neuro_diagnostic_agent?.raw_payload || {};
  const dataIntake = latestWorkflow.agent_results?.data_intake_agent?.raw_payload || {};

  const scores = Object.entries(risk.scores ?? rules.heuristic_scores ?? {});
  const reasons = risk.reasons ?? [];
  const missing = risk.missing ?? [];
  const contradictions = risk.contradictions ?? [];
  const uncertainFactors = [
    ...(diagnostic.missing_information || []),
    ...(dataIntake.missing_data || []).map((m: string) => `missing data: ${m.replaceAll("_", " ")}`),
  ];

  return (
    <div className="max-w-3xl space-y-6">
      <PageHeader title="Risk" subtitle="Decided by fixed rules, for a clinician to review. It is not a validated clinical risk score." />
      <div className="card py-8 text-center" role="region" aria-label="Current risk">
        <div className="mb-2 text-xs text-neuro-muted">Current risk</div>
        <RiskBadge risk={risk} size="lg" />
        <p className="mx-auto mt-3 max-w-md text-sm">{risk.statement || RISK_MEANING[risk.category]}</p>
        {risk.category === "EMERGENCY" && risk.rule_category && (
          <p className="mx-auto mt-3 max-w-md text-xs text-neuro-muted">
            Rule score, separate from the emergency: {RISK_LABEL[risk.rule_category].toLowerCase()}. It does not lower the emergency.
          </p>
        )}
      </div>

      <div className="card">
        <h2 className="mb-2 font-semibold">Why</h2>
        {reasons.length === 0
          ? <p className="text-sm text-neuro-muted">{risk.category === "EMERGENCY" ? "The emergency rules matched words in the report." : risk.category === "UNASSESSABLE" ? "The rules did not have enough to go on." : "The rules recorded no warning point."}</p>
          : (
            <ul className="space-y-2 text-sm">
              {reasons.map((r, i) => (
                <li key={i} className="row">{r.text}{r.source && <span className="block text-xs text-neuro-muted">From: {String(r.source).replaceAll("_", " ")}</span>}</li>
              ))}
            </ul>
          )}
      </div>

      {contradictions.length > 0 && (
        <div className="card">
          <h2 className="mb-2 font-semibold">Points that do not agree</h2>
          <ul className="list-disc space-y-1 pl-5 text-sm">{contradictions.map((c) => <li key={c}>{c}</li>)}</ul>
        </div>
      )}

      {missing.length > 0 && (
        <div className="card">
          <h2 className="mb-1 font-semibold">What is missing</h2>
          <p className="mb-2 text-sm text-neuro-muted">Knowing this would let the rules say more.</p>
          <ul className="list-disc space-y-1 pl-5 text-sm">{missing.map((m) => <li key={m.text}>{m.text}</li>)}</ul>
          <div className="mt-3"><ReportSymptomsButton patientId={patientId} /></div>
        </div>
      )}

      {rules.ml_estimates && (
        <div className="card text-sm space-y-2">
          <h2 className="font-semibold">Trained models (research only, separate from the rules)</h2>
          {rules.level_raised_by_model?.length > 0 && (
            <p className="text-neuro-warn">
              The rules said {rules.rule_based_bucket}. The {rules.level_raised_by_model.join(" and ")} model raised it
              to {rules.overall_bucket}; a clinician should check this.
            </p>
          )}
          {Object.entries(rules.ml_estimates).map(([kind, m]: any) => (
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
        <h2 className="font-semibold">Rule scores</h2>
        <p className="mb-3 text-xs text-neuro-muted">0 means no evidence was found for it, not that it is excluded.</p>
        {scores.length === 0 && <div className="text-sm text-neuro-muted">No score was recorded.</div>}
        <div className="space-y-3">
          {scores.map(([name, value]: any) => (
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
        <h2 className="font-semibold mb-2">Other information that was not available</h2>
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
        <p className="text-sm text-neuro-text">{URGENCY_TEXT[risk.category]}</p>
        <div className="text-[11px] text-neuro-muted mt-2">
          This is general decision-support guidance, not a substitute for professional medical evaluation.
        </div>
      </div>
    </div>
  );
}

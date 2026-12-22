"use client";

import { currentSymptoms } from "@/lib/visit";
import { useState } from "react";
import Link from "next/link";
import { usePatient } from "@/components/PatientContext";
import ReportSymptomsButton from "@/components/ReportSymptomsButton";
import RiskBadge from "@/components/RiskBadge";
import { RISK_LABEL, riskOf } from "@/lib/risk";
import { EmptyState, PageHeader } from "@/components/ui";
import ResearchPanel from "@/components/ResearchPanel";
import { candidateScore, SIMILARITY_NOTE } from "@/lib/scores";
import FinalExplanation from "@/components/FinalExplanation";
import RecoveryLog from "@/components/RecoveryLog";
import TemplateResult from "@/components/TemplateResult";
import VerificationNotice from "@/components/VerificationNotice";

export default function AnalysisPage() {
  const { patientId, latestAssessment, latestWorkflow } = usePatient();
  const [expanded, setExpanded] = useState<string | null>(null);
  const [explainLevel, setExplainLevel] = useState<"simple" | "detailed" | "technical">("simple");

  if (!latestWorkflow) {
    return (
      <>
        <PageHeader title="Analysis" />
        <div className="card">
          <EmptyState icon="diagnostics" title="No analysis yet"
            action={<ReportSymptomsButton patientId={patientId} />}>
            Describe the symptoms in the patient&apos;s own words to get candidate conditions, rule-based risk, evidence and next steps.
          </EmptyState>
        </div>
      </>
    );
  }

  const diagnostic = latestWorkflow.agent_results?.neuro_diagnostic_agent || {};
  const diagPayload = diagnostic.raw_payload || {};
  const removed = new Set((latestWorkflow.verification?.removed_candidates || []).map((c: any) => c.disease_id));
  const candidates = (diagPayload.candidate_conditions || []).filter((c: any) => !removed.has(c.disease_id));
  const risk = latestWorkflow.agent_results?.risk_stratification_agent?.raw_payload || {};
  const knowledge = latestWorkflow.agent_results?.knowledge_agent?.raw_payload || {};
  const extracted = latestAssessment?.extracted_json || {};

  return (
    <div className="space-y-6">
      <PageHeader title="Analysis" subtitle="Candidate conditions, their reasons, and what is still unknown." actions={<RiskBadge risk={riskOf(latestWorkflow)} />} />
      <VerificationNotice verification={latestWorkflow.verification} />
      <FinalExplanation presentation={latestWorkflow.verification?.presentation} />
      <TemplateResult presentation={latestWorkflow.verification?.presentation} />
      <RecoveryLog entries={latestWorkflow.verification?.recovery} />
      <div className="card">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="card-title mb-1">Possible neurological conditions considered</h2>
          <button type="button" onClick={() => window.print()} className="print:hidden text-xs border border-neuro-border rounded-md px-2 py-1">
            Print or save as PDF
          </button>
        </div>
        <p className="text-xs text-neuro-muted mb-4">
          {latestWorkflow.verification?.presentation?.kind === "fixed_template" && !String(latestWorkflow.verification.presentation.reason).startsWith("synthesis_") && "Detailed working for a clinician, not checked by AI verification. "}
          These are automated candidate conditions for clinician review — not a confirmed diagnosis. {SIMILARITY_NOTE}
        </p>
        <div className="space-y-3">
          {candidates.map((c: any, i: number) => (
            <div key={c.disease_id} className="border border-neuro-border rounded-lg p-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <span className="text-neuro-muted text-sm">{i + 1}.</span>
                  <Link href={`/patient/${patientId}/analysis/${c.disease_id}`} className="font-medium hover:text-neuro-accent">
                    {c.preferred_name}
                  </Link>
                </div>
                <span className="badge badge-info">{candidateScore(c).label} {candidateScore(c).value.toFixed(2)}</span>
              </div>
              <div className="h-1.5 rounded-full bg-neuro-panel2 overflow-hidden mt-2">
                <div
                  className="h-full bg-gradient-to-r from-neuro-accent to-neuro-accent2"
                  style={{ width: `${Math.round(candidateScore(c).value * 100)}%` }}
                />
              </div>
              <button onClick={() => setExpanded(expanded === c.disease_id ? null : c.disease_id)} className="text-xs text-neuro-accent mt-2">
                {expanded === c.disease_id ? "Hide" : "Why was this considered?"}
              </button>
              {expanded === c.disease_id && (
                <ul className="text-xs text-neuro-muted mt-2 list-disc list-inside space-y-1">
                  {c.recovered_by_ai && <li>Found only after AI matched the patient&apos;s words to knowledge-base terms. Less certain than the others.</li>}
                  {(c.matched_terms || []).length > 0 && <li>Matched symptom terms: {c.matched_terms.join(", ")}</li>}
                  <li>
                    Retrieval method:{" "}
                    {c.retrieval_method === "semantic_embedding" ? "semantic similarity search" : "keyword overlap (fallback)"}
                  </li>
                  {extracted.duration && <li>Reported duration: {extracted.duration}</li>}
                  {extracted.progression && <li>Progression: {extracted.progression}</li>}
                </ul>
              )}
            </div>
          ))}
          {candidates.length === 0 && <div className="text-sm text-neuro-muted">No candidate conditions matched the reported symptoms.</div>}
        </div>
        {diagPayload.missing_information?.length > 0 && (
          <div className="text-xs text-neuro-warn mt-3">⚠ {diagPayload.missing_information.join(" ")}</div>
        )}
        {diagPayload.red_flags?.length > 0 && (
          <div className="text-xs text-neuro-warn mt-2">
            Warning signs to check for in these conditions (a general checklist from the knowledge base, not findings
            detected in this patient): {diagPayload.red_flags.join(", ")}
          </div>
        )}
      </div>

      <ResearchPanel patientId={patientId} part="diagnosis" />

      <div className="card">
        <div className="flex items-center justify-between mb-3 flex-wrap gap-2">
          <h2 className="font-semibold">Explain Result</h2>
          <div className="flex gap-1 text-xs">
            {(["simple", "detailed", "technical"] as const).map((l) => (
              <button
                key={l}
                onClick={() => setExplainLevel(l)}
                className={`px-2 py-1 rounded-md border capitalize ${
                  explainLevel === l ? "border-neuro-accent text-neuro-accent" : "border-neuro-border text-neuro-muted"
                }`}
              >
                {l}
              </button>
            ))}
          </div>
        </div>

        {explainLevel === "simple" && <p className="text-sm text-neuro-text">{diagnostic.reasoning_summary || "No explanation available."}</p>}

        {explainLevel === "detailed" && (
          <div className="text-sm space-y-2">
            <div>
              <span className="font-medium">Symptom contribution: </span>
              {currentSymptoms(extracted.symptoms).map((s: any) => s.name).join(", ") || "none extracted"}
            </div>
            <div>
              <span className="font-medium">Clinical feature contribution: </span>
              {(extracted.associated_features || []).join(", ") || "none"}, duration {extracted.duration || "unspecified"}, progression{" "}
              {extracted.progression || "unspecified"}
            </div>
            <div>
              <span className="font-medium">Model contribution: </span>
              {candidates.length} candidate(s) via{" "}
              {candidates[0]?.retrieval_method === "semantic_embedding" ? "semantic retrieval" : "lexical fallback"}; similarity scores are not
              probabilities and this is not a validated classifier
            </div>
            <div>
              <span className="font-medium">Knowledge contribution: </span>
              {knowledge.citations?.length || 0} evidence citation(s) retrieved
            </div>
            <div>
              <span className="font-medium">Risk contribution: </span>{RISK_LABEL[riskOf(latestWorkflow).category].toLowerCase()}
            </div>
            <div>
              <span className="font-medium">Uncertainty: </span>
              {diagPayload.missing_information?.join("; ") || "none flagged"}
            </div>
          </div>
        )}

        {explainLevel === "technical" && (
          <pre className="text-xs text-neuro-muted whitespace-pre-wrap overflow-x-auto max-h-96 overflow-y-auto">
            {JSON.stringify({ diagnostic: diagPayload, risk, knowledge, extracted }, null, 2)}
          </pre>
        )}
      </div>
    </div>
  );
}

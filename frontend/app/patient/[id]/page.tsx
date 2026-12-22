"use client";

import { readableText } from "@/lib/format";
import { useState } from "react";
import Link from "next/link";
import { usePatient } from "@/components/PatientContext";
import { loadSession } from "@/lib/api";
import RiskBadge from "@/components/RiskBadge";
import ChangesOverTime from "@/components/ChangesOverTime";
import { currentSymptoms, visitTime } from "@/lib/visit";
import ReportSymptomsButton from "@/components/ReportSymptomsButton";
import SavedAssessments from "@/components/SavedAssessments";
import { RISK_MEANING, riskOf } from "@/lib/risk";
import AgentActivityPanel from "@/components/AgentActivityPanel";
import ConsensusPanel from "@/components/ConsensusPanel";
import PersonalizationPanel from "@/components/PersonalizationPanel";
import ActionsPanel from "@/components/ActionsPanel";
import AlertCenter from "@/components/AlertCenter";
import TimelinePanel from "@/components/TimelinePanel";
import { EmptyState, ErrorState, PageHeader } from "@/components/ui";
import { candidateScore } from "@/lib/scores";

export default function PatientDashboard() {
  const { patientId, assessments, latestAssessment, latestWorkflow, alerts, timeline, refreshAll, loadingWorkflow, sideError } = usePatient();
  const [showPipeline, setShowPipeline] = useState(false);
  const { role } = loadSession();

  if (loadingWorkflow) {
    return <div className="text-sm text-neuro-muted">Loading assessment…</div>;
  }

  if (!latestWorkflow) {
    return (
      <>
        <PageHeader title="Summary" />
        <div className="card">
          <EmptyState icon="diagnostics" title="No assessment yet"
            action={<ReportSymptomsButton patientId={patientId} />}>
            Describe the symptoms in the patient&apos;s own words to get candidate conditions, rule-based risk, evidence and next steps.
          </EmptyState>
        </div>
      </>
    );
  }

  const diagnostic = latestWorkflow.agent_results?.neuro_diagnostic_agent?.raw_payload || {};
  const risk = riskOf(latestWorkflow);
  const personalization = latestWorkflow.agent_results?.personalization_agent?.raw_payload || {};
  const removed = new Set((latestWorkflow.verification?.removed_candidates || []).map((c: any) => c.disease_id));
  const topCandidates = (diagnostic.candidate_conditions || []).filter((c: any) => !removed.has(c.disease_id)).slice(0, 3);
  const extracted = latestAssessment?.extracted_json || {};

  return (
    <div className="space-y-4">
      <PageHeader title="Summary" subtitle="From the most recent assessment. Automated output, awaiting clinician review."
        actions={<ReportSymptomsButton patientId={patientId} />} />
      {latestWorkflow.is_emergency && (
        <div className="rounded-lg border border-neuro-critical bg-neuro-critical/10 px-4 py-3 text-sm text-neuro-critical font-medium">
          The emergency rules matched what was described in the latest report. If this is happening now, call your
          emergency number. Do not wait for this result.
        </div>
      )}

      {sideError && <ErrorState message={`Alerts and timeline could not be loaded. ${sideError}`} onRetry={refreshAll} />}
      {latestWorkflow.persisted === false && (
        <div className="rounded-lg border border-neuro-critical bg-neuro-critical/10 px-4 py-3 text-sm text-neuro-critical">
          This result could not be saved to the record. Do not rely on it appearing in history; repeat the assessment later.
        </div>
      )}
      {latestWorkflow.degraded && (
        <div className="rounded-lg border border-neuro-border bg-neuro-lav px-4 py-3 text-sm">
          Incomplete analysis: {(latestWorkflow.failed_agents || []).join(", ")} did not complete. Treat the findings below as partial.
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="card">
          <div className="text-xs text-neuro-muted mb-1">Main symptoms reported</div>
          <div className="flex flex-wrap gap-1">
            {currentSymptoms(extracted.symptoms).map((s: any, i: number) => (
              <span key={i} className="badge badge-info">
                {s.name}
              </span>
            ))}
            {currentSymptoms(extracted.symptoms).length === 0 && <span className="text-sm text-neuro-muted">none extracted</span>}
          </div>
        </div>
        <div className="card">
          <div className="text-xs text-neuro-muted mb-1">Current risk</div>
          <RiskBadge risk={risk} size="lg" />
          <p className="mt-2 text-xs text-neuro-muted">{risk.statement || RISK_MEANING[risk.category]}</p>
          <Link href={`/patient/${patientId}/risk`} className="block text-xs text-neuro-accent mt-2">
            Why? &rarr;
          </Link>
        </div>
        <div className="card">
          <div className="text-xs text-neuro-muted mb-1">Last updated</div>
          <div className="text-sm">{latestAssessment ? visitTime(latestAssessment) : new Date(latestWorkflow.started_at).toLocaleString()}</div>
          {latestAssessment?.workflow_id && (
            <Link href={`/patient/${patientId}/history/${latestAssessment.workflow_id}`} className="block text-xs text-neuro-accent mt-2">
              Open this assessment &rarr;
            </Link>
          )}
        </div>
      </div>

      <section className="card" aria-label="Assessment history">
        <div className="mb-3 flex items-center justify-between gap-2">
          <h2 className="font-semibold">Saved assessments</h2>
          <Link href={`/patient/${patientId}/history`} className="text-xs text-neuro-accent">All {assessments.length} saved &rarr;</Link>
        </div>
        <SavedAssessments patientId={patientId} assessments={assessments} limit={5} />
      </section>

      <ChangesOverTime workflow={latestWorkflow} />

      <div className="card">
        <div className="flex items-center justify-between mb-3">
          <h2 className="font-semibold">Candidate conditions considered</h2>
          <Link href={`/patient/${patientId}/analysis`} className="text-xs text-neuro-accent">
            Full analysis &rarr;
          </Link>
        </div>
        {topCandidates.length === 0 && <div className="text-sm text-neuro-muted">No candidate conditions matched.</div>}
        <div className="space-y-2">
          {topCandidates.map((c: any) => (
            <div key={c.disease_id} className="flex items-center justify-between border border-neuro-border rounded-lg px-3 py-2">
              <span className="text-sm">{c.preferred_name}</span>
              <span className="text-xs text-neuro-muted">
                {candidateScore(c).label} {candidateScore(c).value.toFixed(2)}
                {c.history_prior_applied && " · includes a boost because it is already on record"}
                {c.in_patient_record && !c.history_prior_applied && " · already on record (does not change the score)"}
              </span>
            </div>
          ))}
        </div>
        <div className="text-[11px] text-neuro-muted mt-3">
          Automated symptom matching for clinician review — not a confirmed diagnosis.
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="card">
          <h2 className="font-semibold mb-2">Recommended next action</h2>
          <p className="text-sm text-neuro-text">
            {latestWorkflow.is_emergency
              ? "Seek immediate emergency medical care."
              : readableText(personalization.monitoring_plan?.[0]) || "No specific action suggested yet."}
          </p>
          <Link href={`/patient/${patientId}/next-steps`} className="block text-xs text-neuro-accent mt-2">
            See full next steps &rarr;
          </Link>
        </div>
        <div className="card">
          <h2 className="font-semibold mb-2">Ask the AI Assistant</h2>
          <p className="text-sm text-neuro-muted mb-3">Ask in your own words about any saved assessment, a change over time, or what to do next.</p>
          <Link
            href={`/patient/${patientId}/chat`}
            className="btn btn-primary"
          >
            Open AI Assistant
          </Link>
        </div>
      </div>

      <div>
        <button onClick={() => setShowPipeline((v) => !v)} className="text-sm text-neuro-accent mb-3">
          {showPipeline ? "Hide" : "Show"} analysis pipeline (technical detail) {showPipeline ? "▲" : "▼"}
        </button>
        {showPipeline && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="lg:col-span-2 space-y-6">
              <AgentActivityPanel agentResults={latestWorkflow.agent_results || {}} corrected={latestWorkflow.verification?.corrected_summaries || {}} />
              <ConsensusPanel consensus={latestWorkflow.consensus} />
              <PersonalizationPanel agentResults={latestWorkflow.agent_results || {}} />
            </div>
            <div className="space-y-6">
              <ActionsPanel actions={latestWorkflow.proposed_actions || []} role={role} onChanged={refreshAll} />
              <AlertCenter alerts={alerts} onChanged={refreshAll} unavailable={!!sideError} />
              <TimelinePanel events={latestWorkflow.audit_trail || timeline} />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

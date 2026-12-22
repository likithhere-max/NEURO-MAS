"use client";

import { readableText } from "@/lib/format";
import { useState } from "react";
import Link from "next/link";
import { usePatient } from "@/components/PatientContext";
import { loadSession } from "@/lib/api";
import RiskBadge from "@/components/RiskBadge";
import AgentActivityPanel from "@/components/AgentActivityPanel";
import ConsensusPanel from "@/components/ConsensusPanel";
import PersonalizationPanel from "@/components/PersonalizationPanel";
import ActionsPanel from "@/components/ActionsPanel";
import AlertCenter from "@/components/AlertCenter";
import TimelinePanel from "@/components/TimelinePanel";
import { EmptyState, ErrorState, PageHeader } from "@/components/ui";
import { candidateScore } from "@/lib/scores";

export default function PatientDashboard() {
  const { patientId, latestAssessment, latestWorkflow, alerts, timeline, refreshAll, loadingWorkflow, sideError } = usePatient();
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
            action={<Link href={`/patient/${patientId}/assessment`} className="btn btn-primary">Start Symptom Assessment</Link>}>
            Describe the symptoms in the patient&apos;s own words to get candidate conditions, rule-based risk, evidence and next steps.
          </EmptyState>
        </div>
      </>
    );
  }

  const diagnostic = latestWorkflow.agent_results?.neuro_diagnostic_agent?.raw_payload || {};
  const risk = latestWorkflow.agent_results?.risk_stratification_agent?.raw_payload || {};
  const personalization = latestWorkflow.agent_results?.personalization_agent?.raw_payload || {};
  const removed = new Set((latestWorkflow.verification?.removed_candidates || []).map((c: any) => c.disease_id));
  const topCandidates = (diagnostic.candidate_conditions || []).filter((c: any) => !removed.has(c.disease_id)).slice(0, 3);
  const extracted = latestAssessment?.extracted_json || {};

  return (
    <div className="space-y-4">
      <PageHeader title="Summary" subtitle="From the most recent assessment. Automated output, awaiting clinician review." />
      {latestWorkflow.is_emergency && (
        <div className="rounded-lg border border-neuro-critical bg-neuro-critical/10 px-4 py-3 text-sm text-neuro-critical font-medium">
          ⚠ Deterministic emergency detector triggered on this assessment — independent of agent consensus. If this
          reflects a real emergency, seek immediate care.
        </div>
      )}

      {sideError && <ErrorState message={`Alerts and timeline could not be loaded. ${sideError}`} onRetry={refreshAll} />}
      {latestWorkflow.persisted === false && (
        <div className="rounded-lg border border-neuro-critical bg-neuro-critical/10 px-4 py-3 text-sm text-neuro-critical">
          This result could not be saved to the record. Do not rely on it appearing in history; repeat the assessment later.
        </div>
      )}
      {latestWorkflow.degraded && (
        <div className="rounded-lg border border-neuro-warn bg-neuro-warn/10 px-4 py-3 text-sm">
          Incomplete analysis: {(latestWorkflow.failed_agents || []).join(", ")} did not complete. Treat the findings below as partial.
        </div>
      )}

      {risk.insufficient_information && (
        <p role="status" className="notice notice-warn">
          There was not enough in this assessment to judge risk. This does not mean the risk is low. Describe what happens,
          when and how often, or speak to a clinician. If something is sudden or severe, seek urgent care.
        </p>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="card">
          <div className="text-xs text-neuro-muted mb-1">Main symptoms reported</div>
          <div className="flex flex-wrap gap-1">
            {(extracted.symptoms || []).map((s: any, i: number) => (
              <span key={i} className="badge badge-info">
                {s.name}
              </span>
            ))}
            {(extracted.symptoms || []).length === 0 && <span className="text-sm text-neuro-muted">none extracted</span>}
          </div>
        </div>
        <div className="card">
          <div className="text-xs text-neuro-muted mb-1">Current risk</div>
          <RiskBadge bucket={risk.overall_bucket} size="lg" insufficient={risk.insufficient_information} />
          <Link href={`/patient/${patientId}/risk`} className="block text-xs text-neuro-accent mt-2">
            Why? &rarr;
          </Link>
        </div>
        <div className="card">
          <div className="text-xs text-neuro-muted mb-1">Last updated</div>
          <div className="text-sm">{new Date(latestWorkflow.started_at).toLocaleString()}</div>
          <Link href={`/patient/${patientId}/assessment`} className="block text-xs text-neuro-accent mt-2">
            Update assessment &rarr;
          </Link>
        </div>
      </div>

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
          <p className="text-sm text-neuro-muted mb-3">Ask about your assessment, risk, or what to do next.</p>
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

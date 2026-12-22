"use client";

// One saved assessment, exactly as it was stored: the words of that report, its own symptoms, agents, checks and result.
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";
import { RISK_MEANING, riskOf } from "@/lib/risk";
import { visitTime } from "@/lib/visit";
import AgentActivityPanel from "@/components/AgentActivityPanel";
import AssessmentSummary from "@/components/AssessmentSummary";
import { normalizeWorkflowFromGet, usePatient } from "@/components/PatientContext";
import RiskBadge from "@/components/RiskBadge";
import { reportedText } from "@/components/SavedAssessments";
import { ErrorState, Loading, PageHeader } from "@/components/ui";

export default function SavedAssessmentPage() {
  const { patientId, assessments } = usePatient();
  const workflowId = useParams()?.workflowId as string;
  const [workflow, setWorkflow] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback((live: () => boolean = () => true) => {
    setWorkflow(null);
    setError(null);
    api.getWorkflow(workflowId).then((wf: any) => {
      if (!live()) return;
      if (wf.patient_id !== patientId) setError("This assessment does not belong to this patient.");
      else setWorkflow(normalizeWorkflowFromGet(wf));
    }).catch((e: any) => live() && setError(friendlyMessage(e.message)));
  }, [workflowId, patientId]);
  useEffect(() => {
    let live = true;
    load(() => live);
    return () => { live = false; };
  }, [load]);

  const back = <Link href={`/patient/${patientId}/history`} className="link text-sm">&larr; All saved assessments</Link>;
  if (error) return <div className="space-y-3">{back}<ErrorState message={`This assessment could not be opened. ${error}`} onRetry={() => load()} /></div>;
  if (!workflow) return <Loading label="Loading assessment…" />;

  const row = assessments.find((a) => a.workflow_id === workflowId);
  const risk = riskOf(workflow);
  const symptoms: any[] = row?.extracted_json?.symptoms ?? [];
  const number = row?.number;
  return (
    <div className="space-y-4">
      {back}
      <PageHeader title={number ? `Assessment ${number}` : "Saved assessment"}
        subtitle={`${row ? visitTime(row) : new Date(workflow.started_at).toLocaleString()}${row?.follow_up ? " · follow-up of an earlier report" : ""}`} />
      {workflow.is_emergency && (
        <p role="alert" className="notice notice-critical font-medium">
          This report was flagged as a possible emergency. If it is happening now, call your emergency number.
        </p>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        <section className="card md:col-span-2" aria-label="What was reported">
          <h2 className="card-title mb-2">What was reported</h2>
          {row?.visit_date && (
            <p className="mb-2 text-xs text-neuro-muted">
              Visit on {visitTime(row)} · saved on {new Date(row.created_at).toLocaleString()}{row.record_origin === "synthetic" && " · synthetic record"}
            </p>
          )}
          <p className="whitespace-pre-wrap text-sm">{row ? reportedText(row) : "The original words of this entry were not found."}</p>
        </section>
        <section className="card" aria-label="Symptoms read from it">
          <h2 className="card-title mb-2">Symptoms read from it</h2>
          {symptoms.length === 0 ? <p className="text-sm text-neuro-muted">No symptom was read.</p> : (
            <ul className="space-y-1.5 text-sm">
              {symptoms.map((s, i) => {
                const more = [s.status && s.status !== "present" ? s.status : null, s.laterality, s.frequency, s.severity, s.onset, s.progression].filter(Boolean).join(" · ");
                return (
                  <li key={i}>
                    <span className="font-medium">{s.name}</span>{more && <span className="text-neuro-muted"> · {more}</span>}
                    {s.evidence_quote && <span className="block text-xs text-neuro-muted">&ldquo;{s.evidence_quote}&rdquo;</span>}
                  </li>
                );
              })}
            </ul>
          )}
        </section>
        <section className="card" aria-label="Risk">
          <h2 className="card-title mb-2">Risk</h2>
          <RiskBadge risk={risk} size="lg" />
          <p className="mt-2 text-sm text-neuro-muted">{risk.statement || RISK_MEANING[risk.category]}</p>
          {(risk.reasons ?? []).length > 0 && (
            <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">{risk.reasons!.map((r, i) => <li key={i}>{r.text}</li>)}</ul>
          )}
        </section>
      </div>
      <AssessmentSummary workflow={workflow} showRisk={false} />
      <AgentActivityPanel agentResults={workflow.agent_results} corrected={workflow.verification?.corrected_summaries || {}} />
    </div>
  );
}

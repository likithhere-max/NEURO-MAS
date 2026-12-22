"use client";

// The result of one run, on one screen. Every line comes from the agents' own output.
import { actionStatusLabel } from "@/lib/labels";
import { metricLabel } from "@/lib/format";
import { candidateScore } from "@/lib/scores";
import FinalExplanation from "@/components/FinalExplanation";
import RecoveryLog from "@/components/RecoveryLog";
import TemplateResult from "@/components/TemplateResult";
import VerificationNotice from "@/components/VerificationNotice";

const RISK_BADGE: Record<string, string> = { low: "badge-ok", moderate: "badge-warn", medium: "badge-warn", high: "badge-high", critical: "badge-critical", emergency: "badge-critical" };

export default function AssessmentSummary({ workflow }: { workflow: any }) {
  const results: Record<string, any> = workflow?.agent_results ?? {};
  // The same candidates and score the Summary and Analysis screens show, so one run never shows two numbers.
  // Candidates the output checks removed are not shown (the check list says which and why).
  const removed = new Set((workflow?.verification?.removed_candidates ?? []).map((c: any) => c.disease_id));
  const conditions: any[] = (results.neuro_diagnostic_agent?.raw_payload?.candidate_conditions ?? [])
    .filter((c: any) => !removed.has(c.disease_id)).slice(0, 3);
  const medication = results.medication_safety_agent;
  const medFindings: any[] = medication?.findings ?? [];
  const risk: string | undefined = results.risk_stratification_agent?.raw_payload?.overall_bucket;
  // "low" from too little information is not low risk (it was shown as a green "low" before 22 Dec 2026).
  const riskUnknown: boolean = Boolean(results.risk_stratification_agent?.raw_payload?.insufficient_information);
  const monitoring: any[] = results.longitudinal_agent?.findings ?? [];
  const metricOf = (f: any) => String(f.label).split(":")[1] ?? String(f.label);
  const trends = monitoring.filter((f) => String(f.label).startsWith("trend:") && /deteriorat|worsen/i.test(f.detail));
  const unusual = [...new Set(monitoring.filter((f) => String(f.label).startsWith("personal_anomaly:")).map(metricOf))];
  const actions: any[] = workflow?.proposed_actions ?? [];
  // Without a completed AI review the server's fixed template replaces the condition list and the risk level.
  // When the review completed and only the final AI text is missing, the agents' reviewed results stay visible.
  const presentation = workflow?.verification?.presentation;
  const template = presentation?.kind === "fixed_template" && !String(presentation.reason).startsWith("synthesis_") ? presentation : null;
  const finished = (r: any) => r?.status === "completed";

  return (
    <div className="grid gap-4 md:grid-cols-2">
      <div className="md:col-span-2">
        <VerificationNotice verification={workflow?.verification} />
      </div>
      {presentation && (
        <div className="md:col-span-2">
          {presentation.kind === "ai_synthesis" ? <FinalExplanation presentation={presentation} /> : <TemplateResult presentation={presentation} />}
        </div>
      )}
      {workflow?.verification?.recovery?.length > 0 && <div className="md:col-span-2"><RecoveryLog entries={workflow.verification.recovery} /></div>}
      {!template && <section className="card">
        <h3 className="card-title">Conditions worth considering</h3>
        <p className="card-sub mb-3">From how closely the wording matches. Not a diagnosis, and not a probability.</p>
        {conditions.length === 0 ? (
          <p className="text-sm text-neuro-muted">No condition was matched.</p>
        ) : (
          <ul className="space-y-2">
            {conditions.map((h) => (
              <li key={h.disease_id} className="row flex flex-wrap items-center justify-between gap-2 text-sm">
                <span className="font-medium">{h.preferred_name}</span>
                <span className="badge badge-info">{candidateScore(h).label} {candidateScore(h).value.toFixed(2)}</span>
                {h.recovered_by_ai && <span className="w-full text-xs text-neuro-muted">Found only after AI matched your words to knowledge-base terms. Less certain than the others.</span>}
                {h.history_prior_applied && <span className="w-full text-xs text-neuro-muted">Scored higher because it is already on this record.</span>}
              </li>
            ))}
          </ul>
        )}
      </section>}

      <section className="card">
        <h3 className="card-title">Medication safety</h3>
        <p className="card-sub mb-3">Rule table and allergy list. It never proposes a dose change.</p>
        {medication?.status === "insufficient_data" ? (
          <p className="text-sm text-neuro-muted">No medicines are on this record, so nothing was checked. That is not proof that there are none.</p>
        ) : !finished(medication) ? (
          <p className="notice notice-warn">The medication check did not finish. Nothing can be said about safety.</p>
        ) : medFindings.length === 0 ? (
          <p className="text-sm text-neuro-muted">The rules raised nothing. That is not proof the combination is safe.</p>
        ) : (
          <ul className="space-y-2">
            {medFindings.map((f) => (
              <li key={f.label} className="row text-sm">
                <span className={`badge ${f.severity === "high" ? "badge-critical" : "badge-warn"} mr-2`}>{f.severity ?? "check"}</span>
                {f.detail}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="card">
        <h3 className="card-title">{template ? "Monitoring" : "Risk and monitoring"}</h3>
        <p className="card-sub mb-3">{template ? "Changes in this patient's own readings." : "A rule-based level, not a validated clinical score."}</p>
        {template ? (trends.length === 0 && unusual.length === 0 && (
          <p className="text-sm text-neuro-muted">No change was flagged. That can also mean there are too few readings.</p>
        )) : risk && riskUnknown ? (
          <p className="text-sm text-neuro-muted">Risk could not be assessed: there was not enough measured information. This does not mean the risk is low.</p>
        ) : risk ? <span className={`badge ${RISK_BADGE[risk] ?? "badge-warn"}`}>Risk level: {risk}</span> : <p className="text-sm text-neuro-muted">No risk level was produced.</p>}
        {(trends.length > 0 || unusual.length > 0) && (
          <ul className="mt-3 list-disc space-y-1 pl-5 text-sm">
            {trends.slice(0, 3).map((f) => (
              <li key={f.label}>
                <span className="font-medium">{metricLabel(metricOf(f))}</span> is getting worse: {f.detail.split(";")[0]}
              </li>
            ))}
            {unusual.slice(0, 3).map((m) => (
              <li key={m}>
                <span className="font-medium">{metricLabel(m)}</span> is unusual compared with this patient&apos;s own history (a statistical signal).
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="card">
        <h3 className="card-title">Proposed next steps</h3>
        <p className="card-sub mb-3">A clinician decides. Nothing here is carried out by itself.</p>
        {actions.length === 0 ? (
          <p className="text-sm text-neuro-muted">No action was proposed.</p>
        ) : (
          <ul className="space-y-2">
            {actions.map((a) => (
              <li key={a.action_id} className="row text-sm">
                <span className="font-medium first-letter:uppercase">{metricLabel(String(a.action_type))}</span>
                <span className="badge badge-warn ml-2">{actionStatusLabel(a.status)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

"use client";

import { findingLabel } from "@/lib/format";
import { usePatient } from "@/components/PatientContext";
import { MedicationHistory } from "@/components/MedicationHistory";
import { AllergyList } from "@/components/AllergyList";
import { CardHeader, PageHeader } from "@/components/ui";
import { agentStatusStyle } from "@/lib/labels";

export default function MedicationsPage() {
  const { patientId, latestWorkflow, assessmentError } = usePatient();
  const safety = latestWorkflow?.agent_results?.medication_safety_agent;
  const findings: any[] = safety?.findings ?? [];
  const status = safety ? agentStatusStyle(safety.status) : null;

  return (
    <div className="max-w-4xl space-y-4">
      <PageHeader title="Medications" subtitle="A record of what was taken and when. It never suggests starting, stopping or changing a medicine." />
      <section className="card" aria-label="Medication safety check">
        <CardHeader title="Safety check from the last assessment"
          action={status && <span className={`badge ${status.badge}`}>{status.icon} {status.label}</span>} />
        {!safety ? (
          <p className="text-sm text-neuro-muted">
            {assessmentError ? "The result could not be loaded." : "No check has run for this patient."} This does not mean the medicines are safe together.
          </p>
        ) : (
          <>
            <p className="text-sm">{safety.reasoning_summary}</p>
            {findings.map((f, i) => (
              <div key={i} className="row mt-2 text-sm"><span className="font-semibold">{findingLabel(f.label)}</span> <span className="text-neuro-muted">{f.detail}</span></div>
            ))}
          </>
        )}
        <p className="mt-3 text-xs text-neuro-muted">No result, or no interaction found, is not proof that a combination is safe.</p>
      </section>
      <AllergyList patientId={patientId} />
      <MedicationHistory patientId={patientId} />
    </div>
  );
}

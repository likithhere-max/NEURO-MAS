"use client";

import Link from "next/link";
import { usePatient } from "@/components/PatientContext";
import { CaregiverManager } from "@/components/CaregiverManager";
import { ConsentCard, ExportCard } from "@/components/PrivacyControls";
import { CardHeader, Loading, PageHeader } from "@/components/ui";

export default function ProfilePage() {
  const { patient } = usePatient();
  if (!patient) return <Loading />;

  return (
    <div className="max-w-3xl space-y-4">
      <PageHeader title="Profile and access" subtitle="Recorded details, and who else may see this patient's information." />
      <div className="card">
        <CardHeader title="Patient details" action={<Link href={`/patient/${patient.id}/medications`} className="link text-xs">Medication history</Link>} />
        <dl className="grid gap-x-4 gap-y-3 text-sm sm:grid-cols-2">
          {[
            ["Full name", patient.full_name],
            ["Age", patient.age ?? "Not recorded"],
            ["Sex", patient.sex ?? "Not recorded"],
            ["Known conditions", patient.conditions?.length ? patient.conditions.join(", ") : "None recorded"],
          ].map(([k, v]) => (
            <div key={k}><dt className="field-label">{k}</dt><dd>{v}</dd></div>
          ))}
        </dl>
      </div>
      <CaregiverManager patientId={patient.id} />
      <ConsentCard patientId={patient.id} />
      <ExportCard patientId={patient.id} />
    </div>
  );
}

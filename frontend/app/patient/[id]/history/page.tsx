"use client";

import { usePatient } from "@/components/PatientContext";
import ReportSymptomsButton from "@/components/ReportSymptomsButton";
import SavedAssessments from "@/components/SavedAssessments";
import { EmptyState, PageHeader } from "@/components/ui";

export default function HistoryPage() {
  const { patientId, assessments } = usePatient();
  return (
    <div className="max-w-4xl space-y-4">
      <PageHeader title="Assessment history" subtitle="Every report is kept as its own entry, newest first."
        actions={<ReportSymptomsButton patientId={patientId} />} />
      <div className="card">
        {assessments.length === 0
          ? <EmptyState icon="records" title="No assessments yet">The first report will appear here.</EmptyState>
          : <SavedAssessments patientId={patientId} assessments={assessments} />}
      </div>
    </div>
  );
}

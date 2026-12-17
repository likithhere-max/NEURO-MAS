"use client";

import { useEffect } from "react";
import Link from "next/link";
import { useParams, usePathname, useRouter } from "next/navigation";
import { loadSession } from "@/lib/api";
import { PatientProvider, usePatient } from "@/components/PatientContext";
import TabNav from "@/components/TabNav";
import RiskBadge from "@/components/RiskBadge";
import { Avatar, ErrorState, Loading } from "@/components/ui";

// These pages would read "no assessment yet" (or restart the case) if the history failed to load.
const NEEDS_ASSESSMENT = ["", "assessment", "analysis", "risk", "evidence", "next-steps", "history"];

function PatientFrame({ patientId, children }: { patientId: string; children: React.ReactNode }) {
  const { patient, latestWorkflow, patientError, assessmentError, refreshAll } = usePatient();
  const pathname = usePathname() ?? "";
  const page = pathname.split("/")[3] ?? "";
  const bucket = latestWorkflow?.agent_results?.risk_stratification_agent?.raw_payload?.overall_bucket;

  if (patientError && !patient) {
    return (
      <div className="space-y-3">
        <ErrorState message={`This patient could not be opened. ${patientError}`} onRetry={refreshAll} />
        <Link href="/patients" className="link text-sm">Back to all patients</Link>
      </div>
    );
  }
  if (!patient) return <Loading label="Loading patient…" />;

  return (
    <>
      <Link href="/patients" className="link text-xs">&larr; All patients</Link>
      <div className="card mb-3 mt-2 flex flex-wrap items-center justify-between gap-4 p-4">
        <div className="flex min-w-0 items-center gap-3">
          <Avatar name={patient.full_name} size="lg" />
          <div className="min-w-0">
            <p className="text-lg font-semibold">{patient.full_name}</p>
            <p className="text-sm text-neuro-muted">
              {[patient.age != null ? `${patient.age} years` : null, patient.sex].filter(Boolean).join(" · ") || "Age and sex not recorded"}
            </p>
            {patient.conditions?.length > 0 && (
              <p className="mt-1 flex flex-wrap gap-1">
                {patient.conditions.map((c: string) => <span key={c} className="badge badge-info">{c}</span>)}
              </p>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {latestWorkflow?.is_emergency && <span className="badge badge-critical">⚠ Emergency flagged</span>}
          {bucket && (
            <span className="flex items-center gap-2 text-xs text-neuro-muted">Rule-based risk <RiskBadge bucket={bucket}
              insufficient={latestWorkflow?.agent_results?.risk_stratification_agent?.raw_payload?.insufficient_information} /></span>
          )}
        </div>
      </div>
      <TabNav patientId={patientId} />
      {assessmentError && !NEEDS_ASSESSMENT.includes(page) && (
        <div className="mb-4">
          <ErrorState message={`Assessment results could not be loaded. ${assessmentError}`} onRetry={refreshAll} />
        </div>
      )}
      {assessmentError && NEEDS_ASSESSMENT.includes(page) ? (
        <ErrorState message={`Assessment history could not be loaded, so nothing is shown here. This does not mean there is none. ${assessmentError}`}
          onRetry={refreshAll} />
      ) : children}
    </>
  );
}

export default function PatientLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const params = useParams();
  const patientId = params.id as string;

  useEffect(() => {
    const { token } = loadSession();
    if (!token) router.push("/login");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // key: nothing from the previous patient survives a switch to another one.
  return (
    <PatientProvider key={patientId} patientId={patientId}>
      <PatientFrame patientId={patientId}>{children}</PatientFrame>
    </PatientProvider>
  );
}

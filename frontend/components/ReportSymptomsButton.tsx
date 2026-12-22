"use client";

// The way into the symptom form. Every report becomes its own saved assessment.
import Link from "next/link";
import Icon from "@/components/icons";

export default function ReportSymptomsButton({ patientId }: { patientId: string }) {
  return (
    <Link href={`/patient/${patientId}/assessment`} className="btn btn-primary">
      <Icon name="plus" className="h-4 w-4" /> Report New Symptoms
    </Link>
  );
}

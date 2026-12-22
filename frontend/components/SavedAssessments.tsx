"use client";

// Saved symptom reports, newest first. One row is one submission: two reports on the same day are two rows.
import Link from "next/link";
import RiskBadge from "@/components/RiskBadge";
import { riskOf } from "@/lib/risk";
import { visitTime } from "@/lib/visit";

/** Only what was typed in that report. */
export const reportedText = (a: any): string => String(a?.reported_text ?? a?.free_text ?? "").trim();

const short = (text: string, max = 160) => (text.length > max ? `${text.slice(0, max).trimEnd()}…` : text);

export default function SavedAssessments({ patientId, assessments, limit }: { patientId: string; assessments: any[]; limit?: number }) {
  const rows = limit ? assessments.slice(0, limit) : assessments;
  return (
    <ul className="space-y-2" aria-label="Saved assessments">
      {rows.map((a, i) => {
        const number = a.number ?? assessments.length - i;
        const followUp = a.follow_up ?? number > 1;
        return (
          <li key={a.id ?? a.workflow_id ?? i} className="row" data-assessment={a.workflow_id}>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold">Assessment {number}</span>
              <time className="text-xs text-neuro-muted" dateTime={a.visit_date ?? a.created_at}>{visitTime(a)}</time>
              {followUp && <span className="badge badge-info">follow-up</span>}
              <span className="ml-auto flex items-center gap-3">
                <RiskBadge risk={riskOf(a)} size="sm" />
                {a.workflow_id && (
                  <Link href={`/patient/${patientId}/history/${a.workflow_id}`} className="link text-xs" aria-label={`Open assessment ${number}`}>Open &rarr;</Link>
                )}
              </span>
            </div>
            <p className="mt-1 text-sm text-neuro-muted">{short(reportedText(a))}</p>
          </li>
        );
      })}
    </ul>
  );
}

"use client";

// Patient sections, grouped so twelve pages do not sit in one long row.

import Link from "next/link";
import { usePathname } from "next/navigation";

export const GROUPS: { label: string; pages: [string, string][] }[] = [
  { label: "Overview", pages: [["", "Summary"], ["/profile", "Profile and access"]] },
  { label: "Records", pages: [["/history", "History"], ["/reports", "Reports"]] },
  { label: "Assess", pages: [["/assessment", "Symptoms"], ["/tests", "Motor and voice"]] },
  { label: "Results", pages: [["/analysis", "Analysis"], ["/risk", "Risk"], ["/evidence", "Evidence"], ["/next-steps", "Next steps"]] },
  { label: "Monitoring", pages: [["/longitudinal", "Trends"]] },
  { label: "Medications", pages: [["/medications", "Medications"]] },
  { label: "AI assistant", pages: [["/chat", "Chat"]] },
];

export default function TabNav({ patientId }: { patientId: string }) {
  const pathname = usePathname() ?? "";
  const base = `/patient/${patientId}`;
  const sub = pathname.slice(base.length);
  const matches = (page: string) => (page === "" ? sub === "" : sub === page || sub.startsWith(`${page}/`));
  const current = GROUPS.find((g) => g.pages.some(([p]) => matches(p))) ?? GROUPS[0];

  return (
    <div className="mb-6 space-y-2">
      <nav aria-label="Patient sections" className="flex flex-wrap gap-1 rounded-2xl border border-neuro-border bg-neuro-panel p-1 shadow-card">
        {GROUPS.map((g) => (
          <Link key={g.label} href={`${base}${g.pages[0][0]}`} aria-current={g === current ? "true" : undefined}
            className={`whitespace-nowrap rounded-xl px-3.5 py-2 text-sm transition-colors ${g === current
              ? "bg-neuro-lav font-semibold text-neuro-accentdark" : "text-neuro-muted hover:text-neuro-text"}`}>
            {g.label}
          </Link>
        ))}
      </nav>
      {current.pages.length > 1 && (
        <nav aria-label={`${current.label} pages`} className="flex flex-wrap gap-1 px-1">
          {current.pages.map(([page, label]) => (
            <Link key={label} href={`${base}${page}`} aria-current={matches(page) ? "page" : undefined}
              className={`whitespace-nowrap border-b-2 px-3 py-1.5 text-sm ${matches(page)
                ? "border-neuro-accent font-semibold text-neuro-text" : "border-transparent text-neuro-muted hover:text-neuro-text"}`}>
              {label}
            </Link>
          ))}
        </nav>
      )}
    </div>
  );
}

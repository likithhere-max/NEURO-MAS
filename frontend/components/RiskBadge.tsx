"use client";

// The one place that shows a risk category, so every screen says the same thing. An emergency is the only status shown
// when there is one; the rule score belongs on the Risk page.
import { RISK_LABEL, type Risk, type RiskCategory } from "@/lib/risk";

const BADGE: Record<RiskCategory, string> = {
  LOW: "badge-ok", MEDIUM: "badge-warn", HIGH: "badge-high", EMERGENCY: "badge-critical", UNASSESSABLE: "badge-info",
};

export default function RiskBadge({ risk, size = "md" }: { risk: Risk; size?: "sm" | "md" | "lg" }) {
  const category = risk.category;
  const sizeClass = size === "lg" ? "text-base px-4 py-2" : size === "sm" ? "text-[10px] px-2 py-0.5" : "text-xs px-3 py-1";
  return (
    <span data-risk={category} className={`badge ${BADGE[category]} ${sizeClass} font-bold tracking-wide`}>
      {category === "EMERGENCY" && <span aria-hidden>⚠ </span>}<span>{RISK_LABEL[category]}</span>
    </span>
  );
}

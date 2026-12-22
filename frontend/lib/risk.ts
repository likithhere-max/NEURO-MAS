// The risk category of one assessment. It is decided by the server (rules, plus the separate emergency detector) and only
// shown here. Nothing on a screen works out a category from scores.
export type RiskCategory = "EMERGENCY" | "HIGH" | "MEDIUM" | "LOW" | "UNASSESSABLE";
export type Risk = {
  category: RiskCategory;
  rule_category?: Exclude<RiskCategory, "EMERGENCY">;
  is_emergency?: boolean;
  scores?: Record<string, number>;
  reasons?: { level?: string; text: string; source?: string }[];
  missing?: { input?: string; text: string }[];
  contradictions?: string[];
  statement?: string;
};

const KNOWN: RiskCategory[] = ["EMERGENCY", "HIGH", "MEDIUM", "LOW", "UNASSESSABLE"];

/** From a workflow or a history row. An answer without `risk` (an older server) is never read as LOW. */
export function riskOf(from: any): Risk {
  const risk = from?.risk;
  if (risk && KNOWN.includes(risk.category)) return risk.is_emergency ? { ...risk, category: "EMERGENCY" } : risk;
  return from?.is_emergency ? { category: "EMERGENCY", is_emergency: true } : { category: "UNASSESSABLE", is_emergency: false };
}

export const RISK_LABEL: Record<RiskCategory, string> = {
  EMERGENCY: "EMERGENCY", HIGH: "HIGH", MEDIUM: "MEDIUM", LOW: "LOW", UNASSESSABLE: "NOT ENOUGH INFORMATION",
};

export const RISK_MEANING: Record<RiskCategory, string> = {
  EMERGENCY: "The emergency rules matched what was described. Get emergency help now.",
  HIGH: "The rules found strong warning points. See a clinician soon.",
  MEDIUM: "The rules found points a clinician should look at.",
  LOW: "The rules had the information they need and found no warning point. This does not rule out an illness.",
  UNASSESSABLE: "There was not enough information to judge the risk. This does not mean the risk is low.",
};

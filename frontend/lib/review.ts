// What the independent AI review of one assessment came to. Four states, and only a review that really finished can be
// "Completed": a request that was started, timed out or answered with something unusable is "Not completed".
export type ReviewState = "Completed" | "Completed with warnings" | "Blocked" | "Not completed";

export function reviewState(verification: any): ReviewState {
  const ai = verification?.ai;
  if (ai?.status !== "completed") return "Not completed";
  const findings: any[] = ai.findings ?? [];
  if (ai.layer_outcome === "BLOCKED" || findings.some((f) => f.severity === "blocking")) return "Blocked";
  if (ai.layer_outcome === "PASS_WITH_WARNINGS" || findings.some((f) => f.severity === "warning")) return "Completed with warnings";
  return "Completed";
}

export const REVIEW_BADGE: Record<ReviewState, string> = {
  Completed: "badge-ok", "Completed with warnings": "badge-info", Blocked: "badge-critical", "Not completed": "badge-info",
};

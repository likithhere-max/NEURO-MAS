"use client";

// Two separate verification layers (22 Dec 2026): rule checks (always) and an independent AI review (when AI
// processing is on and allowed for this patient). Each says what actually happened. Nothing here is green unless the checks passed, and the AI
// line never says "checked by AI" unless the model ran and its answer passed validation.

import { REVIEW_BADGE, reviewState } from "@/lib/review";

const AI_TEXT: Record<string, string> = {
  completed: "AI review completed. Its findings were checked against the patient's words.",
  skipped_no_consent: "This patient has not consented to external AI processing, so nothing was sent.",
  skipped_consent_revoked: "Consent was withdrawn during the assessment, so nothing was sent.",
  skipped_disabled: "AI review is switched off.",
  skipped_ai_off: "AI processing is switched off on this server.",
  skipped_opted_out: "AI processing is turned off for this patient.",
  unavailable_not_configured: "No AI service is set up on this server.",
  failed_timeout: "The AI service timed out.",
  failed_malformed: "The AI service gave an answer that could not be used.",
  failed_model_error: "The AI service was busy or failed.",
  failed_privacy: "The privacy check failed, so nothing was sent.",
  blocked_by_policy: "The privacy rules did not allow it, so nothing was sent.",
};

export function aiStatusText(status?: string): string {
  return (status && AI_TEXT[status]) || "There is no record of an AI review.";
}

export default function VerificationNotice({ verification }: { verification: any }) {
  const outcome: string = verification?.outcome ?? "NOT_RUN";
  const det: string = verification?.deterministic_outcome ?? (verification?.completed ? outcome : "NOT_RUN");
  const ai = verification?.ai;
  const aiStatus: string | undefined = ai?.status ?? (verification?.model_review === "not_run" ? undefined : verification?.model_review);
  const checks: any[] = verification?.checks ?? [];
  const aiFindings: any[] = ai?.findings ?? [];
  const corrections: any[] = verification?.proposed_corrections ?? [];

  const tone = outcome === "PASS" && aiStatus === "completed" ? "" : outcome === "BLOCKED" ? "notice-critical" : "notice-info";
  const state = reviewState(verification);
  const headline =
    outcome === "NOT_RUN" ? "This result has not been checked by the automated rules."
    : outcome === "NOT_COMPLETED" ? "Verification is incomplete. A clinician must review this result before anything is acted on."
    : outcome === "BLOCKED" ? "Parts of this result did not pass verification. They are hidden or corrected below, and a clinician must review it."
    : aiStatus !== "completed" ? (outcome === "PASS_WITH_WARNINGS"
      ? "AI verification was not completed. The fixed rule checks found points a clinician should look at."
      : "AI verification was not completed. The fixed rule checks found no problem of the kinds they look for, which does not mean the result is correct.")
    : outcome === "PASS_WITH_WARNINGS" ? "Verification found points a clinician should look at."
    : "Verification found no problem of the kinds it looks for. That does not mean the result is correct; a clinician still reviews it.";

  return (
    <div className={tone ? `notice ${tone}` : "text-xs text-neuro-muted"} role={outcome === "BLOCKED" || outcome === "NOT_COMPLETED" ? "alert" : "status"}>
      <p className="font-medium">{headline}</p>
      <ul className="mt-1 text-xs space-y-0.5">
        <li>Rule checks: {det === "NOT_RUN" ? "not run" : det === "NOT_COMPLETED" ? "not completed" : `completed (${det.replace(/_/g, " ").toLowerCase()})`}</li>
        <li>Independent AI review: <span className={`badge ${REVIEW_BADGE[state]}`}>{state}</span> {aiStatusText(aiStatus)}</li>
      </ul>
      {checks.length > 0 && (
        <ul className="mt-1 list-disc pl-5 text-xs">
          {checks.slice(0, 6).map((c, i) => <li key={`d${i}`}>{c.detail}</li>)}
        </ul>
      )}
      {aiStatus === "completed" && aiFindings.length > 0 && (
        <div className="mt-2 text-xs">
          <p className="font-medium">AI review findings (the model&apos;s judgement, evidence-checked, not established facts):</p>
          <ul className="list-disc pl-5">
            {aiFindings.slice(0, 6).map((f, i) => <li key={`a${i}`}>{String(f.category).replace(/_/g, " ")}: {f.explanation}</li>)}
          </ul>
        </div>
      )}
      {corrections.length > 0 && (
        <div className="mt-2 text-xs">
          <p className="font-medium">Suggested wording changes for a clinician to accept or reject (not applied):</p>
          <ul className="list-disc pl-5">
            {corrections.slice(0, 4).map((c, i) => (
              <li key={`c${i}`}>&ldquo;{c.original_text}&rdquo; → &ldquo;{c.replacement_text}&rdquo;{c.changes_meaning ? " (changes meaning)" : ""}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

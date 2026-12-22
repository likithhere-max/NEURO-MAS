import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import AssessmentSummary from "@/components/AssessmentSummary";
import TemplateResult from "@/components/TemplateResult";
import VerificationNotice from "@/components/VerificationNotice";

const text = () => document.body.textContent ?? "";

describe("verification notice: each layer says what happened", () => {
  it("an old run with no record is 'not checked', never verified", () => {
    render(<VerificationNotice verification={undefined} />);
    expect(screen.getByText(/has not been checked/)).toBeTruthy();
    expect(text()).not.toMatch(/AI review completed/);
  });
  it("rules passed, no consent: no AI success shown", () => {
    render(<VerificationNotice verification={{ outcome: "PASS", deterministic_outcome: "PASS", completed: true, ai: { status: "skipped_no_consent" } }} />);
    expect(screen.getByText(/not consented/)).toBeTruthy();
    expect(text()).toMatch(/AI verification was not completed\..*does not mean the result is correct/);
    expect(text()).not.toMatch(/Verification found no problem/);
    expect(text()).not.toMatch(/AI review completed/);
  });
  it("AI completed is said only when it completed", () => {
    render(<VerificationNotice verification={{ outcome: "PASS", deterministic_outcome: "PASS", completed: true, method: "deterministic_plus_model", ai: { status: "completed", findings: [] } }} />);
    expect(screen.getByText(/AI review completed/)).toBeTruthy();
  });
  it("model unavailable and timeout are distinct, and incomplete is an alert", () => {
    render(<VerificationNotice verification={{ outcome: "NOT_COMPLETED", deterministic_outcome: "PASS", ai: { status: "failed_timeout" } }} />);
    expect(screen.getByRole("alert").textContent).toContain("incomplete");
    expect(text()).toContain("timed out");
    expect(text()).toContain("Rule checks: completed");
  });
  it("blocked shows reasons, AI findings and proposed (not applied) corrections", () => {
    render(<VerificationNotice verification={{
      outcome: "BLOCKED", deterministic_outcome: "PASS", checks: [],
      ai: { status: "completed", findings: [{ category: "unsupported_diagnosis", explanation: "States epilepsy as fact." }] },
      proposed_corrections: [{ original_text: "You have epilepsy.", replacement_text: "Epilepsy is one candidate to consider.", changes_meaning: true }],
    }} />);
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(text()).toContain("unsupported diagnosis: States epilepsy as fact.");
    expect(text()).toContain("not applied");
    expect(text()).toContain("(changes meaning)");
  });
  it("a blocked result never uses the plain (green) style", () => {
    const { container } = render(<VerificationNotice verification={{ outcome: "BLOCKED", ai: { status: "skipped_no_consent" } }} />);
    expect(container.querySelector(".notice-critical")).toBeTruthy();
  });
});

describe("summary applies the checks", () => {
  it("hides a removed candidate and does not show 'low' risk from missing information", () => {
    render(<AssessmentSummary workflow={{
      verification: { outcome: "BLOCKED", checks: [{ detail: "Made-up: not in the knowledge base" }], removed_candidates: [{ disease_id: "x" }] },
      agent_results: {
        neuro_diagnostic_agent: { status: "completed", raw_payload: { candidate_conditions: [
          { disease_id: "x", preferred_name: "Made-up", similarity: 0.7 },
          { disease_id: "et", preferred_name: "Essential tremor", similarity: 0.74 }] } },
        risk_stratification_agent: { status: "completed", raw_payload: { overall_bucket: "low", insufficient_information: true } },
      },
    }} />);
    expect(screen.queryByText("Made-up")).toBeNull();
    expect(screen.getByText("Essential tremor")).toBeTruthy();
    expect(screen.queryByText("LOW")).toBeNull();
    expect(screen.getByText("NOT ENOUGH INFORMATION")).toBeTruthy();
    expect(screen.getByText(/does not mean the risk is low/)).toBeTruthy();
  });
});

describe("fixed template", () => {
  const presentation = {
    kind: "fixed_template", is_emergency: true, emergency_message: "EMERGENCY: call now.", headline: "Unreviewed result",
    ai_verification: "AI verification was not completed: no consent.", rule_checks: "The fixed rule checks ran.",
    meaning: "Showing it does not mean the result is right, complete or safe.",
    reported_symptoms: [{ name: "resting tremor", your_words: "my hand shakes", uncertain: true }], symptoms_note: null,
    conditions_to_consider: [{ disease_id: "pd", name: "Parkinson disease", shared_with_your_description: ["resting tremor"], sources: ["https://example.org/pd"] }],
    conditions_note: "They are not a diagnosis.", risk: "Risk could not be assessed.", not_understood: ["zings at dusk"],
    next_steps: ["EMERGENCY: call now.", "A clinician needs to review this result."],
  };
  const run = (p: any) => ({
    verification: { outcome: "NOT_COMPLETED", deterministic_outcome: "PASS", ai: { status: "failed_timeout" }, presentation: p },
    agent_results: {
      neuro_diagnostic_agent: { status: "completed", raw_payload: { candidate_conditions: [{ disease_id: "z", preferred_name: "Unsupported match", similarity: 0.9 }] } },
      risk_stratification_agent: { status: "completed", raw_payload: { overall_bucket: "low" } },
    },
  });
  it("replaces the condition list and the risk level, and says every fixed statement", () => {
    render(<AssessmentSummary workflow={run(presentation)} />);
    for (const s of ["AI verification was not completed: no consent.", "right, complete or safe", "my hand shakes", "(not certain)", "Parkinson disease",
      "They are not a diagnosis.", "Risk could not be assessed.", "zings at dusk", "A clinician needs to review"]) expect(text()).toContain(s);
    expect(text()).not.toContain("Unsupported match");
    expect(screen.queryByText("LOW")).toBeNull();
  });
  it("puts the emergency message first, once, as an alert", () => {
    render(<TemplateResult presentation={presentation} />);
    expect(screen.getByRole("region").textContent?.startsWith("EMERGENCY: call now.")).toBe(true);
    expect(screen.getByRole("alert").textContent).toBe("EMERGENCY: call now.");
    expect(text().split("EMERGENCY: call now.").length).toBe(2);
  });
  it("shows nothing when the AI review completed (no template sent)", () => {
    render(<AssessmentSummary workflow={run(null)} />);
    expect(text()).toContain("Unsupported match");
    expect(screen.queryByLabelText("Unreviewed result")).toBeNull();
  });
  it("survives the minimal template", () => {
    render(<TemplateResult presentation={{ kind: "fixed_template", headline: "Unreviewed result", next_steps: [] }} />);
    expect(screen.getByLabelText("Unreviewed result")).toBeTruthy();
  });
});

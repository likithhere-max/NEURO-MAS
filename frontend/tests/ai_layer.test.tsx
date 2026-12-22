import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import AgentPipeline from "@/components/AgentPipeline";
import AssessmentSummary from "@/components/AssessmentSummary";
import FinalExplanation from "@/components/FinalExplanation";
import { AiStatusNote } from "@/components/AiStatusNote";
import RecoveryLog from "@/components/RecoveryLog";
import { ConsentCard } from "@/components/PrivacyControls";
import { api } from "@/lib/api";
import { applyStage, stageStyle } from "@/lib/progress";
import { aiStatusText } from "@/components/VerificationNotice";

const text = () => document.body.textContent ?? "";
const EXPLAINED = {
  kind: "ai_synthesis", reason: "completed", headline: "Your assessment, explained", ai_verification: "An independent AI review compared the results.",
  meaning: "It is not a diagnosis and no clinician has checked it.", risk: "The rule-based risk level is \"medium\".", next_steps: ["EMERGENCY LINE", "A clinician needs to review this result."],
  emergency_message: "EMERGENCY LINE", sentences_removed: 2, sources: { P1: "My left hand shakes" },
  sections: { overview: [{ text: "You described a shaking hand.", refs: ["P1"] }], findings: [{ text: "The agents compared your words.", refs: ["P1"] }],
    uncertainties: [{ text: "The medicine check failed.", refs: ["P1"] }], clinician_summary: [{ text: "Left hand tremor reported.", refs: ["P1"] }] },
};

beforeEach(() => { vi.restoreAllMocks(); });

describe("what is said about the outside AI service, now that there is no bar on every page", () => {
  it("one plain line where text is typed names the service and asks for invented details", async () => {
    vi.spyOn(api, "getAiConsent").mockResolvedValue({ ai_active: true } as any);
    const { container } = render(<AiStatusNote patientId="p" screen="assessment" />);
    await waitFor(() => expect(text()).toContain("Uses Google Gemini, an outside AI service"));
    expect(text()).toContain("invented details only");
    expect(container.querySelector(".notice")).toBeNull();
  });
});

describe("final explanation", () => {
  it("puts the emergency first, labels AI wording and reports removed sentences", () => {
    render(<FinalExplanation presentation={EXPLAINED} />);
    expect(text().indexOf("EMERGENCY LINE")).toBeLessThan(text().indexOf("You described"));
    expect(text()).toContain("Written by AI");
    expect(text()).toContain("2 AI sentences removed");
    expect(text()).toContain("The medicine check failed.");
    expect(text()).not.toContain("Left hand tremor reported.");
  });
  it("has a clinician view and shows what a sentence rests on", () => {
    render(<FinalExplanation presentation={EXPLAINED} />);
    fireEvent.click(screen.getByRole("button", { name: "Clinician view" }));
    expect(text()).toContain("Left hand tremor reported.");
    fireEvent.click(screen.getByRole("button", { name: /what each sentence rests on/ }));
    expect(text()).toContain("My left hand shakes");
  });
  it("never renders a fixed template as an AI explanation", () => {
    const { container } = render(<FinalExplanation presentation={{ kind: "fixed_template", headline: "x" }} />);
    expect(container.textContent).toBe("");
  });
  const workflow = (reason: string) => ({
    verification: { outcome: "PASS", ai: { status: "completed" }, presentation: { kind: "fixed_template", reason, headline: "Fixed text", next_steps: [] } },
    agent_results: { neuro_diagnostic_agent: { status: "completed", raw_payload: { candidate_conditions: [{ disease_id: "et", preferred_name: "Essential tremor", similarity: 0.4, recovered_by_ai: true }] } } },
  });
  it("keeps the reviewed agent results when only the explanation failed, and marks a recovered condition", () => {
    render(<AssessmentSummary workflow={workflow("synthesis_failed_timeout")} />);
    expect(text()).toContain("Conditions worth considering");
    expect(text()).toContain("Found only after AI matched your words");
  });
  it("no medicines on record is not shown as a failed check, and a real failure still is", () => {
    const run = (status: string) => { const w: any = workflow("synthesis_failed_timeout"); w.agent_results.medication_safety_agent = { status, findings: [] }; return w; };
    const { unmount } = render(<AssessmentSummary workflow={run("insufficient_data")} />);
    expect(text()).toContain("No medicines are on this record");
    expect(text()).not.toContain("did not finish");
    unmount();
    render(<AssessmentSummary workflow={run("failed")} />);
    expect(text()).toContain("The medication check did not finish");
  });
  it("hides them when the review did not complete", () => {
    render(<AssessmentSummary workflow={workflow("failed_timeout")} />);
    expect(text()).not.toContain("Conditions worth considering");
  });
});

describe("recovery log and stages", () => {
  it("shows failed and recovered parts without a success colour", () => {
    const { container } = render(<RecoveryLog entries={[{ component: "medication_safety_agent", status: "unresolved", detail: "No result." },
      { component: "knowledge search", status: "partial", detail: "One condition.", ai_assisted: true }]} />);
    expect(text()).toContain("not resolved");
    expect(text()).toContain("with AI help");
    expect(container.querySelector(".badge-ok")).toBeNull();
  });
  it("only a finished stage is green", () => {
    for (const s of ["failed_timeout", "failed_model_error", "rejected_unsafe", "skipped_ai_off", "fixed_text", "started", "something_new"])
      expect(stageStyle(s).badge).not.toBe("badge-ok");
    expect(stageStyle("completed").badge).toBe("badge-ok");
  });
  it("stages come from the server's events only", () => {
    const rows = applyStage(applyStage({}, { event: "stage", agent: "ai_review", status: "started" }), { event: "agent_started", agent: "x", status: "y" });
    expect(rows).toEqual({ ai_review: "started" });
    render(<AgentPipeline steps={[]} running stages={rows} />);
    expect(document.querySelector('[data-stage="ai_review"]')?.getAttribute("data-status")).toBe("started");
    expect(document.querySelector('[data-stage="explanation"]')?.getAttribute("data-status")).toBe("waiting");
    expect(document.querySelector('[data-stage="recovery"]')).toBeNull();
  });
  it("AI off and opted out have their own words", () => {
    expect(aiStatusText("skipped_ai_off")).toMatch(/switched off/);
    expect(aiStatusText("skipped_opted_out")).toMatch(/turned off for this patient/);
  });
});

describe("privacy card under the on-by-default policy", () => {
  const base = { status: "not_granted", recorded_at: null, recorded_by_you: false, patient_has_account: true, you_are_the_patient: true, enforced: false,
    policy: "on_by_default", ai_active: true, opted_out: false, ai_processing_enabled: true, external_processing_mode: "redacted",
    text: { version: "v", service: "Google Gemini", uses: [], protection: "Not anonymous.", without_consent: [], withdraw: "w" } };
  it("says it is a setting, not consent, and offers to turn it off", async () => {
    vi.spyOn(api, "getAiConsent").mockResolvedValue(base as any);
    const put = vi.spyOn(api, "setAiConsent").mockResolvedValue({} as any);
    render(<ConsentCard patientId="p" />);
    await waitFor(() => expect(text()).toContain("No consent has been asked for or recorded"));
    expect(text()).not.toContain("Consent given");
    expect(screen.queryByRole("button", { name: /I agree/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Turn AI off for this patient" }));
    await waitFor(() => expect(put).toHaveBeenCalledWith("p", { granted: false }));
  });
  it("after opting out, only a real agreement turns it on again", async () => {
    vi.spyOn(api, "getAiConsent").mockResolvedValue({ ...base, opted_out: true, ai_active: false, recorded_at: "2026-12-22T10:00:00Z" } as any);
    render(<ConsentCard patientId="p" />);
    await waitFor(() => expect(text()).toContain("was turned off for this patient"));
    expect(screen.getByRole("button", { name: /I agree/ })).toBeTruthy();
  });
});

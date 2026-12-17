import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ModelsPage from "@/app/models/page";
import ResearchPanel, { seriesLine } from "@/components/ResearchPanel";
import { api, setSession } from "@/lib/api";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/models" }));

const result = {
  label: "SYNTHETIC", note: "Learned from computer-generated data.", status: "abstained",
  reason: "fewer than 2 recognised symptoms", recorded: { symptoms: ["headache"], denied: [], missing: ["age"] },
};
const registry = {
  synthetic_research_enabled: false, neural_comparison: null,
  models: [
    { id: "symptom_pattern", name: "A. Symptom-pattern research model", group: "synthetic", state: "RESEARCH_ONLY",
      available: true, used_by: "Diagnosis Agent", model_type: "logistic_regression", limitations: ["Synthetic only."],
      metrics: { test: { accuracy: 0.794 } } },
  ],
};

beforeEach(() => {
  sessionStorage.clear();
  vi.restoreAllMocks();
});

describe("research panel", () => {
  it("is not even requested for patients, and is labelled for clinicians", async () => {
    const get = vi.spyOn(api, "getResearchSignal").mockResolvedValue({ enabled: true, diagnosis: result, series: null });
    setSession("t", "patient");
    const { container, unmount } = render(<ResearchPanel patientId="p1" part="diagnosis" />);
    expect(container.textContent).toBe("");
    expect(get).not.toHaveBeenCalled();
    unmount();
    setSession("t", "clinician");
    render(<ResearchPanel patientId="p1" part="diagnosis" />);
    expect(await screen.findByText("SYNTHETIC · RESEARCH ONLY")).toBeTruthy();
    expect(screen.getByText(/This is not a normal result/)).toBeTruthy();
    expect(get).toHaveBeenCalledWith("p1");
  });

  it("shows nothing when the channel is off", async () => {
    const get = vi.spyOn(api, "getResearchSignal").mockResolvedValue({ enabled: false, diagnosis: null, series: null });
    setSession("t", "clinician");
    const { container } = render(<ResearchPanel patientId="p1" part="series" />);
    await waitFor(() => expect(get).toHaveBeenCalled());
    expect(container.textContent).toBe("");
  });

  it("never words an abstention as a normal result", () => {
    expect(seriesLine("anomaly", { status: "abstained", reason: "too short" })).toContain("no answer");
    expect(seriesLine("anomaly", undefined)).toContain("unavailable");
  });
});

describe("research view wording", () => {
  it("shows the orchestrator's statement, calls numbers scores, and names the model that answered", async () => {
    const model = { task: "progression_gru", version: "1.0.0", algorithm: "gru", calibration: "temperature",
      trained_at: "2026-12-13", sha256: "c9284f68aa" };
    vi.spyOn(api, "getResearchSignal").mockResolvedValue({ enabled: true, diagnosis: null,
      orchestrator: { statement: "Research models raised nothing. This is not reassurance." },
      series: { note: "n", metrics: { symptom_severity: { progression: { status: "predicted", course: "stable",
        probabilities: { stable: 0.8 }, model } } } } });
    setSession("t", "clinician");
    render(<ResearchPanel patientId="p1" part="series" />);
    expect(await screen.findByText(/This is not reassurance/)).toBeTruthy();
    expect(screen.getByText("Course: stable (score 80%)")).toBeTruthy();
    expect(screen.getByText(/not a probability for a real person/)).toBeTruthy();
    expect(screen.getByText(/progression gru v1.0.0, gru, temperature/)).toBeTruthy();
  });
});

describe("model page", () => {
  it("shows calibration, missed cases, history and the model comparison", async () => {
    setSession("t", "clinician");
    vi.spyOn(api, "getModelHealth").mockResolvedValue({ models: [], research_models: [] });
    vi.spyOn(api, "getModelRegistry").mockResolvedValue({ ...registry,
      experiments: [{ date: "2026-12-13", experiment: "Calibration", result: "Better.", decision: "Kept." }],
      course_comparison: { promoted: true, contenders: [{ name: "gru", frozen_accuracy: 0.86, shifted_accuracy: 0.79,
        independent_accuracy: 0.8 }] },
      models: [{ ...registry.models[0], classification: "SYNTHETIC · RESEARCH ONLY", has_sandbox: false,
        calibration: "temperature on separate patients", test_set: "frozen cohort",
        reliability: [{ mean_confidence: 0.9, observed: 0.88, n: 10 }],
        alerting: { alert_threshold: 0.155, recall: 0.61, precision: 0.41, specificity: 0.93,
          confusion: { false_negative: 220, true_positive: 345, false_positive: 505 } },
        independent: [{ case: "new wording", answered_share: 0.05, accuracy_when_answered: 0.45 }] }] } as any);
    render(<ModelsPage />);
    expect(await screen.findByText("Experiment history")).toBeTruthy();
    expect(screen.getByRole("img", { name: "Reliability diagram" })).toBeTruthy();
    expect(screen.getByText(/Missed 220 of 565/)).toBeTruthy();
    expect(screen.getByText(/right when answered 45%/)).toBeTruthy();
    expect(screen.getByText("Symptom course: model comparison")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Try a synthetic example" })).toBeNull();
  });


  it("shows states and metrics, and runs a synthetic example", async () => {
    setSession("t", "clinician");
    vi.spyOn(api, "getModelRegistry").mockResolvedValue(registry);
    vi.spyOn(api, "getModelHealth").mockResolvedValue({
      models: [{ model: "risk", usable: false, reason: "not_configured" }], research_models: [],
    });
    const run = vi.spyOn(api, "runSandbox").mockResolvedValue({ result, simulator_answer: { pattern: "stress_and_sleep" } });
    render(<ModelsPage />);
    expect(await screen.findByText("Research only")).toBeTruthy();
    expect(screen.getByText("0.794")).toBeTruthy();
    expect(await screen.findByText("No model is installed.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try a synthetic example" }));
    await waitFor(() => expect(run).toHaveBeenCalledWith("symptom_pattern", { example: 0 }));
    expect(await screen.findByText(/stress and sleep/)).toBeTruthy();
  });

  it("says when the list cannot be loaded and offers a retry", async () => {
    setSession("t", "clinician");
    vi.spyOn(api, "getModelRegistry").mockRejectedValue(new Error("503 Service Unavailable: {}"));
    vi.spyOn(api, "getModelHealth").mockResolvedValue({ models: [], research_models: [] });
    render(<ModelsPage />);
    expect(await screen.findByRole("button", { name: "Try again" })).toBeTruthy();
  });
});

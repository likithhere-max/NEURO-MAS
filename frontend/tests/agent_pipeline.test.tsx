import fs from "node:fs";
import path from "node:path";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import AgentPipeline from "@/components/AgentPipeline";
import AssessmentSummary from "@/components/AssessmentSummary";
import { AGENT_NAMES } from "@/lib/agents";
import { applyStep } from "@/lib/progress";
import { fetchDemo, resetDemoCache } from "@/lib/demo";
import { findingLabel, readableText } from "@/lib/format";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  resetDemoCache();
});

const status = (id: string) => document.querySelector(`[data-agent="${id}"]`)!.getAttribute("data-status");

describe("agent pipeline", () => {
  it("lists exactly the agents the orchestrator runs", () => {
    const registry = fs.readFileSync(path.resolve(__dirname, "../../backend/app/agents/registry.py"), "utf8");
    const block = registry.slice(registry.indexOf("AGENT_DEPENDENCIES"), registry.indexOf("def validate_dependencies"));
    const backend = [...block.matchAll(/^ {4}"([a-z_]+)":/gm)].map((m) => m[1]).sort();
    expect(Object.keys(AGENT_NAMES).sort()).toEqual(backend);
  });

  it("keeps the time the server reported", () => {
    const rows = applyStep([], { event: "agent_completed", agent: "data_intake_agent", status: "completed", duration_ms: "12.5" });
    expect(rows).toEqual([{ agent: "data_intake_agent", status: "completed", ms: 12.5 }]);
  });

  it("shows real outcomes and never shows an unreported agent as done", () => {
    render(<AgentPipeline running={false} steps={[{ agent: "data_intake_agent", status: "completed" }, { agent: "medication_safety_agent", status: "failed" }]} />);
    expect(status("data_intake_agent")).toBe("completed");
    expect(status("medication_safety_agent")).toBe("failed");
    expect(status("knowledge_agent")).toBe("waiting");
    expect(screen.getAllByText("did not report").length).toBe(7);
  });

  it("replays one stage at a time and says so", () => {
    vi.useFakeTimers();
    render(<AgentPipeline running={false} steps={[{ agent: "data_intake_agent", status: "completed" }, { agent: "personalization_agent", status: "completed" }]} />);
    fireEvent.click(screen.getByRole("button", { name: "Replay step by step" }));
    expect(screen.getByRole("status").textContent).toContain("slowed down");
    expect(status("data_intake_agent")).toBe("completed");
    expect(status("personalization_agent")).toBe("waiting");
    for (let i = 0; i < 4; i++) act(() => { vi.advanceTimersByTime(1100); });
    expect(status("personalization_agent")).toBe("completed");
    expect(screen.getByRole("status").textContent).not.toContain("slowed down");
  });
});

describe("assessment summary", () => {
  it("does not call medicines safe when the check did not finish", () => {
    render(<AssessmentSummary workflow={{ agent_results: { medication_safety_agent: { status: "failed", findings: [] } } }} />);
    expect(screen.getByText(/did not finish/)).toBeTruthy();
    expect(screen.queryByText(/raised nothing/)).toBeNull();
  });

  it("shows what the agents found, without a percentage for an uncalibrated score", () => {
    render(<AssessmentSummary workflow={{
      agent_results: {
        neuro_diagnostic_agent: { status: "completed", raw_payload: { candidate_conditions: [{ disease_id: "pd", preferred_name: "Parkinson's disease", confidence: 0.31, history_prior_applied: true }] } },
        medication_safety_agent: { status: "completed", findings: [{ label: "interaction:a+b", severity: "medium", detail: "A reduces B." }] },
        risk_stratification_agent: { status: "completed", raw_payload: { overall_bucket: "high" } },
      },
      risk: { category: "HIGH", rule_category: "HIGH", scores: { fall_risk: 0.65 }, statement: "The rules found strong warning points." },
      proposed_actions: [{ action_id: "1", action_type: "monitoring_request", status: "pending_approval" }],
    }} />);
    // a result stored before 22 Dec 2026 carries only the older scaled score, shown under its own name
    expect(screen.getByText("older match score 0.31")).toBeTruthy();
    expect(screen.getByText(/already on this record/)).toBeTruthy();
    expect(screen.getByText("A reduces B.")).toBeTruthy();
    expect(screen.getByText("HIGH")).toBeTruthy();
    expect(screen.getByText("The rules found strong warning points.")).toBeTruthy();
    expect(screen.getByText("awaiting clinician approval")).toBeTruthy();
    expect(document.body.textContent).not.toContain("%");
  });
});

describe("candidate score wording (audit F6)", () => {
  it("shows a new result's similarity score, never as a confidence or percentage", () => {
    render(<AssessmentSummary workflow={{
      agent_results: {
        neuro_diagnostic_agent: { status: "completed", raw_payload: { candidate_conditions: [
          { disease_id: "et", preferred_name: "Essential tremor", similarity: 0.742, confidence: 0.56, in_patient_record: false }] } },
      },
    }} />);
    expect(screen.getByText("similarity score 0.74")).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/confidence|probability of|%/i);
  });
});

describe("demo detection", () => {
  it("treats a server without the demo route as a real server", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false }));
    expect(await fetchDemo()).toBeNull();
  });

  it("accepts only a well-formed demo answer", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => ({ demo: "yes" }) }));
    expect(await fetchDemo()).toBeNull();
    resetDemoCache();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => ({ demo: true, accounts: [] }) }));
    expect((await fetchDemo())?.demo).toBe(true);
  });
});

describe("readable server text", () => {
  it("replaces stored keys with names people can read", () => {
    expect(readableText("Increase monitoring frequency for: gait_speed_m_s")).toBe("Increase monitoring frequency for: gait speed (m/s)");
    expect(findingLabel("interaction:levodopa+risperidone")).toBe("Interaction: levodopa + risperidone");
    expect(readableText(undefined)).toBe("");
  });
});

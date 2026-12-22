import { describe, expect, it } from "vitest";
import { agentScore, candidateScore } from "@/lib/scores";

describe("candidateScore", () => {
  it("prefers the similarity and labels it", () => {
    expect(candidateScore({ similarity: 0.7, confidence: 0.53 })).toEqual({ value: 0.7, label: "similarity score", legacy: false });
  });
  it("labels a legacy-only value as the older scale", () => {
    expect(candidateScore({ confidence: 0.4 })).toEqual({ value: 0.4, label: "older match score", legacy: true });
  });
});

describe("agentScore", () => {
  it("never shows a number for an unmeasured confidence", () => {
    expect(agentScore({ confidence: 0, confidence_kind: "not_measured" }).text).toBe("not measured");
  });
  it("names coverage as coverage", () => {
    expect(agentScore({ confidence: 0.4, confidence_kind: "share_of_risk_inputs_available" }).text).toBe("coverage 40%");
  });
  it("keeps the old behaviour for results without a kind", () => {
    expect(agentScore({ confidence: 0.5, warnings: ["confidence_is_input_coverage_not_probability"] }).text).toBe("coverage 50%");
    expect(agentScore({ confidence: 0.5 }).text).toBe("score 50%");
  });
});

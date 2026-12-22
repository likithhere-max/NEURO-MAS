import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import RiskBadge from "@/components/RiskBadge";
import { riskOf } from "@/lib/risk";

describe("risk with nothing to go on", () => {
  it("never reads as low", () => {
    render(<RiskBadge risk={riskOf({ risk: { category: "UNASSESSABLE", rule_category: "UNASSESSABLE", scores: { fall_risk: 0 } } })} />);
    expect(screen.getByText("NOT ENOUGH INFORMATION")).toBeTruthy();
    expect(screen.queryByText("LOW")).toBeNull();
  });
  it("an answer without a category, or with an unknown one, is not low either", () => {
    for (const w of [{}, null, { risk: { category: "low" } }, { agent_results: { risk_stratification_agent: { raw_payload: { overall_bucket: "low" } } } }])
      expect(riskOf(w).category).toBe("UNASSESSABLE");
    expect(riskOf({ is_emergency: true }).category).toBe("EMERGENCY");
  });
});

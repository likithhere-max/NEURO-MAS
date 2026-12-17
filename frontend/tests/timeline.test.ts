import { describe, expect, it } from "vitest";
import { describeEvent } from "../lib/timeline";

const all = (e: Parameters<typeof describeEvent>[0]) => {
  const d = describeEvent(e);
  return [d.title, ...d.lines].join(" | ");
};

describe("timeline events are words, not JSON", () => {
  it("never shows braces or quotes, and survives missing or odd detail", () => {
    for (const event of ["workflow_started", "emergency_prescan", "agent_completed", "ml_inference", "consensus_computed",
      "external_processing_summary", "workflow_completed", "action_proposed", "something_new"]) {
      for (const detail of [undefined, null, {}, "text", { models: null, matched: "x", failed_agents: 3 }]) {
        expect(all({ event, detail })).not.toMatch(/[{}"]|undefined|null|\[object/);
      }
    }
    expect(describeEvent({ event: "something_new" }).title).toBe("Something new");
  });
  it("does not reassure when the first check found nothing", () => {
    const d = describeEvent({ event: "emergency_prescan", detail: { is_emergency: false } });
    expect(d.lines.join(" ")).toContain("does not rule out");
  });
  it("shows a crashed emergency check as critical", () => {
    expect(describeEvent({ event: "emergency_prescan", detail: { is_emergency: true, error: "X" } }).tone).toBe("critical");
    expect(describeEvent({ event: "emergency_agent_failed_closed" }).tone).toBe("critical");
  });
  it("never presents a hypothesis as a diagnosis or an approval as delivery", () => {
    expect(all({ event: "consensus_computed", detail: { top_hypothesis: "parkinsons_disease" } })).toContain("not a diagnosis");
    expect(all({ event: "action_approved", detail: { action_type: "medication_change" } })).toContain("nothing was sent");
    expect(all({ event: "action_proposed", detail: { action_type: "reminder", status: "proposed" } })).toContain("not sent");
  });
  it("says which parts of a degraded run are missing", () => {
    expect(all({ event: "workflow_completed", detail: { degraded: true, failed_agents: ["risk_stratification_agent"] } }))
      .toContain("Missing: risk stratification");
  });
});

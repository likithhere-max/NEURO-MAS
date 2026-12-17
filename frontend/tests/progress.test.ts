import { describe, expect, it } from "vitest";
import { applyStep } from "@/lib/progress";

describe("live progress", () => {
  it("tracks each agent from running to its real status and ignores other events", () => {
    let rows = applyStep([], { event: "workflow_started" });
    rows = applyStep(rows, { event: "agent_started", agent: "a" });
    expect(rows).toEqual([{ agent: "a", status: "running" }]);
    rows = applyStep(rows, { event: "agent_completed", agent: "a", status: "abstained" });
    expect(rows).toEqual([{ agent: "a", status: "abstained" }]);
  });
});

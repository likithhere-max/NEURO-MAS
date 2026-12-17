import { describe, expect, it } from "vitest";
import { isPreselected, toSaveValues, type ReportValue } from "@/lib/report";

const v = (over: Partial<ReportValue> = {}): ReportValue => ({
  metric: "sodium_mmol_l", label: "Sodium", value: 139, unit: "mmol/L", page: 1, line: 3, source_text: "Sodium 139",
  ref_low: 135, ref_high: 145, ref_source: "report", flag: "within", issues: [], saveable: true, ...over,
});

describe("report review", () => {
  it("never preselects doubtful or unsaveable values", () => {
    expect(isPreselected(v())).toBe(true);
    expect(isPreselected(v({ saveable: false }))).toBe(false);
    expect(isPreselected(v({ issues: ["contradictory_values_in_report"] }))).toBe(false);
  });
  it("marks edited values and skips unticked ones", () => {
    const r = toSaveValues([v(), v({ metric: "potassium_mmol_l", value: 4 })], [true, false], ["140", "4"]);
    expect(r.problem).toBeNull();
    expect(r.values).toHaveLength(1);
    expect(r.values[0]).toMatchObject({ value: 140, edited: true });
  });
  it("blocks blanks, text and two values for one test", () => {
    expect(toSaveValues([v()], [true], [""]).problem).toMatch(/number/);
    expect(toSaveValues([v()], [true], ["abc"]).problem).toMatch(/number/);
    expect(toSaveValues([v(), v({ value: 150 })], [true, true], ["139", "150"]).problem).toMatch(/only one/);
    expect(toSaveValues([v()], [false], ["139"]).problem).toMatch(/at least one/);
  });
});

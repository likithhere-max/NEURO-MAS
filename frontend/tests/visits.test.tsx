import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import ChangesOverTime from "@/components/ChangesOverTime";
import SavedAssessments from "@/components/SavedAssessments";
import { currentSymptoms, isSynthetic, visitTime } from "@/lib/visit";

const row = (n: number, visit_date: string | null) => ({ id: `a${n}`, workflow_id: `w${n}`, number: n, follow_up: n > 1, visit_date,
  created_at: "2026-12-23T03:00:00Z", reported_text: `text ${n}`, record_origin: visit_date ? "synthetic" : null, risk: { category: "MEDIUM" } });

describe("earlier visits", () => {
  it("shows the date of the visit, not the time of saving, and every entry on its own", () => {
    const rows = Array.from({ length: 35 }, (_, i) => row(35 - i, `2026-10-${String((i % 28) + 1).padStart(2, "0")}`));
    render(<SavedAssessments patientId="p" assessments={rows} />);
    expect(screen.getAllByRole("listitem")).toHaveLength(35);
    expect(screen.getAllByRole("link", { name: /Open assessment/ })).toHaveLength(35);
    expect(visitTime(rows[0])).toContain("2026");
    expect(visitTime(rows[0])).not.toMatch(/:/);
    expect(visitTime(row(1, null))).toMatch(/:/);
  });
  it("never lists a denied or past symptom as reported", () => {
    const names = currentSymptoms([{ name: "a", status: "present" }, { name: "b", status: "denied" }, { name: "c", status: "past" }, { name: "d" }, { name: "e", status: "uncertain" }]);
    expect(names.map((x) => x.name)).toEqual(["a", "d", "e"]);
    expect(currentSymptoms(null)).toEqual([]);
  });
  it("knows a synthetic record only from the record itself", () => {
    expect(isSynthetic([row(1, null)])).toBe(false);
    expect(isSynthetic([row(1, null), row(2, "2026-10-01")])).toBe(true);
  });
  it("says that changes are reported, not measured, and shows nothing without a series", () => {
    const h = { visits: 35, from: "2026-09-23", to: "2026-12-23", recurring_symptoms: [{ symptom: "memory problems", visits: 30 }],
      first_reported: [], frequency: [{ date: "2026-09-23", words: "Occasionally" }, { date: "2026-12-20", words: "many times a day" }], severity: [],
      functional_difficulties: [], assistance: [], stable_periods: [{ from: "2026-10-20", to: "2026-10-20", visits: 1 }], worsening_reported_on: ["2026-12-23"] };
    const { container, rerender } = render(<ChangesOverTime workflow={{ agent_results: { longitudinal_agent: { raw_payload: { visit_history: h } } } }} />);
    expect(container.textContent).toMatch(/35 visits/);
    expect(container.textContent).toMatch(/These are not measurements/);
    expect(container.textContent).toMatch(/occasionally.*many times a day/);
    expect(container.textContent).toMatch(/No readings were recorded/);
    rerender(<ChangesOverTime workflow={{ agent_results: {} }} />);
    expect(container.textContent).toBe("");
  });
});

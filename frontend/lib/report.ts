// Pure helpers for the report review screen (unit-tested in tests/report.test.ts).

export type ReportValue = {
  metric: string; label: string; value: number; unit: string; page: number; line: number; source_text: string;
  ref_low: number | null; ref_high: number | null; ref_source: string; flag: string; issues: string[]; saveable: boolean;
  match_score?: number; method?: string;
};

const ISSUE_TEXT: Record<string, string> = {
  unit_missing_assumed_canonical: "No unit printed; the usual unit was assumed.",
  unit_not_recognised: "Unit not recognised, so this cannot be saved.",
  implausible_value: "Value is outside the possible range, so this cannot be saved.",
  expected_whole_number: "Expected a whole number.",
  systolic_not_above_diastolic: "Blood pressure numbers look swapped.",
  contradictory_values_in_report: "The report gives two different values. Tick only the right one.",
  read_by_ocr_please_verify: "Read from an image; please check it.",
  low_ocr_confidence: "The image was hard to read.",
  already_recorded_for_this_date: "This value is already saved for this date.",
};

export const issueText = (code: string) => ISSUE_TEXT[code] ?? code.replace(/_/g, " ");

// A person must actively choose anything doubtful.
const NEEDS_CHOICE = ["contradictory_values_in_report", "unit_missing_assumed_canonical", "low_ocr_confidence",
  "already_recorded_for_this_date"];
export const isPreselected = (v: ReportValue) => v.saveable && !v.issues.some((i) => NEEDS_CHOICE.includes(i));

export function toSaveValues(values: ReportValue[], picked: boolean[], edits: string[]) {
  const out: { metric: string; value: number; page: number; line: number; source_text: string; edited: boolean;
               match_score?: number; method?: string }[] = [];
  for (let i = 0; i < values.length; i++) {
    if (!picked[i] || !values[i].saveable) continue;
    const v = values[i];
    const n = edits[i]?.trim() ? Number(edits[i]) : NaN;
    if (!Number.isFinite(n)) return { values: [], problem: `Enter a number for ${v.label}.` };
    if (out.some((o) => o.metric === v.metric)) return { values: [], problem: `Tick only one value for ${v.label}.` };
    out.push({ metric: v.metric, value: n, page: v.page, line: v.line, source_text: v.source_text, edited: n !== v.value,
               match_score: v.match_score, method: v.method });
  }
  return { values: out, problem: out.length ? null : "Tick at least one value to save." };
}

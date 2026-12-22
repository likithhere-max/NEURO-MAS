// The date a visit happened and the time it was saved are two different things and are never mixed up.

/** "2026-09-23" (or a full stamp) as a readable day. */
export function plainDate(day: string): string {
  const [y, m, d] = String(day).slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

/** The day of the visit when one was entered, otherwise the time of saving. */
export function visitTime(a: any): string {
  if (a?.visit_date) {
    const [y, m, d] = String(a.visit_date).split("-").map(Number);
    return new Date(y, m - 1, d).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  }
  return a?.created_at ? new Date(a.created_at).toLocaleString() : "";
}

/** Invented history: every saved entry of the patient says so itself. */
export const isSynthetic = (assessments: any[]): boolean => assessments.some((a) => a?.record_origin === "synthetic");

/** Symptoms the patient has now. Denied, past or other people's symptoms are kept in the record but never listed as reported. */
export const currentSymptoms = (symptoms: any[] | null | undefined) =>
  (symptoms ?? []).filter((s) => ["present", "uncertain"].includes(String(s?.status ?? "present")));

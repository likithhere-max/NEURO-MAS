// How a candidate's number and an agent's number are shown (2026-12-22 audit F6/F16).
// A candidate's number is a SIMILARITY score: how close the patient's wording is to the knowledge-base entry
// (cosine similarity of text embeddings, or the share of reported words found in the entry's symptom list).
// It is not a probability, a confidence or a chance of having the condition.

export type CandidateLike = { similarity?: number | null; confidence?: number | null; score_kind?: string | null };

/** The number to show for a candidate, and which kind it is. Results stored before 22 Dec 2026 only carry the older
 * scaled score (similarity x 0.75), which is shown under its own name rather than passed off as a similarity. */
export function candidateScore(c: CandidateLike): { value: number; label: string; legacy: boolean } {
  if (typeof c.similarity === "number") return { value: c.similarity, label: "similarity score", legacy: false };
  return { value: Number(c.confidence ?? 0), label: "older match score", legacy: true };
}

export const SIMILARITY_NOTE =
  "The similarity score (0 to 1) says how closely the description's wording matches the knowledge-base entry. " +
  "It is not a probability, and small differences between scores mean nothing.";

type AgentLike = { confidence?: number | null; confidence_kind?: string | null; warnings?: string[] };

/** What an agent's number means, by the kind the backend declares. Unknown kinds keep the old behaviour. */
export function agentScore(r: AgentLike): { text: string; title: string } {
  const pct = `${Math.round(Number(r.confidence ?? 0) * 100)}%`;
  const kind = r.confidence_kind || "";
  if (kind === "not_measured") return { text: "not measured", title: "This agent does not measure its own reliability." };
  if (kind.includes("similarity"))
    return { text: `similarity-based ${pct}`, title: "Derived from wording similarity. NOT a probability." };
  if (kind.startsWith("share_of") || (r.warnings || []).some((w) => w.startsWith("confidence_is_")))
    return { text: `coverage ${pct}`, title: "Share of inputs or rules available. NOT a probability of being correct." };
  return { text: `score ${pct}`, title: "Heuristic agent score. NOT a calibrated probability." };
}

"use client";

// The final AI explanation (backend/app/services/ai_synthesis.py): shown only after the independent AI review completed and
// every sentence passed the rule checks. Emergency message, risk sentence and next steps are fixed server text, not AI text.
import { useState } from "react";

const PARTS: [string, string][] = [
  ["overview", "In short"], ["symptoms", "What you told us"], ["findings", "What the agents found"],
  ["knowledge", "What the knowledge base says"], ["uncertainties", "What is not certain"], ["next_steps", "What to do next"],
];

type Sentence = { text: string; refs: string[] };

function Lines({ list, sources, open }: { list: Sentence[]; sources: Record<string, string>; open: boolean }) {
  return (
    <ul className="mt-1 space-y-1.5">
      {list.map((s, i) => (
        <li key={i}>
          {s.text}
          {open && (
            <ul className="mt-0.5 border-l-2 border-neuro-border pl-3 text-xs text-neuro-muted">
              {s.refs.filter((r) => sources[r]).map((r) => <li key={r}><span className="font-mono">{r}</span> {sources[r]}</li>)}
            </ul>
          )}
        </li>
      ))}
    </ul>
  );
}

export default function FinalExplanation({ presentation: p }: { presentation: any }) {
  const [view, setView] = useState<"patient" | "clinician">("patient");
  const [open, setOpen] = useState(false);
  if (p?.kind !== "ai_synthesis") return null;
  const sections: Record<string, Sentence[]> = p.sections ?? {};
  const sources: Record<string, string> = p.sources ?? {};
  const shown = view === "patient" ? PARTS : ([["clinician_summary", "Summary for a clinician"], ["uncertainties", "Uncertain, missing or recovered"]] as [string, string][]);
  return (
    <section className="card space-y-4 text-sm" aria-label="Final explanation">
      {p.emergency_message && <p role="alert" className="notice notice-critical font-semibold">{p.emergency_message}</p>}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="card-title">{p.headline}</h3>
          <span className="badge badge-info mt-1">Written by AI, checked against the record</span>
        </div>
        <div className="flex gap-1" role="group" aria-label="Who is reading">
          {(["patient", "clinician"] as const).map((v) => (
            <button key={v} type="button" aria-pressed={view === v} onClick={() => setView(v)} className={`btn btn-sm ${view === v ? "btn-primary" : "btn-secondary"}`}>
              {v === "patient" ? "Patient view" : "Clinician view"}
            </button>
          ))}
        </div>
      </div>
      <p className="text-xs text-neuro-muted">{p.ai_verification} {p.meaning}</p>
      {shown.map(([key, title]) => (sections[key] ?? []).length > 0 && (
        <div key={key}>
          <h4 className="font-semibold">{title}</h4>
          <Lines list={sections[key]} sources={sources} open={open} />
        </div>
      ))}
      {view === "clinician" && (sections.clinician_summary ?? []).length === 0 && (
        <p className="text-neuro-muted">No clinician summary passed the checks. The agents&apos; own results are below.</p>
      )}
      <div className="notice notice-warn">
        <p>{p.risk}</p>
        <ul className="mt-1 list-disc pl-5">
          {(p.next_steps ?? []).filter((s: string) => s !== p.emergency_message).map((s: string) => <li key={s}>{s}</li>)}
        </ul>
      </div>
      <div className="flex flex-wrap items-center gap-3 text-xs text-neuro-muted">
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="btn btn-soft btn-sm">
          {open ? "Hide what each sentence rests on" : "Show what each sentence rests on"}
        </button>
        {p.sentences_removed > 0 && <span>{p.sentences_removed} AI sentence{p.sentences_removed === 1 ? "" : "s"} removed because the record did not support {p.sentences_removed === 1 ? "it" : "them"}.</span>}
      </div>
    </section>
  );
}

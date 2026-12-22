"use client";

// Fixed-template result (owner decision 2, 22 Dec 2026), shown when the AI review of an assessment did not complete or
// the result was held back. Every sentence comes from the server's template (backend/app/services/safe_presentation.py).
// The emergency message is always first and never depends on the rest.

export default function TemplateResult({ presentation: p }: { presentation: any }) {
  if (p?.kind !== "fixed_template") return null;
  const symptoms: any[] = p.reported_symptoms ?? [];
  const conditions: any[] = p.conditions_to_consider ?? [];
  const unclear: string[] = p.not_understood ?? [];
  return (
    <section className="card space-y-4 text-sm" aria-label="Unreviewed result">
      {p.emergency_message && <p role="alert" className="notice notice-critical font-semibold">{p.emergency_message}</p>}
      <div>
        <h3 className="card-title">{p.headline}</h3>
        <ul className="notice notice-warn mt-2 space-y-1">
          <li>{p.ai_verification}</li>
          <li>{p.rule_checks}</li>
          <li>{p.meaning}</li>
        </ul>
      </div>
      <div>
        <h4 className="font-semibold">What you reported</h4>
        {symptoms.length > 0 && (
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {symptoms.map((s, i) => (
              <li key={i}>{s.name}{s.uncertain ? " (not certain)" : ""}, from your words: &ldquo;{s.your_words}&rdquo;</li>
            ))}
          </ul>
        )}
        {p.symptoms_note && <p className="text-neuro-muted">{p.symptoms_note}</p>}
        {unclear.length > 0 && (
          <div className="mt-2">
            <p>These parts were not understood. Tell a clinician about them:</p>
            <ul className="list-disc pl-5">{unclear.map((u, i) => <li key={i}>&ldquo;{u}&rdquo;</li>)}</ul>
          </div>
        )}
      </div>
      <div>
        <h4 className="font-semibold">Conditions a clinician could consider</h4>
        {conditions.length > 0 && (
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {conditions.map((c) => (
              <li key={c.disease_id}>
                {c.name}. In common with your description: {(c.shared_with_your_description ?? []).join(", ")}.
                {(c.sources ?? []).map((u: string) => (
                  <a key={u} href={u} target="_blank" rel="noreferrer" className="link ml-1">Source</a>
                ))}
              </li>
            ))}
          </ul>
        )}
        {p.conditions_note && <p className="text-neuro-muted">{p.conditions_note}</p>}
      </div>
      <div>
        <h4 className="font-semibold">Risk</h4>
        <p>{p.risk}</p>
      </div>
      <div>
        <h4 className="font-semibold">What to do</h4>
        <ul className="mt-1 list-disc space-y-1 pl-5">
          {(p.next_steps ?? []).filter((s: string) => s !== p.emergency_message).map((s: string) => <li key={s}>{s}</li>)}
        </ul>
      </div>
    </section>
  );
}

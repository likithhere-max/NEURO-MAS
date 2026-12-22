"use client";

// What the Monitoring Agent read from all saved visits, in order. Words the patient used, compared with each other: no graph,
// no number that was not reported.
import { plainDate } from "@/lib/visit";

const Steps = ({ items }: { items: { date: string; words: string }[] }) => (
  <ol className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-sm">
    {items.map((x, i) => (
      <li key={i} className="flex items-center gap-1.5">
        {i > 0 && <span aria-hidden="true" className="text-neuro-muted">&rarr;</span>}
        <span className="rounded-lg bg-neuro-panel2 px-2 py-0.5">{x.words.toLowerCase()} <span className="text-xs text-neuro-muted">{plainDate(x.date)}</span></span>
      </li>
    ))}
  </ol>
);

export default function ChangesOverTime({ workflow }: { workflow: any }) {
  const h = workflow?.agent_results?.longitudinal_agent?.raw_payload?.visit_history;
  if (!h) return null;
  const Row = ({ title, children }: { title: string; children: React.ReactNode }) => (
    <div className="grid gap-1 sm:grid-cols-[180px_1fr] sm:gap-4">
      <dt className="text-sm font-medium">{title}</dt><dd className="min-w-0 text-sm">{children}</dd>
    </div>
  );
  return (
    <section className="card" aria-label="Changes over time">
      <h2 className="card-title">Changes over time</h2>
      <p className="mb-3 text-xs text-neuro-muted">
        {h.visits} visits, {plainDate(h.from)} to {plainDate(h.to)}. Compared by the Monitoring Agent from what was reported. These are not measurements.
      </p>
      <dl className="space-y-3">
        {h.recurring_symptoms?.length > 0 && (
          <Row title="Recurring">{h.recurring_symptoms.slice(0, 6).map((x: any) => `${x.symptom} (${x.visits} ${x.visits === 1 ? "visit" : "visits"})`).join(", ")}</Row>
        )}
        {h.first_reported?.length > 0 && (
          <Row title="First reported later">{h.first_reported.slice(0, 6).map((x: any) => `${x.symptom} (${plainDate(x.date)})`).join(", ")}</Row>
        )}
        {h.frequency?.length > 1 && <Row title="How often"><Steps items={h.frequency} /></Row>}
        {h.severity?.length > 1 && <Row title="How strong"><Steps items={h.severity} /></Row>}
        {h.functional_difficulties?.length > 0 && (
          <Row title="Daily activities">{h.functional_difficulties.map((x: any) => `${x.activity} (${x.visits} ${x.visits === 1 ? "visit" : "visits"}, since ${plainDate(x.first)})`).join(", ")}</Row>
        )}
        {h.assistance?.length > 1 && <Row title="Family help"><Steps items={h.assistance} /></Row>}
        {h.stable_periods?.length > 0 && (
          <Row title="Reported as unchanged">{h.stable_periods.map((x: any) => x.visits === 1 ? plainDate(x.from) : `${plainDate(x.from)} to ${plainDate(x.to)}`).join(", ")}</Row>
        )}
        {h.worsening_reported_on?.length > 0 && <Row title="Reported as worse">on {h.worsening_reported_on.length} {h.worsening_reported_on.length === 1 ? "visit" : "visits"}</Row>}
        {!workflow.agent_results.longitudinal_agent.raw_payload.anomaly_reports && <Row title="Measured change">None. No readings were recorded.</Row>}
      </dl>
    </section>
  );
}

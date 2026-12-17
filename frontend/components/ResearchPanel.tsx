"use client";

// Results from models trained on SYNTHETIC data. Shown to clinicians only, always labelled, never as a finding.

import { useEffect, useState } from "react";
import { api, loadSession } from "@/lib/api";
import { metricLabel } from "@/lib/format";

export const percent = (v: number) => `${Math.round(v * 100)}%`;
export const words = (s: string | null | undefined) => (s ?? "").replace(/_/g, " ");

export function Bar({ label, value }: { label: string; value: number }) {
  return (
    <div className="text-xs">
      <div className="flex justify-between gap-2"><span>{label}</span><span className="tabular-nums">{percent(value)}</span></div>
      <div className="h-1.5 rounded-full bg-neuro-panel2 overflow-hidden mt-1">
        <div className="h-full bg-neuro-muted" style={{ width: percent(value) }} />
      </div>
    </div>
  );
}

export const SCORE_NOTE = "Model scores, calibrated on synthetic data only. They are not a probability for a real person.";

export function provenance(m: any): string {
  if (!m?.version) return "";
  return `${words(m.task)} v${m.version}, ${words(m.algorithm)}, ${words(m.calibration) || "no calibration recorded"}, ` +
    `trained ${m.trained_at?.slice(0, 10)} on synthetic data, file ${m.sha256?.slice(0, 8)}`;
}

export function SymptomResult({ r }: { r: any }) {
  return (
    <div className="space-y-2 text-sm">
      {r.status === "predicted" && <p>Closest simulated pattern: <span className="font-medium">{r.ranked[0].description}</span></p>}
      {r.status === "abstained" && <p className="text-neuro-warn">No answer given: {r.reason}. This is not a normal result.</p>}
      {r.status === "unavailable" && <p className="text-neuro-muted">Model unavailable: {words(r.reason)}.</p>}
      {r.ranked?.map((x: any) => <Bar key={x.pattern} label={x.description} value={x.probability} />)}
      {r.ranked && <p className="text-xs text-neuro-muted">{SCORE_NOTE}</p>}
      {r.because_of?.length > 0 && (
        <p className="text-xs text-neuro-muted">Pushed towards it by: {r.because_of.map((b: any) => words(b.symptom)).join(", ")}</p>
      )}
      {r.recorded && (
        <p className="text-xs text-neuro-muted">
          Recorded: {r.recorded.symptoms.map(words).join(", ") || "no recognised symptoms"}
          {r.recorded.denied.length > 0 && <>. Denied: {r.recorded.denied.map(words).join(", ")}</>}
          {r.recorded.missing.length > 0 && <>. Missing: {r.recorded.missing.map(words).join(", ")}</>}
        </p>
      )}
    </div>
  );
}

export function seriesLine(task: string, r: any): string {
  const name = { anomaly: "Sudden latest change", progression: "Course", risk_escalation: "Escalation pattern" }[task] ?? task;
  if (!r || r.status === "unavailable") return `${name}: model unavailable`;
  if (r.status === "abstained") return `${name}: no answer (${r.reason})`;
  if (task === "progression") return `${name}: ${r.course} (score ${percent(r.probabilities[r.course])})`;
  const flagged = `${name}: ${r.flagged ? "flagged for review" : "not flagged"} (score ${percent(r.probability)})`;
  // Silence about a jump must not read as reassurance about a slow decline.
  return task === "anomaly" && !r.flagged ? `${flagged}. This says nothing about slow trends.` : flagged;
}

function Series({ metrics }: { metrics: Record<string, any> }) {
  const all = Object.entries(metrics);
  if (!all.length) return <p className="text-sm text-neuro-muted">No measurements to look at yet.</p>;
  const answered = all.filter(([, e]) => e.status !== "abstained");
  const skipped = all.filter(([, e]) => e.status === "abstained");
  const reasons = Array.from(new Set(skipped.map(([, e]) => e.reason as string)));
  return (
    <div className="space-y-2 text-sm">
      {answered.map(([metric, e]) => (
        <div key={metric}>
          <span className="font-medium">{metricLabel(metric)}</span>
          {Object.entries(e).map(([task, r]) => <p key={task} className="text-xs text-neuro-muted">{seriesLine(task, r)}</p>)}
        </div>
      ))}
      {reasons.map((reason) => (
        <p key={reason} className="text-xs text-neuro-muted">
          No answer ({reason}): {skipped.filter(([, e]) => e.reason === reason).map(([m]) => metricLabel(m)).join(", ")}
        </p>
      ))}
    </div>
  );
}

// Fetched separately from the patient's record: the server gives it to clinicians only and never stores it.
function usedModels(research: any): string[] {
  const results = research.metrics ? Object.values<any>(research.metrics).flatMap((e) => Object.values<any>(e)) : [research];
  return Array.from(new Set(results.map((r) => provenance(r?.model)).filter(Boolean)));
}

export default function ResearchPanel({ patientId, part }: { patientId: string; part: "diagnosis" | "series" }) {
  const [research, setResearch] = useState<any>(null);
  const [overview, setOverview] = useState<any>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    setResearch(null);
    setOverview(null);
    setFailed(false);
    if (loadSession().role !== "clinician") return;
    api.getResearchSignal(patientId)
      .then((d: any) => {
        if (!live) return;
        setResearch(d[part]);
        setOverview(d.orchestrator ?? null);
      })
      .catch(() => live && setFailed(true));
    return () => { live = false; };
  }, [patientId, part]);
  if (!research && !failed) return null;
  return (
    <section aria-label="Synthetic research signal" className="card border-dashed">
      <div className="flex flex-wrap items-center gap-2 mb-2">
        <h2 className="font-semibold">Research signal</h2>
        <span className="badge badge-warn">SYNTHETIC · RESEARCH ONLY</span>
      </div>
      {failed ? (
        <p className="text-sm text-neuro-muted">The research signal could not be loaded. Nothing else is affected.</p>
      ) : (
        <>
          <p className="text-xs text-neuro-muted mb-3">{research.note ?? "This research model could not run."}</p>
          {overview && <p className="text-sm mb-3">{overview.statement}</p>}
          {research.metrics ? <Series metrics={research.metrics} /> : <SymptomResult r={research} />}
          {research.metrics && <p className="text-xs text-neuro-muted mt-2">{SCORE_NOTE}</p>}
          {usedModels(research).length > 0 && (
            <details className="text-xs text-neuro-muted mt-2">
              <summary className="cursor-pointer">Which models answered</summary>
              <ul className="list-disc pl-4 mt-1">{usedModels(research).map((m) => <li key={m}>{m}</li>)}</ul>
            </details>
          )}
        </>
      )}
    </section>
  );
}

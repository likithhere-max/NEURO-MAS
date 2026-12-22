"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { usePatient } from "@/components/PatientContext";
import { applyStage, applyStep } from "@/lib/progress";
import AgentPipeline from "@/components/AgentPipeline";
import AssessmentSummary from "@/components/AssessmentSummary";
import { useDemo } from "@/lib/demo";
import { loadSession } from "@/lib/api";
import { PageHeader } from "@/components/ui";
import { AiStatusNote } from "@/components/AiStatusNote";

const FOLLOW_UPS: [string, string][] = [
  ["onset", "When did it start?"],
  ["worsening", "How has it changed over time?"],
  ["severity", "How severe is it?"],
  ["frequency", "How often does it occur?"],
  ["location", "Where does it occur?"],
  ["triggers", "Anything that triggers it?"],
  ["associated", "Any associated symptoms?"],
];

// Yes / No answers to exactly the things the risk rules look for. "Not sure" is not sent: unknown is not "no".
const QUICK_CHECK: [string, string][] = [
  ["worse", "Is it getting worse?"],
  ["shaking", "Any shaking?"],
  ["walking", "Walking slower, unsteady or falls?"],
  ["fits", "Fits, blackouts or seizures?"],
];

export default function SymptomAssessmentPage() {
  const { patientId, runAssessment } = usePatient();
  const router = useRouter();
  const demo = useDemo();
  const [freeText, setFreeText] = useState("");
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [quick, setQuick] = useState<Record<string, string>>({});
  const [visitDate, setVisitDate] = useState("");
  const [synthetic, setSynthetic] = useState(false);
  const [clinician, setClinician] = useState(false);
  useEffect(() => setClinician(loadSession().role === "clinician"), []);
  const [showStructured, setShowStructured] = useState(false);
  const [running, setRunning] = useState(false);
  const [steps, setSteps] = useState<any[]>([]);
  const [stages, setStages] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [urgent, setUrgent] = useState(false);
  const [result, setResult] = useState<any | null>(null);

  async function analyze() {
    if (!freeText.trim()) {
      setError("Please describe what you're experiencing first.");
      return;
    }
    setError(null);
    setUrgent(false);
    setResult(null);
    setRunning(true);
    setSteps([]);
    setStages({});

    // Only what was typed now. Earlier reports stay their own entries; the server compares with them itself.
    const quick_check = Object.fromEntries(Object.entries(quick).filter(([, v]) => v === "yes" || v === "no"));
    try {
      const res = await runAssessment({
        free_text: freeText.trim(),
        ...(Object.keys(quick_check).length ? { quick_check } : {}),
        ...(clinician && visitDate ? { visit_date: visitDate, ...(synthetic ? { record_origin: "synthetic" } : {}) } : {}),
        onset_answer: answers.onset || undefined,
        worsening_answer: answers.worsening || undefined,
        severity_answer: answers.severity || undefined,
        frequency_answer: answers.frequency || undefined,
        location_answer: answers.location || undefined,
        triggers_answer: answers.triggers || undefined,
        associated_symptoms_answer: answers.associated || undefined,
      }, (step) => {
        if (step.event === "urgent") setUrgent(true);
        else if (step.event === "stage") setStages((all) => applyStage(all, step));
        else setSteps((all) => applyStep(all, step));
      });
      setResult(res);
      setFreeText("");
      setAnswers({});
      setQuick({});
      setVisitDate("");
    } catch (err: any) {
      setError(err.message);
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="max-w-4xl space-y-6">
      <PageHeader title="Report new symptoms" subtitle="Each report is saved as its own entry with its own time." />
      <AiStatusNote patientId={patientId} screen="assessment" />
      <div className="card">
        <h2 className="card-title mb-1">Tell us what you&apos;re experiencing</h2>
        <p className="mb-3 text-sm text-neuro-muted">
          Use everyday words. You do not need to name a condition, and you do not need to repeat earlier reports.
        </p>
        <textarea
          value={freeText}
          onChange={(e) => setFreeText(e.target.value)}
          rows={5}
          placeholder="Describe your symptoms in your own words…"
          aria-label="Your symptoms"
          className="w-full input"
        />
        {demo && (
          <button type="button" className="btn btn-soft btn-sm mt-2 mr-4" onClick={() => setFreeText(demo.sample_symptoms)}>
            Use the demo example
          </button>
        )}
        <fieldset className="mt-4">
          <legend className="text-sm font-semibold">Quick check (optional)</legend>
          <p className="mb-2 text-xs text-neuro-muted">These answers help the risk rules say more than &quot;not enough information&quot;.</p>
          <div className="grid gap-2 sm:grid-cols-2">
            {QUICK_CHECK.map(([key, label]) => (
              <div key={key} role="group" aria-label={label} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-neuro-border px-3 py-2">
                <span className="text-sm">{label}</span>
                <span className="flex gap-1">
                  {([["yes", "Yes"], ["no", "No"], ["", "Not sure"]] as const).map(([value, text]) => (
                    <button key={text} type="button" aria-pressed={(quick[key] ?? "") === value} disabled={running}
                      onClick={() => setQuick((q) => ({ ...q, [key]: value }))}
                      className={`btn btn-sm ${(quick[key] ?? "") === value ? "btn-soft" : "btn-secondary"}`}>{text}</button>
                  ))}
                </span>
              </div>
            ))}
          </div>
        </fieldset>
        <button onClick={() => setShowStructured((v) => !v)} className="mt-3 block text-xs text-neuro-accent">
          {showStructured ? "Hide" : "Add"} optional details {showStructured ? "▲" : "▼"}
        </button>
        {showStructured && clinician && (
          <div className="mt-3 flex flex-wrap items-end gap-4">
            <label className="text-xs text-neuro-muted">
              <span className="mb-1 block">Date of an earlier visit (leave empty for today)</span>
              <input type="date" className="input" value={visitDate} onChange={(e) => setVisitDate(e.target.value)} />
            </label>
            <label className="flex items-center gap-2 pb-2 text-sm">
              <input type="checkbox" checked={synthetic} onChange={(e) => setSynthetic(e.target.checked)} />
              Synthetic record (invented history)
            </label>
          </div>
        )}
        {showStructured && (
          <div className="grid sm:grid-cols-2 gap-3 mt-3">
            {FOLLOW_UPS.map(([key, label]) => (
              <div key={key}>
                <label className="text-xs text-neuro-muted block mb-1">{label}</label>
                <input
                  value={answers[key] || ""}
                  onChange={(e) => setAnswers((a) => ({ ...a, [key]: e.target.value }))}
                  className="w-full input"
                  placeholder="Optional — skip if unsure"
                />
              </div>
            ))}
          </div>
        )}
        {error && <div className="text-neuro-critical text-sm mt-3">{error}</div>}
        <button
          onClick={analyze}
          disabled={running}
          className="btn btn-primary mt-4"
        >
          {running ? "Analyzing…" : "Analyze Symptoms"}
        </button>
      </div>

      {(urgent || result?.workflow?.is_emergency) && (
        <p role="alert" className="notice notice-critical">
          What you described can be a sign of an emergency. Do not wait for this analysis — call your emergency number or
          get to emergency care now.
        </p>
      )}
      {result?.extraction_available === false && (
        <p role="status" className="notice notice-info">
          The description could not be read automatically, so only the safety rules ran on your own words.
        </p>
      )}

      {(running || steps.length > 0 || Object.keys(stages).length > 0) && <AgentPipeline steps={steps} running={running} stages={stages} verification={result?.workflow?.verification} />}

      {result?.extraction_method === "built_in_reader" && (
        <p role="status" className="notice notice-info">
          Symptoms were read by the built-in phrase reader, not an AI language model:{" "}
          {result.extracted.symptoms.map((x: any) => x.name).join(", ")}. It recognises a limited list and may miss
          some of what was described.
        </p>
      )}
      {result?.workflow && <AssessmentSummary workflow={result.workflow} />}

      {result && (
        <div className="card">
          <h2 className="font-semibold mb-2">Assessment complete</h2>
          <p className="mb-2 text-sm text-neuro-muted">Saved as its own entry in the assessment history.</p>
          <p className="text-sm text-neuro-muted mb-3">
            {result.extracted.symptoms.length === 0
              ? "No specific symptom could be read from this description. That does not mean nothing is wrong — try describing what happens, when and how often."
              : `Extracted ${result.extracted.symptoms.length} symptom(s). View the full breakdown:`}
          </p>
          {result.observations_saved === false && (
            <p role="status" className="notice notice-info mb-3">
              The result was saved, but the individual symptom entries could not be stored.
            </p>
          )}
          <div className="flex gap-3 flex-wrap">
            <button
              onClick={() => router.push(`/patient/${patientId}/analysis`)}
              className="btn btn-primary"
            >
              View Analysis
            </button>
            <button
              onClick={() => router.push(`/patient/${patientId}/risk`)}
              className="btn btn-secondary"
            >
              View Risk
            </button>
            <button
              onClick={() => router.push(`/patient/${patientId}`)}
              className="btn btn-secondary"
            >
              Back to overview
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

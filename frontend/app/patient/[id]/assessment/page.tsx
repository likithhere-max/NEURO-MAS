"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { usePatient } from "@/components/PatientContext";
import { applyStage, applyStep } from "@/lib/progress";
import AgentPipeline from "@/components/AgentPipeline";
import AssessmentSummary from "@/components/AssessmentSummary";
import { useDemo } from "@/lib/demo";
import { PageHeader } from "@/components/ui";
import { AiStatusNote } from "@/components/AiStatusNote";

const FOLLOW_UPS: [string, string][] = [
  ["onset", "When did it start / has it changed?"],
  ["worsening", "Is it getting worse?"],
  ["severity", "How severe is it?"],
  ["frequency", "How often does it occur?"],
  ["location", "Where does it occur?"],
  ["triggers", "Anything that triggers it?"],
  ["associated", "Any associated symptoms?"],
];

export default function SymptomAssessmentPage() {
  const { patientId, runAssessment, latestAssessment } = usePatient();
  const router = useRouter();
  const demo = useDemo();
  const [freeText, setFreeText] = useState("");
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [showStructured, setShowStructured] = useState(false);
  const [running, setRunning] = useState(false);
  const [steps, setSteps] = useState<any[]>([]);
  const [stages, setStages] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [urgent, setUrgent] = useState(false);
  const [result, setResult] = useState<any | null>(null);

  // Section 25 (demo script) step 10: a follow-up symptom typed in after a
  // prior assessment already exists must be treated as an UPDATE to the same
  // patient picture, not a brand-new, unrelated case -- otherwise the
  // diagnostic pipeline loses everything reported earlier. We don't have (or
  // want) a second "merge" endpoint on the backend; instead we carry the
  // prior free-text forward and combine it with the new input into one
  // cumulative narrative, which is exactly the input shape
  // extract_symptom_profile() already knows how to read.
  const priorText: string | undefined = latestAssessment?.free_text?.trim() || undefined;
  const isUpdate = Boolean(priorText);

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

    // IMPORTANT: `priorText` (latestAssessment.free_text) is already the full
    // cumulative history from every prior update -- it may itself already
    // contain earlier "Update:" labels. Appending a single new "Update:"
    // line grows this linearly, one label per turn. Previously this
    // re-wrapped the whole prior text in ANOTHER "Previously reported:"
    // label every time, which compounded ("Previously reported: Previously
    // reported: ...") after just two updates -- fixed here.
    // The server accepts 20,000 characters. The newest words always go in full; the oldest history is dropped first.
    const effectiveFreeText = (priorText ? `${priorText}\n\nUpdate: ${freeText.trim()}` : freeText.trim()).slice(-20000);

    try {
      const res = await runAssessment({
        free_text: effectiveFreeText,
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
    } catch (err: any) {
      setError(err.message);
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="max-w-4xl space-y-6">
      <PageHeader title="Symptom assessment" subtitle="Symptoms in plain words. The result is decision support and needs clinician review." />
      <AiStatusNote patientId={patientId} screen="assessment" />
      <div className="card">
        <h2 className="card-title mb-1">
          {isUpdate ? "Update your assessment" : "Tell us what you’re experiencing"}
        </h2>
        <p className="text-sm text-neuro-muted mb-3">
          {isUpdate
            ? "Describe what's new or has changed since your last update — it will be combined with what you already told us, not replace it."
            : "Describe your symptoms in your own words — there’s no need to name a condition."}
        </p>
        {isUpdate && (
          <div className="mb-3 rounded-xl border border-neuro-border bg-neuro-panel2 px-3 py-2 text-xs text-neuro-muted">
            Previously reported: <span className="text-neuro-text">{priorText}</span>
          </div>
        )}
        <textarea
          value={freeText}
          onChange={(e) => setFreeText(e.target.value)}
          rows={5}
          placeholder={isUpdate ? "What's new or different since last time…" : "Describe your symptoms in your own words…"}
          className="w-full input"
        />
        {demo && (
          <button type="button" className="btn btn-soft btn-sm mt-2 mr-4" onClick={() => setFreeText(demo.sample_symptoms)}>
            Use the demo example
          </button>
        )}
        <button onClick={() => setShowStructured((v) => !v)} className="text-xs text-neuro-accent mt-3">
          {showStructured ? "Hide" : "Add"} optional details {showStructured ? "▲" : "▼"}
        </button>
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
          {running ? "Analyzing…" : isUpdate ? "Update Assessment" : "Analyze Symptoms"}
        </button>
      </div>

      {(urgent || result?.workflow?.is_emergency) && (
        <p role="alert" className="notice notice-critical">
          What you described can be a sign of an emergency. Do not wait for this analysis — call your emergency number or
          get to emergency care now.
        </p>
      )}
      {result?.extraction_available === false && (
        <p role="status" className="notice notice-warn">
          The description could not be read automatically, so only the safety rules ran on your own words.
        </p>
      )}

      {(running || steps.length > 0 || Object.keys(stages).length > 0) && <AgentPipeline steps={steps} running={running} stages={stages} />}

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
          <p className="text-sm text-neuro-muted mb-3">
            {result.extracted.symptoms.length === 0
              ? "No specific symptom could be read from this description. That does not mean nothing is wrong — try describing what happens, when and how often."
              : `Extracted ${result.extracted.symptoms.length} symptom(s). View the full breakdown:`}
          </p>
          {result.observations_saved === false && (
            <p role="status" className="notice notice-warn mb-3">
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
              Back to Dashboard
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, loadSession } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";
import { Bar, SymptomResult, percent, seriesLine, words } from "@/components/ResearchPanel";

const STATES: Record<string, [string, string]> = {
  NOT_TRAINED: ["Not trained", "badge-info"],
  TRAINING: ["Training", "badge-info"],
  TRAINED: ["Trained, not evaluated", "badge-warn"],
  EVALUATED: ["Evaluated", "badge-warn"],
  RESEARCH_ONLY: ["Research only", "badge-warn"],
  VALIDATION_REQUIRED: ["Validation required", "badge-warn"],
  UNAVAILABLE: ["Unavailable", "badge-high"],
  RETIRED: ["Retired", "badge-high"],
};
const METRICS: [string, string][] = [
  ["accuracy", "Accuracy"], ["macro_precision", "Precision"], ["macro_recall", "Recall"], ["macro_f1", "F1"],
  ["roc_auc_ovr_macro", "ROC-AUC"], ["pr_auc_macro", "PR-AUC"], ["expected_calibration_error", "Calibration error"],
  ["alert_recall", "Recall at alert threshold"], ["alert_precision", "Precision at alert threshold"],
  ["alert_specificity", "Specificity at alert threshold"], ["alert_f1", "F1 at alert threshold"],
  ["alert_pr_auc", "PR-AUC"], ["alert_roc_auc", "ROC-AUC"],
  ["silhouette", "Silhouette"], ["agreement_with_simulator_pattern_ari", "Agreement with simulator (ARI)"],
];
const why = (reason: string | null | undefined) =>
  !reason ? "" : reason === "not_configured" || reason === "no_model_installed" ? "No model is installed." : words(reason);
const SPLITS: Record<string, string> = {
  test: "Test", shifted: "Harder cohort", independent: "Independent generator",
  test_from_free_text: "From free text", shifted_from_free_text: "Free text, harder",
};

function Confusion({ m }: { m: { labels: string[]; rows_are_true: number[][] } }) {
  return (
    <div className="overflow-x-auto">
      <table className="text-[11px] tabular-nums">
        <caption className="text-left text-neuro-muted mb-1">Confusion matrix (rows: true class)</caption>
        <thead><tr><th />{m.labels.map((l, i) => <th key={l} className="px-1.5 text-neuro-muted" title={words(l)}>{i + 1}</th>)}</tr></thead>
        <tbody>
          {m.rows_are_true.map((row, i) => {
            const total = row.reduce((a, b) => a + b, 0) || 1;
            return (
              <tr key={m.labels[i]}>
                <th className="text-left pr-2 font-normal text-neuro-muted">{i + 1}. {words(m.labels[i])}</th>
                {row.map((n, j) => (
                  <td key={j} className="px-1.5 text-center" style={{ background: `rgba(105,85,185,${(0.45 * n) / total})` }}>{n}</td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

// Claimed score against how often it was right, one dot per score band; the line is perfect calibration.
function Reliability({ points }: { points: { mean_confidence: number; observed: number; n: number }[] }) {
  const total = points.reduce((a, p) => a + p.n, 0) || 1;
  return (
    <figure>
      <svg viewBox="-4 -4 108 108" className="w-32 h-32" role="img" aria-label="Reliability diagram">
        <rect x="0" y="0" width="100" height="100" fill="none" stroke="currentColor" strokeOpacity="0.3" />
        <line x1="0" y1="100" x2="100" y2="0" stroke="currentColor" strokeOpacity="0.5" strokeDasharray="3 3" />
        {points.map((p) => (
          <circle key={p.mean_confidence} cx={100 * p.mean_confidence} cy={100 - 100 * p.observed}
            r={1.5 + 6 * Math.sqrt(p.n / total)} fill="#6955B9">
            <title>{`score ${percent(p.mean_confidence)}, right ${percent(p.observed)}, ${p.n} cases`}</title>
          </circle>
        ))}
      </svg>
      <figcaption>Across: model score. Up: how often it was right.</figcaption>
    </figure>
  );
}

function Evaluation({ m }: { m: any }) {
  const a = m.alerting;
  return (
    <>
      {m.test_set && <p>Test: {m.test_set}.</p>}
      {m.selected_by && <p>Chosen by: {words(m.selected_by)}.</p>}
      {m.calibration && <p>Calibration: {words(m.calibration)}.</p>}
      {m.calibration_comparison && (
        <table className="tabular-nums">
          <thead className="text-left"><tr><th className="pr-3">Method (calibration patients)</th><th className="pr-3">Brier</th><th>Calibration error</th></tr></thead>
          <tbody>
            {Object.entries(m.calibration_comparison).map(([name, v]: [string, any]) => (
              <tr key={name}><td className="pr-3">{name}</td><td className="pr-3">{v.brier_multiclass.toFixed(3)}</td><td>{v.expected_calibration_error.toFixed(3)}</td></tr>
            ))}
          </tbody>
        </table>
      )}
      {(a?.reliability ?? m.reliability) && <Reliability points={a?.reliability ?? m.reliability} />}
      {a?.confusion && (
        <p>
          Alert threshold {a.alert_threshold}: recall {percent(a.recall)}, precision {percent(a.precision)}, specificity {percent(a.specificity)}.
          Missed {a.confusion.false_negative} of {a.confusion.false_negative + a.confusion.true_positive}; false alerts {a.confusion.false_positive}.
        </p>
      )}
      {m.missed_cases?.recall_by_weeks_of_warning && (
        <p>
          Recall by weeks of warning: {Object.entries(m.missed_cases.recall_by_weeks_of_warning)
            .map(([w, v]: [string, any]) => `${w}: ${percent(v.recall)}`).join(", ")}.
        </p>
      )}
      {m.independent?.length > 0 && (
        <div>
          <p className="text-neuro-warn">Synthetic stress test by the simulator&apos;s author (not an independent score):</p>
          <ul className="list-disc pl-4">
            {m.independent.map((r: any) => (
              <li key={r.case}>
                {r.case}: {r.answered_share !== undefined
                  ? `answered ${percent(r.answered_share)}, right when answered ${percent(r.accuracy_when_answered)}`
                  : `recall ${percent(r.recall)}, precision ${percent(r.precision)}`}
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}

function SandboxResult({ task, out }: { task: string; out: any }) {
  const r = out.result;
  if (!r) return null;
  return (
    <div role="status" className="border border-neuro-border rounded-lg p-3 space-y-2 text-sm">
      {out.input?.text && <p className="text-neuro-muted">&ldquo;{out.input.text}&rdquo;</p>}
      {task === "symptom_pattern" ? <SymptomResult r={r} />
        : ["progression", "anomaly", "risk_escalation"].includes(task) ? <p>{seriesLine(task, r)}</p>
        : (
          <>
            <p>{r.status}{r.answer !== undefined ? `: ${words(String(r.answer))}` : ""}{r.group ? `: group ${r.group}` : ""}{r.reason ? ` (${words(r.reason)})` : ""}</p>
            {r.probabilities && Object.entries(r.probabilities).map(([k, v]) => <Bar key={k} label={words(k)} value={v as number} />)}
          </>
        )}
      {out.simulator_answer && (
        <p className="text-xs text-neuro-muted">
          Simulator&apos;s own answer: {Object.entries(out.simulator_answer).filter(([, v]) => v !== null)
            .map(([k, v]) => `${words(k)} ${words(String(v))}`).join(", ")}
        </p>
      )}
    </div>
  );
}

function SyntheticCard({ m }: { m: any }) {
  const [out, setOut] = useState<any>(null);
  const [example, setExample] = useState(0);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [label, tone] = STATES[m.state] ?? [m.state, "badge-info"];
  const splits = Object.keys(SPLITS).filter((s) => m.metrics?.[s]);
  const rows = METRICS.filter(([k]) => splits.some((s) => m.metrics[s][k] !== undefined));

  async function run(typed: boolean) {
    setBusy(true);
    setError(null);
    try {
      setOut(await api.runSandbox(m.id, typed ? { text } : { example }));
      if (!typed) setExample(example + 1);
    } catch (e: any) {
      setError(friendlyMessage(String(e?.message ?? "")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="card space-y-3" aria-label={m.name}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="font-semibold">{m.name}</h3>
          <p className="text-xs text-neuro-muted">{words(m.model_type) || "no model"} · used by: {m.used_by}</p>
        </div>
        <span className={`badge ${tone}`}>{label}</span>
      </div>
      {m.classification && <p className="text-xs text-neuro-warn">{m.classification}</p>}
      {m.reason && <p className="text-sm text-neuro-warn">{words(m.reason)}</p>}
      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-xs tabular-nums">
            <thead className="text-neuro-muted text-left">
              <tr><th className="py-1">On synthetic data</th>{splits.map((s) => <th key={s} className="px-2">{SPLITS[s]}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map(([k, name]) => (
                <tr key={k} className="border-t border-neuro-border">
                  <td className="py-1">{name}</td>
                  {splits.map((s) => <td key={s} className="px-2">{m.metrics[s][k]?.toFixed(3) ?? "–"}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <details className="text-xs">
        <summary className="cursor-pointer text-neuro-accent">Evaluation, data, limits and hardware</summary>
        <div className="mt-2 space-y-3 text-neuro-muted">
          <Evaluation m={m} />
          <ul className="list-disc pl-4">{m.limitations?.map((l: string) => <li key={l}>{l}</li>)}</ul>
          {m.development_note && <p>{m.development_note}</p>}
          <p>
            Version {m.version} · trained {m.trained_at?.slice(0, 10)} in {m.training_seconds}s on {m.hardware?.device?.toUpperCase()}
            {m.hardware?.gpu ? ` (${m.hardware.gpu})` : ""}
          </p>
          {m.datasets?.map((d: any) => <p key={d.name}>Dataset {d.name}: {d.patients} synthetic patients, seed {d.seed}</p>)}
          {m.quality_gate && <p>Quality gate: {m.quality_gate.rule} {m.quality_gate.passed ? "(passed)" : "(failed)"}</p>}
          {m.confusion_matrix && <Confusion m={m.confusion_matrix} />}
        </div>
      </details>
      {m.available && m.has_sandbox !== false && (
        <div className="space-y-2">
          <div className="flex flex-wrap gap-2">
            <button type="button" disabled={busy} onClick={() => run(false)}
              className="btn btn-primary btn-sm">
              {busy ? "Running..." : "Try a synthetic example"}
            </button>
          </div>
          {m.id === "symptom_pattern" && (
            <form onSubmit={(e) => { e.preventDefault(); run(true); }} className="flex flex-wrap gap-2">
              <input aria-label="Symptom description" required maxLength={2000} value={text} onChange={(e) => setText(e.target.value)}
                placeholder="Or type made-up symptoms (not a real patient's)"
                className="flex-1 min-w-[12rem] input" />
              <button disabled={busy} className="btn btn-secondary btn-sm">Run text</button>
            </form>
          )}
          {error && <p role="alert" className="text-xs text-neuro-critical">{error}</p>}
          {out && <SandboxResult task={m.id} out={out} />}
        </div>
      )}
    </article>
  );
}

function OwnMeasurements({ usable }: { usable: any[] }) {
  const [patients, setPatients] = useState<any[]>([]);
  const [patient, setPatient] = useState("");
  const [modality, setModality] = useState("");
  const [input, setInput] = useState("");
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const chosen = usable.find((m) => m.modality === modality);

  useEffect(() => {
    if (usable.length) api.listPatients().then(setPatients).catch(() => setPatients([]));
  }, [usable.length]);

  async function run(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setResult(null);
    let payload: { features?: Record<string, number>; gait_series_text?: string } = {};
    if (chosen && !chosen.uses_app_measurements) {
      if (modality === "physionet-gait" && !input.trim().startsWith("{")) payload = { gait_series_text: input };
      else {
        try {
          payload = { features: JSON.parse(input) };
        } catch {
          return setError('Enter the measurements as JSON, for example {"name": 1.5}.');
        }
      }
    }
    setBusy(true);
    try {
      setResult(await api.runResearchModel(patient, modality, payload));
    } catch (err: any) {
      setError(friendlyMessage(String(err?.message ?? "")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card">
      <h3 className="font-semibold mb-2">Run a real-data model on a patient</h3>
      {usable.length === 0 ? (
        <p className="text-sm text-neuro-muted">No research model is installed, so there is nothing to run.</p>
      ) : (
        <form onSubmit={run} className="space-y-3 text-sm">
          <select aria-label="Patient" required value={patient} onChange={(e) => setPatient(e.target.value)}
            className="input mr-2">
            <option value="">Choose a patient</option>
            {patients.map((p) => <option key={p.id} value={p.id}>{p.full_name ?? p.id}</option>)}
          </select>
          <select aria-label="Research model" required value={modality} onChange={(e) => { setModality(e.target.value); setResult(null); }}
            className="input">
            <option value="">Choose a model</option>
            {usable.map((m) => <option key={m.modality} value={m.modality}>{m.modality}</option>)}
          </select>
          {chosen && !chosen.uses_app_measurements && (
            <textarea aria-label="Measurements" required rows={5} value={input} onChange={(e) => setInput(e.target.value)}
              placeholder={`Measurements in this dataset's own format (${chosen.required_inputs.length} inputs)`}
              className="w-full input" />
          )}
          {chosen?.uses_app_measurements && <p className="text-neuro-muted">Uses this patient&apos;s newest saved recording.</p>}
          <button disabled={busy} className="btn btn-primary">
            {busy ? "Running..." : "Run"}
          </button>
        </form>
      )}
      {error && <p role="alert" className="text-neuro-critical text-sm mt-2">{error}</p>}
      {result && (
        <div role="status" className="mt-3 text-sm">
          <p className="font-medium">{result.status}{result.reason ? `: ${why(result.reason)}` : ""}</p>
          {result.note && <p className="text-neuro-muted">{result.note}</p>}
          <pre className="mt-2 text-xs overflow-x-auto">{JSON.stringify(result, null, 2)}</pre>
        </div>
      )}
    </div>
  );
}

export default function ModelsPage() {
  const router = useRouter();
  const [data, setData] = useState<any>(null);
  const [health, setHealth] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);

  // The two lists load separately, so one failing never hides the other.
  const load = useCallback(() => {
    setError(null);
    const failed = (e: any) => setError(friendlyMessage(String(e?.message ?? "")));
    api.getModelRegistry().then(setData).catch(failed);
    api.getModelHealth().then(setHealth).catch(failed);
  }, []);

  useEffect(() => {
    if (!loadSession().token) router.push("/login");
    else load();
  }, [router, load]);

  const synthetic = data?.models.filter((m: any) => m.group === "synthetic") ?? [];
  const usable = (health?.research_models ?? []).filter((m: any) => m.available);
  const real = [
    ...(health?.models ?? []).map((m: any) => ({
      key: m.model, name: m.model, ok: m.usable, status: m.usable ? "Loaded (not validated)" : "Unavailable", reason: m.reason,
    })),
    ...(health?.research_models ?? []).map((m: any) => ({
      key: m.modality, name: `Research: ${m.modality}`, ok: m.available,
      status: m.available ? "Loaded (research only)" : "Unavailable", reason: m.reason,
    })),
  ];
  const gpu = data?.neural_comparison;

  return (
    <div className="space-y-6">
      <div>
        <h1>Model status</h1>
        <p className="text-sm text-neuro-muted">
          None of these models is clinically validated. When a model is missing, the app says so and uses its rules;
          a missing model never means a normal result.
        </p>
      </div>
      {error && (
        <div role="alert" className="text-neuro-critical text-sm">
          {error} <button type="button" onClick={load} className="underline">Try again</button>
        </div>
      )}
      {!data && !health && !error && <p className="text-sm text-neuro-muted">Loading...</p>}
      {data && (
        <>
          <dl className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {[
              ["Research models ready", `${synthetic.filter((m: any) => m.available).length} of ${synthetic.length}`],
              ["Real-data models loaded", health ? `${real.filter((m) => m.ok).length} of ${real.length}` : "–"],
              ["Clinician research view", data.synthetic_research_enabled ? "On (labelled)" : "Off"],
              ["Clinically validated", "None"],
            ].map(([k, v]) => (
              <div key={k} className="card">
                <dt className="text-xs text-neuro-muted">{k}</dt>
                <dd className="text-xl font-semibold mt-1">{v}</dd>
              </div>
            ))}
          </dl>

          <section className="space-y-3">
            <h2 className="font-semibold">Trained on synthetic data</h2>
            <p className="text-sm text-neuro-muted">
              These scores show how well each model recovers the rules of a computer simulator. They say nothing about
              accuracy on real patients. Try them here on made-up input; no patient record is read.
            </p>
            <div className="grid lg:grid-cols-2 gap-4 items-start">
              {synthetic.map((m: any) => <SyntheticCard key={m.id} m={m} />)}
            </div>
          </section>

          {data.course_comparison && (
            <section className="card overflow-x-auto">
              <h2 className="font-semibold mb-1">Symptom course: model comparison</h2>
              <p className="text-xs text-neuro-muted mb-2">
                Same target and patients. {data.course_comparison.promoted
                  ? "The neural model passed the rule set beforehand and is preferred; the previous one is kept."
                  : "The served model was kept."}
              </p>
              <table className="w-full text-xs tabular-nums">
                <thead className="text-left text-neuro-muted"><tr><th>Model</th><th>Frozen test</th><th>Harder cohort</th><th>Independent generator</th></tr></thead>
                <tbody>
                  {data.course_comparison.contenders.map((c: any) => (
                    <tr key={c.name} className="border-t border-neuro-border">
                      <td className="py-1">{words(c.name)}</td><td>{percent(c.frozen_accuracy)}</td>
                      <td>{percent(c.shifted_accuracy)}</td><td>{percent(c.independent_accuracy)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}

          {data.experiments?.length > 0 && (
            <section className="card">
              <h2 className="font-semibold mb-2">Experiment history</h2>
              <ol className="space-y-2 text-sm">
                {data.experiments.map((e: any) => (
                  <li key={e.experiment} className="border-t border-neuro-border pt-2">
                    <p className="font-medium">{e.date} · {e.experiment}</p>
                    <p className="text-neuro-muted text-xs">{e.result} {e.decision}</p>
                  </li>
                ))}
              </ol>
            </section>
          )}

          {gpu && (
            <section className="card overflow-x-auto">
              <h2 className="font-semibold mb-1">Neural network comparison</h2>
              <p className="text-xs text-neuro-muted mb-2">
                Run on {gpu.hardware.gpu ?? "CPU"}{gpu.hardware.vram_total_gb ? `, ${gpu.hardware.vram_total_gb} GB` : ""}. Not used by the app.
              </p>
              <table className="w-full text-xs tabular-nums">
                <thead className="text-left text-neuro-muted"><tr><th>Model</th><th>Accuracy</th><th>ROC-AUC</th><th>Harder cohort accuracy</th><th>Peak VRAM</th></tr></thead>
                <tbody>
                  {Object.entries(gpu.tasks).map(([name, t]: [string, any]) => (
                    <tr key={name} className="border-t border-neuro-border">
                      <td className="py-1">{words(name)}</td><td>{percent(t.test_accuracy)}</td><td>{t.test_roc_auc_ovr_macro.toFixed(3)}</td>
                      <td>{percent(t.shifted_accuracy)}</td><td>{t.peak_vram_mb ? `${t.peak_vram_mb} MB` : "CPU"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}

        </>
      )}
      {health && (
        <section className="space-y-3">
          <h2 className="font-semibold">For real labelled data</h2>
          <div className="card overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-neuro-muted">
                <tr><th className="py-1">Model</th><th>Status</th><th>Why</th></tr>
              </thead>
              <tbody>
                {real.map((m) => (
                  <tr key={m.key} className="border-t border-neuro-border">
                    <td className="py-1 capitalize">{m.name}</td>
                    <td>{m.status}</td>
                    <td className="text-neuro-muted">{why(m.reason)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <OwnMeasurements usable={usable} />
        </section>
      )}
    </div>
  );
}

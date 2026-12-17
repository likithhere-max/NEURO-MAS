"use client";

// Report upload: the server reads the file, the person reviews every value, and only ticked values are saved.
// Nothing is stored by the "read" step.

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePatient } from "@/components/PatientContext";
import { api } from "@/lib/api";
import { parseApiError, friendlyMessage } from "@/lib/errors";
import { ErrorState, PageHeader } from "@/components/ui";
import { issueText, isPreselected, toSaveValues, type ReportValue } from "@/lib/report";

function message(err: any): string {
  const { status, detail } = parseApiError(err?.message ?? "");
  // These statuses carry a sentence written for the user (file too big, OCR unavailable, already saved).
  if (detail && [409, 413, 422, 503].includes(status ?? 0)) return detail;
  return friendlyMessage(err?.message ?? "");
}

const FLAG_BADGE: Record<string, string> = { low: "badge-warn", high: "badge-warn", within: "badge-ok", no_range: "badge-info" };
const FLAG_TEXT: Record<string, string> = { low: "Below range", high: "Above range", within: "In range", no_range: "No range" };

export default function ReportsPage() {
  const { patientId, refreshAll } = usePatient();
  const [busy, setBusy] = useState<"reading" | "saving" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [result, setResult] = useState<any | null>(null);
  const [filename, setFilename] = useState("");
  const [picked, setPicked] = useState<boolean[]>([]);
  const [edits, setEdits] = useState<string[]>([]);
  const [reportDate, setReportDate] = useState("");
  const [chosen, setChosen] = useState<Record<string, boolean>>({});
  const [history, setHistory] = useState<any[]>([]);

  const [historyFailed, setHistoryFailed] = useState(false);
  async function loadHistory() {
    try {
      setHistory(await api.listReports(patientId));
      setHistoryFailed(false);
    } catch {
      setHistoryFailed(true);
    }
  }
  useEffect(() => {
    loadHistory();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [patientId]);

  async function onFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = ""; // allow choosing the same file again
    if (!file) return;
    setError(null);
    setDone(null);
    setResult(null);
    setBusy("reading");
    try {
      const r = await api.extractReport(patientId, file);
      setResult(r);
      setChosen({});
      setFilename(file.name.slice(0, 200));
      setPicked(r.values.map(isPreselected));
      setEdits(r.values.map((v: ReportValue) => String(v.value)));
      setReportDate(r.report_date ?? "");
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(null);
    }
  }

  async function save() {
    setError(null);
    const { values, problem } = toSaveValues(result.values, picked, edits);
    const medications = result.medications.filter((m: string) => chosen[`med:${m}`]);
    const symptoms = result.symptoms.filter((m: string) => chosen[`sym:${m}`]);
    const allergies = result.allergies.filter((m: string) => chosen[`alg:${m}`]);
    const history = result.history.filter((m: string) => chosen[`his:${m}`]);
    const listsOnly = medications.length + symptoms.length + allergies.length + history.length > 0;
    if (problem && !(listsOnly && !values.length && !picked.some(Boolean))) return setError(problem);
    if (!reportDate) return setError("Choose the report date first.");
    setBusy("saving");
    const { name, age, sex } = result.demographics ?? {};
    try {
      const r = await api.saveReport(patientId, { sha256: result.sha256, filename, report_date: reportDate, values, medications, symptoms, allergies, history,
        identity: { name, age, sex }, confirm_identity: !!chosen.identity, confirm_duplicate: !!chosen.duplicate });
      setDone(`Saved ${r.saved} values, ${r.medications_added} medicines, ${r.allergies_added} allergies and ${r.symptoms_added} symptoms dated ${r.report_date}.`);
      setResult(null);
      await Promise.all([loadHistory(), refreshAll()]);
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="max-w-5xl space-y-6">
      <PageHeader title="Health records" subtitle="Upload a report, check every value that was read, then save what is right." />
      <div className="card border-2 border-dashed border-neuro-accent2/40">
        <h2 className="card-title mb-1">Upload a medical report</h2>
        <p className="text-sm text-neuro-muted mb-3">
          PDF, PNG or JPEG up to 8 MB. The file is read on our own server and is not sent to an AI service. Check every
          value before saving.
        </p>
        <input type="file" accept="application/pdf,image/png,image/jpeg" onChange={onFile} disabled={busy !== null}
               aria-label="Choose a report file" className="text-sm" />
        {busy === "reading" && <p className="text-sm text-neuro-muted mt-2">Reading the report…</p>}
        {error && <p role="alert" className="text-sm text-neuro-critical mt-2">{error}</p>}
        {done && (
          <p className="text-sm text-neuro-ok mt-2">
            {done} <Link className="underline" href={`/patient/${patientId}/longitudinal`}>See trends</Link>
          </p>
        )}
      </div>

      {result && (
        <div className="card space-y-3">
          {result.warnings.map((w: string) => (
            <p key={w} className="text-sm text-neuro-warn">{w}</p>
          ))}
          {result.values.length > 0 && (
            <>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-neuro-muted text-left">
                    <tr><th className="py-1 pr-2">Save</th><th className="pr-2">Test</th><th className="pr-2">Value</th>
                        <th className="pr-2">Range</th><th className="pr-2">Result</th><th>Read from</th></tr>
                  </thead>
                  <tbody>
                    {result.values.map((v: ReportValue, i: number) => (
                      <tr key={`${v.page}-${v.line}-${v.metric}`} className="border-t border-neuro-border align-top">
                        <td className="py-2 pr-2">
                          <input type="checkbox" aria-label={`Save ${v.label}`} checked={picked[i] ?? false} disabled={!v.saveable}
                                 onChange={(e) => setPicked(picked.map((p, j) => (j === i ? e.target.checked : p)))} />
                        </td>
                        <td className="pr-2 py-2">{v.label}</td>
                        <td className="pr-2 py-2 whitespace-nowrap">
                          <input inputMode="decimal" aria-label={`${v.label} value`} value={edits[i] ?? ""} disabled={!v.saveable}
                                 onChange={(e) => setEdits(edits.map((x, j) => (j === i ? e.target.value : x)))}
                                 className="w-24 input" /> {v.unit}
                        </td>
                        <td className="pr-2 py-2 whitespace-nowrap">
                          {v.ref_low ?? ""}{v.ref_low != null && v.ref_high != null ? " – " : v.ref_high != null ? "< " : v.ref_low != null ? "+" : ""}{v.ref_high ?? ""}
                          {v.ref_source === "generic_default" && <div className="text-xs text-neuro-muted">general range</div>}
                        </td>
                        <td className="pr-2 py-2"><span className={`badge ${FLAG_BADGE[v.flag]}`}>{FLAG_TEXT[v.flag]}</span></td>
                        <td className="py-2">
                          <div className="text-xs text-neuro-muted">page {v.page}: “{v.source_text}”</div>
                          {v.issues.map((x) => <div key={x} className="text-xs text-neuro-warn">{issueText(x)}</div>)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {result.already_saved && <p className="text-sm text-neuro-warn">This report was already saved for this patient.</p>}
            </>
          )}
              <label className="block text-sm">
                Report date{" "}
                <input type="date" value={reportDate} onChange={(e) => setReportDate(e.target.value)}
                       className="input" />
              </label>
          {result.unread_lines.length > 0 && (
            <div className="text-sm border-t border-neuro-border pt-3">
              <p className="text-neuro-warn mb-1">Lines with numbers that were not understood. Add any of these by hand in Longitudinal:</p>
              {result.unread_lines.map((l: string) => <p key={l} className="text-xs text-neuro-muted">{l}</p>)}
            </div>
          )}
          {result.history_matches?.length > 0 && (
            <p className="text-sm text-neuro-muted">
              Ticking these history lines also adds the condition to the patient:{" "}
              {result.history_matches.map((m: any) => `${m.preferred_name} (from “${m.text}”)`).join("; ")}.
            </p>
          )}
          {result.warnings.some((w: string) => w.includes("Check it is the right report")) && (
            <label className="block text-sm text-neuro-warn">
              <input type="checkbox" checked={chosen.identity ?? false}
                     onChange={(e) => setChosen({ ...chosen, identity: e.target.checked })} /> I checked: this report is
              about this patient.
            </label>
          )}
          {error?.includes("already saved (from another file)") && (
            <label className="block text-sm text-neuro-warn">
              <input type="checkbox" checked={chosen.duplicate ?? false}
                     onChange={(e) => setChosen({ ...chosen, duplicate: e.target.checked })} /> Keep this copy too.
            </label>
          )}
          {result.missing?.length > 0 && (
            <p className="text-sm text-neuro-muted">Not found in the report: {result.missing.join(", ")}.</p>
          )}
          {([["Medicines", "med", result.medications], ["Symptoms", "sym", result.symptoms],
             ["Allergies", "alg", result.allergies], ["History", "his", result.history]] as const)
            .filter(([, , items]) => items.length > 0)
            .map(([title, key, items]) => (
              <fieldset key={key} className="text-sm border-t border-neuro-border pt-3">
                <legend className="font-medium">{title} found — tick to save</legend>
                {items.map((m: string) => (
                  <label key={m} className="block">
                    <input type="checkbox" checked={chosen[`${key}:${m}`] ?? false}
                           onChange={(e) => setChosen({ ...chosen, [`${key}:${m}`]: e.target.checked })} /> {m}
                  </label>
                ))}
              </fieldset>
            ))}
          <button onClick={save} disabled={busy !== null || result.already_saved}
                  className="btn btn-primary">
            {busy === "saving" ? "Saving…" : "Save ticked items"}
          </button>
        </div>
      )}

      {historyFailed && <ErrorState message="Saved reports could not be loaded." onRetry={loadHistory} />}
      {history.length > 0 && (
        <div className="card">
          <h2 className="font-semibold mb-2">Saved reports</h2>
          <ul className="text-sm space-y-1">
            {history.map((h, i) => (
              <li key={i}>
                {h.report_date} — {h.filename} ({h.values.length} values)
                {([["Medicines", h.medications], ["Allergies", h.allergies], ["History", h.history]] as const)
                  .filter(([, items]) => items?.length)
                  .map(([title, items]) => <div key={title} className="text-xs text-neuro-muted">{title}: {items.join("; ")}</div>)}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

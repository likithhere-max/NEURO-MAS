"use client";

// External-AI consent (as recorded by the server, never assumed) and a copy of the patient's record.

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";
import { CardHeader } from "@/components/ui";

type ConsentText = {
  version: string;
  service: string;
  uses: { key: string; title: string; text: string }[];
  protection: string;
  without_consent: string[];
  withdraw: string;
};
type Consent = {
  status: "granted" | "not_granted" | "needs_renewal" | "unavailable";
  reason?: string;
  recorded_at: string | null;
  recorded_by_you: boolean;
  text?: ConsentText;                 // absent on a server older than this page: then nobody can agree here
  patient_has_account: boolean;
  you_are_the_patient: boolean;
  enforced: boolean;
  external_processing_mode: string;
  policy?: "consent_required" | "on_by_default";
  ai_active?: boolean;
  opted_out?: boolean;
  ai_processing_enabled?: boolean;
};

const RENEW: Record<string, string> = {
  given_under_earlier_wording: "it was given for an earlier version of this text",
  not_recorded_by_the_patient: "it was not recorded from the patient's own account",
  record_incomplete: "the record does not say who gave it or when",
};

export function ConsentCard({ patientId }: { patientId: string }) {
  const [consent, setConsent] = useState<Consent | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      setConsent(await api.getAiConsent(patientId));
    } catch (e: any) {
      setError(`The current choice could not be read. ${friendlyMessage(e?.message ?? "")}`);
    }
  }, [patientId]);
  useEffect(() => { setConsent(null); setConfirmed(false); load(); }, [load]);

  async function choose(granted: boolean) {
    setBusy(true);
    setError(null);
    try {
      await api.setAiConsent(patientId, !granted ? { granted } : {
        granted, text_version: consent?.text?.version, patient_agreed_in_person: !consent?.patient_has_account && confirmed,
      });
      setConfirmed(false);
      await load();
    } catch (e: any) {
      setError(`Your choice was not saved. ${friendlyMessage(e?.message ?? "")}`);
    } finally {
      setBusy(false);
    }
  }

  const when = consent?.recorded_at ? ` on ${new Date(consent.recorded_at).toLocaleString()}` : "";
  const granted = consent?.status === "granted";
  const stored = granted || consent?.status === "needs_renewal";
  const canGive = (consent?.policy !== "on_by_default" || consent?.opted_out) && consent?.text && !granted && consent.status !== "unavailable" && consent.external_processing_mode !== "disabled";
  const byDefault = consent?.policy === "on_by_default";
  const switchedOff = consent?.external_processing_mode === "disabled" || consent?.ai_processing_enabled === false;
  const onlyPatient = consent?.patient_has_account && !consent.you_are_the_patient;
  return (
    <div id="ai-consent" className="card text-sm space-y-3">
      <CardHeader title="AI processing of patient data"
        sub={byDefault ? "This prototype holds invented patients only, so AI is on by default. That is a server setting, not consent."
          : "A separate choice. Creating an account or signing in does not count as agreeing to this."} />
      {!consent && !error && <p className="text-neuro-muted">Reading the recorded choice…</p>}
      {consent && (
        <>
          <p className="font-semibold">
            {byDefault && !granted ? (consent.opted_out ? `AI processing was turned off for this patient${when}. Nothing is sent.`
              : switchedOff ? "AI processing is off." : "AI processing is on for this patient. No consent has been asked for or recorded.")
              : granted ? `Consent given${when}.`
              : consent.status === "needs_renewal" ? `The consent recorded${when} no longer counts, because ${RENEW[consent.reason ?? ""] ?? "it is incomplete"}. Nothing is sent.`
              : consent.status === "not_granted" ? (consent.recorded_at ? `Consent not given (recorded${when}).` : "No consent has been recorded.")
              : "This database cannot record consent yet. Nothing is treated as consent."}
          </p>
          {switchedOff ? (
            <p className="notice notice-info">External AI is switched off on this server.</p>
          ) : byDefault ? (
            <p className="notice notice-warn">Do not enter real names or real health information. You can turn AI off for this patient at any time.</p>
          ) : !consent.enforced ? (
            <p className="notice notice-warn">
              This server is not set to require consent: text may be sent to the outside service even without it.
            </p>
          ) : null}
          {consent.external_processing_mode === "unredacted" && (
            <p className="notice notice-critical">This server sends text without removing identifiers.</p>
          )}
          {!consent.text && <p className="notice notice-warn">The server did not supply the consent text, so agreement cannot be recorded here yet.</p>}
          {consent.text && <div className="space-y-2">
            <p className="font-semibold">{byDefault ? "While AI is on" : "If the answer is yes"}, this is sent to {consent.text.service}:</p>
            <ul className="list-disc space-y-1 pl-5">
              {consent.text.uses.map((u) => <li key={u.key}><span className="font-medium">{u.title}.</span> {u.text}</li>)}
            </ul>
            <p>{consent.text.protection}</p>
            <p className="font-semibold">{byDefault ? "While AI is off:" : "If the answer is no:"}</p>
            <ul className="list-disc space-y-1 pl-5">{consent.text.without_consent.map((t) => <li key={t}>{t}</li>)}</ul>
            <p>{byDefault ? "Once it is off, nothing more is sent. Text that was already sent cannot be called back." : consent.text.withdraw}</p>
          </div>}
          {canGive && onlyPatient && (
            <p className="notice notice-info">Only the patient can agree to this, from their own account.</p>
          )}
          {canGive && !consent.patient_has_account && (
            <label className="flex items-start gap-2">
              <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-1" />
              <span>I am a clinician. This patient has no account, was shown this text, and agreed to it in person.</span>
            </label>
          )}
          <div className="flex flex-wrap gap-2">
            {canGive && !onlyPatient && (
              <button type="button" disabled={busy || (!consent.patient_has_account && !confirmed)} onClick={() => choose(true)} className="btn btn-primary">
                {busy ? "Saving…" : consent.patient_has_account ? "I agree to AI processing" : "Record the patient's agreement"}
              </button>
            )}
            {byDefault && !stored && !consent.opted_out && consent.status !== "unavailable" && (
              <button type="button" disabled={busy} onClick={() => choose(false)} className="btn btn-secondary">
                {busy ? "Saving…" : "Turn AI off for this patient"}
              </button>
            )}
            {stored && (
              <button type="button" disabled={busy} onClick={() => choose(false)} className="btn btn-secondary">
                {busy ? "Saving…" : "Withdraw consent"}
              </button>
            )}
          </div>
        </>
      )}
      {error && (
        <p role="alert" className="notice notice-critical">
          {error} <button type="button" className="underline" onClick={load}>Try again</button>
        </p>
      )}
    </div>
  );
}

export function ExportCard({ patientId }: { patientId: string }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  async function download() {
    setBusy(true);
    setMessage(null);
    try {
      const record = await api.exportRecord(patientId);
      const url = URL.createObjectURL(new Blob([JSON.stringify(record, null, 2)], { type: "application/json" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `patient-record-${patientId}.json`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setMessage({ ok: true, text: "Downloaded. The file holds health information, so keep it somewhere private." });
    } catch (e: any) {
      setMessage({ ok: false, text: `Nothing was downloaded. ${friendlyMessage(e?.message ?? "")}` });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card text-sm space-y-3">
      <CardHeader title="Download the record" sub="Everything stored for this patient that you may see, as one JSON file. Each download is recorded." />
      <button type="button" className="btn btn-secondary" disabled={busy} onClick={download}>{busy ? "Preparing…" : "Download record"}</button>
      {message && <p role={message.ok ? "status" : "alert"} className={`notice ${message.ok ? "notice-ok" : "notice-critical"}`}>{message.text}</p>}
    </div>
  );
}

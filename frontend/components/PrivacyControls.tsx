"use client";

// External-AI consent (as recorded by the server, never assumed) and a copy of the patient's record.

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";
import { CardHeader } from "@/components/ui";

type Consent = {
  status: "granted" | "not_granted" | "unavailable";
  recorded_at: string | null;
  recorded_by_you: boolean;
  enforced: boolean;
  external_processing_mode: string;
};

export function ConsentCard({ patientId }: { patientId: string }) {
  const [consent, setConsent] = useState<Consent | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      setConsent(await api.getAiConsent(patientId));
    } catch (e: any) {
      setError(`The current choice could not be read. ${friendlyMessage(e?.message ?? "")}`);
    }
  }, [patientId]);
  useEffect(() => { setConsent(null); load(); }, [load]);

  async function choose(granted: boolean) {
    setBusy(true);
    setError(null);
    try {
      await api.setAiConsent(patientId, granted);
      await load();
    } catch (e: any) {
      setError(`Your choice was not saved. ${friendlyMessage(e?.message ?? "")}`);
    } finally {
      setBusy(false);
    }
  }

  const when = consent?.recorded_at ? ` on ${new Date(consent.recorded_at).toLocaleString()}` : "";
  return (
    <div className="card text-sm space-y-3">
      <CardHeader title="External AI consent"
        sub="Whether text about this patient, with identifiers removed where detected, may be sent to an outside AI service." />
      {!consent && !error && <p className="text-neuro-muted">Reading the recorded choice…</p>}
      {consent && (
        <>
          <p className="font-semibold">
            {consent.status === "granted" ? `Consent given${when}.`
              : consent.status === "not_granted" ? (consent.recorded_at ? `Consent not given (recorded${when}).` : "No consent has been recorded.")
              : "This database cannot record consent yet. Nothing is treated as consent."}
          </p>
          {consent.external_processing_mode === "disabled" ? (
            <p className="notice notice-info">External AI is switched off on this server.</p>
          ) : !consent.enforced ? (
            <p className="notice notice-warn">
              This server is not set to require consent: text may be sent to the outside service even without it.
            </p>
          ) : null}
          {consent.external_processing_mode === "unredacted" && (
            <p className="notice notice-critical">This server sends text without removing identifiers.</p>
          )}
          {consent.status !== "unavailable" && (
            <button type="button" disabled={busy} onClick={() => choose(consent.status !== "granted")}
              className={`btn ${consent.status === "granted" ? "btn-secondary" : "btn-primary"}`}>
              {busy ? "Saving…" : consent.status === "granted" ? "Withdraw consent" : "Record consent"}
            </button>
          )}
          <p className="text-neuro-muted">Record only a choice the patient has made. Text already sent cannot be recalled.</p>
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

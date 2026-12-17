"use client";

// A record of which medicines were taken and when. It never suggests a change.

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { parseApiError, friendlyMessage } from "@/lib/errors";

type Med = { id: string; name: string; active: boolean; schedule?: string | null; started_on?: string | null; stopped_on?: string | null };

export function MedicationHistory({ patientId }: { patientId: string }) {
  const [meds, setMeds] = useState<Med[]>([]);
  const [name, setName] = useState("");
  const [schedule, setSchedule] = useState("");
  const [started, setStarted] = useState("");
  const [stopDate, setStopDate] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [state, setState] = useState<"loading" | "ok" | "failed">("loading");

  const load = () => api.listMedications(patientId)
    .then((m: any) => { setMeds(m); setState("ok"); })
    .catch(() => setState("failed"));
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [patientId]);

  async function run(action: () => Promise<unknown>) {
    setError(null);
    try {
      await action();
      await load();
    } catch (err: any) {
      const { detail } = parseApiError(err?.message ?? "");
      setError(detail ?? friendlyMessage(err?.message ?? ""));
    }
  }

  const field = "input";
  return (
    <div className="card text-sm space-y-3">
      <h2 className="font-semibold">Medication history</h2>
      {state === "failed" && (
        <p role="alert" className="notice notice-critical">
          The medication list could not be loaded. Do not assume there are no medicines.{" "}
          <button type="button" className="underline" onClick={load}>Try again</button>
        </p>
      )}
      {state === "loading" && <p className="text-neuro-muted">Loading medicines…</p>}
      {state === "ok" && meds.length === 0 && <p className="text-neuro-muted">No medicines recorded.</p>}
      <ul className="space-y-2">
        {meds.map((m) => (
          <li key={m.id} className="flex flex-wrap items-center gap-2">
            <span className={m.active ? "" : "text-neuro-muted line-through"}>{m.name}</span>
            <span className="text-neuro-muted">
              {m.schedule} {m.started_on ? `from ${m.started_on}` : ""} {m.stopped_on ? `to ${m.stopped_on}` : ""}
            </span>
            {m.active && (
              <>
                <input type="date" aria-label={`Stop date for ${m.name}`} value={stopDate[m.id] ?? ""} className={field}
                       onChange={(e) => setStopDate({ ...stopDate, [m.id]: e.target.value })} />
                <button type="button" disabled={!stopDate[m.id]} className="underline disabled:opacity-50"
                        onClick={() => run(() => api.changeMedication(patientId, m.id, { stopped_on: stopDate[m.id] }))}>
                  Record as stopped
                </button>
              </>
            )}
          </li>
        ))}
      </ul>
      <form className="flex flex-wrap gap-2 items-end"
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                await api.addMedication(patientId, { name, schedule: schedule || null, started_on: started || null });
                setName(""); setSchedule(""); setStarted("");
              });
            }}>
        <input required placeholder="Medicine and strength" aria-label="Medicine" value={name} className={field}
               onChange={(e) => setName(e.target.value)} />
        <input placeholder="How often (e.g. 1-0-1)" aria-label="How often" value={schedule} className={field}
               onChange={(e) => setSchedule(e.target.value)} />
        <label className="text-neuro-muted">Started <input type="date" value={started} className={field}
               onChange={(e) => setStarted(e.target.value)} /></label>
        <button className="btn btn-primary">Add record</button>
      </form>
      {error && <p role="alert" className="text-neuro-critical">{error}</p>}
    </div>
  );
}

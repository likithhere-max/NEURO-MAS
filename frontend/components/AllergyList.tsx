"use client";

// Recorded allergies. An empty list means none was recorded, not that the person has none.

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";

type Allergy = { id: string; substance: string };

export function AllergyList({ patientId }: { patientId: string }) {
  const [items, setItems] = useState<Allergy[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [substance, setSubstance] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setFailed(false);
    try {
      setItems(await api.listAllergies(patientId));
    } catch {
      setFailed(true);
    }
  }, [patientId]);
  useEffect(() => { setItems(null); load(); }, [load]);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    if (!substance.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await api.addAllergy(patientId, substance.trim());
      setSubstance("");
      await load();
    } catch (err: any) {
      setError(`The allergy was not saved. ${friendlyMessage(err?.message ?? "")}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card text-sm space-y-3" aria-label="Allergies">
      <h2 className="font-semibold">Allergies</h2>
      {failed ? (
        <p role="alert" className="notice notice-critical">
          Allergies could not be loaded. Do not assume there are none.{" "}
          <button type="button" className="underline" onClick={load}>Try again</button>
        </p>
      ) : items === null ? (
        <p className="text-neuro-muted">Loading allergies…</p>
      ) : items.length === 0 ? (
        <p className="text-neuro-muted">None recorded. This does not mean the person has no allergies.</p>
      ) : (
        <ul className="flex flex-wrap gap-2">{items.map((a) => <li key={a.id} className="badge badge-warn">{a.substance}</li>)}</ul>
      )}
      <form className="flex flex-wrap items-center gap-2" onSubmit={add}>
        <input className="input" aria-label="Allergy" placeholder="Medicine or substance" maxLength={200}
          value={substance} onChange={(e) => setSubstance(e.target.value)} />
        <button className="btn btn-secondary" disabled={busy || !substance.trim()}>{busy ? "Saving…" : "Add allergy"}</button>
      </form>
      {error && <p role="alert" className="text-neuro-critical">{error}</p>}
    </section>
  );
}

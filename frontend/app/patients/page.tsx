"use client";

import { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { api, loadSession } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";
import { PATIENT_SECTIONS } from "@/components/NavBar";
import { Avatar, CardHeader, EmptyState, ErrorState, Loading, PageHeader } from "@/components/ui";
import Icon from "@/components/icons";

function NewPatient({ diseases, onCreated }: { diseases: any[] | null; onCreated: () => void }) {
  const [name, setName] = useState("");
  const [age, setAge] = useState("");
  const [condition, setCondition] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    setDone(null);
    let created: any = null;
    try {
      created = await api.createPatient({ full_name: name.trim(), ...(age ? { age: Number(age) } : {}) });
      // The create endpoint does not store conditions; a chosen one goes through the conditions endpoint.
      const disease = diseases?.find((d) => d.disease_id === condition);
      if (disease) await api.addCondition(created.id, { disease_id: disease.disease_id, preferred_name: disease.preferred_name });
      setDone(`${name.trim()} was added.`);
      setName("");
      setAge("");
      setCondition("");
    } catch (err: any) {
      const why = friendlyMessage(String(err?.message ?? ""));
      // Say which half failed, so the patient is not created twice.
      setError(created ? `The patient was added, but the condition was not saved. ${why}` : why);
    } finally {
      setBusy(false);
      if (created) onCreated();
    }
  }

  return (
    <section className="card h-fit" aria-label="New patient">
      <CardHeader title="New patient" sub="A known condition is recorded history, not a diagnosis made here." />
      <form onSubmit={submit} className="space-y-3">
        <label className="block"><span className="field-label">Full name</span>
          <input required maxLength={200} className="input w-full" value={name} onChange={(e) => setName(e.target.value)} /></label>
        <label className="block"><span className="field-label">Age (optional)</span>
          <input type="number" min={0} max={130} className="input w-full" value={age} onChange={(e) => setAge(e.target.value)} /></label>
        <label className="block"><span className="field-label">Known condition (optional)</span>
          <select className="input w-full" value={condition} onChange={(e) => setCondition(e.target.value)}>
            <option value="">{diseases === null ? "Condition list unavailable" : "None recorded yet"}</option>
            {diseases?.map((d) => <option key={d.disease_id} value={d.disease_id}>{d.preferred_name}</option>)}
          </select></label>
        {error && <p role="alert" className="notice notice-critical">{error}</p>}
        {done && <p role="status" className="notice notice-ok">{done}</p>}
        <button className="btn btn-primary w-full" disabled={busy || !name.trim()}>{busy ? "Creating…" : "Create patient"}</button>
      </form>
    </section>
  );
}

function Directory() {
  const router = useRouter();
  const params = useSearchParams();
  const section = PATIENT_SECTIONS[params?.get("open") ?? ""];
  const [patients, setPatients] = useState<any[] | null>(null);
  const [diseases, setDiseases] = useState<any[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [condition, setCondition] = useState("");
  const [role, setRole] = useState<string | null>(null);

  const load = useCallback(() => {
    setError(null);
    api.listPatients().then((p: any) => setPatients(p)).catch((e: any) => setError(friendlyMessage(e.message)));
    api.listDiseases().then((d: any) => setDiseases(d?.diseases || [])).catch(() => setDiseases(null));
  }, []);

  useEffect(() => {
    const { token, role } = loadSession();
    if (!token) return router.push("/login");
    if (role === "caregiver") return router.push("/caregiver");
    setRole(role);
    load();
  }, [router, load]);

  // A patient with one record is the only choice there is, so a sidebar section opens straight on it.
  const ownRecord = role === "patient" && patients?.length === 1 ? patients[0].id : null;
  useEffect(() => {
    if (ownRecord && section) router.replace(`/patient/${ownRecord}${section.path}`);
  }, [ownRecord, section, router]);

  const conditions = Array.from(new Set((patients ?? []).flatMap((p) => p.conditions ?? []))).sort() as string[];
  const shown = (patients ?? []).filter((p) =>
    String(p.full_name).toLowerCase().includes(query.trim().toLowerCase()) && (!condition || p.conditions?.includes(condition)));
  const hrefFor = (id: string) => `/patient/${id}${section?.path ?? ""}`;

  return (
    <>
      <PageHeader title="Patients" subtitle="Patients you are allowed to see." />
      {section && (
        <p role="status" className="notice notice-info mb-4 flex items-center gap-2">
          <Icon name="info" /> Choose a patient to open {section.label.toLowerCase()}.
        </p>
      )}
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
        <section className="card min-w-0" aria-label="Patient directory">
          <div className="mb-3 flex flex-wrap gap-2">
            <input type="search" aria-label="Filter patients by name" placeholder="Filter by name" className="input min-w-0 flex-1"
              value={query} onChange={(e) => setQuery(e.target.value)} />
            <select aria-label="Filter by condition" className="input max-w-full" value={condition} onChange={(e) => setCondition(e.target.value)}>
              <option value="">All conditions</option>
              {conditions.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          {error ? <ErrorState message={`Patients could not be loaded. ${error}`} onRetry={load} />
            : patients === null ? <Loading label="Loading patients…" />
            : !patients.length ? <EmptyState icon="patients" title="No patients yet">Create one with the form.</EmptyState>
            : !shown.length ? <EmptyState icon="search" title="No match">No patient fits this filter.</EmptyState>
            : (
              <div className="overflow-x-auto">
                <table className="data-table">
                  <thead><tr><th>Patient</th><th>Age</th><th className="hidden sm:table-cell">Sex</th><th>Conditions</th><th><span className="sr-only">Open</span></th></tr></thead>
                  <tbody>
                    {shown.map((p) => (
                      <tr key={p.id} className="hover:bg-neuro-panel2">
                        <td>
                          <Link href={hrefFor(p.id)} className="flex items-center gap-3 font-semibold hover:text-neuro-accent">
                            <span className="hidden sm:flex"><Avatar name={p.full_name} size="sm" /></span>{p.full_name}
                          </Link>
                        </td>
                        <td className="tabular-nums">{p.age ?? "—"}</td>
                        <td className="hidden sm:table-cell">{p.sex ?? "—"}</td>
                        <td>
                          <span className="flex flex-wrap gap-1">
                            {p.conditions?.length ? p.conditions.map((c: string) => <span key={c} className="badge badge-info">{c}</span>)
                              : <span className="text-neuro-muted">None recorded</span>}
                          </span>
                        </td>
                        <td className="text-right"><Link href={hrefFor(p.id)} className="link text-xs" aria-label={`Open ${p.full_name}`}>Open</Link></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
        </section>
        {!(role === "patient" && !!patients?.length) && <NewPatient diseases={diseases} onCreated={load} />}
      </div>
    </>
  );
}

export default function PatientsPage() {
  return <Suspense fallback={<Loading />}><Directory /></Suspense>;
}

"use client";

// What a caregiver sees: only what the patient chose to share. Read only.

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, clearSession, loadSession, signOutEverywhereHere } from "@/lib/api";
import { parseApiError, friendlyMessage } from "@/lib/errors";

export default function CaregiverPage() {
  const router = useRouter();
  const [links, setLinks] = useState<any[]>([]);
  const [views, setViews] = useState<Record<string, any>>({});
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function load() {
    const mine: any[] = await api.myCaregiverLinks();
    setLinks(mine);
    const loaded = await Promise.all(mine.map((l) => api.caregiverView(l.patient_id).catch(() => null)));
    setViews(Object.fromEntries(mine.map((l, i) => [l.id, loaded[i]])));
  }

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

  useEffect(() => {
    if (!loadSession().token) {
      router.push("/login");
      return;
    }
    run(async () => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const field = "input";
  return (
    <div className="max-w-2xl space-y-4 text-sm">
      <div className="flex justify-between items-center">
        <h1>Caregiver view</h1>
        <button className="underline" onClick={async () => { await signOutEverywhereHere(); router.push("/login"); }}>Sign out</button>
      </div>
      <form className="card flex flex-wrap gap-2"
            onSubmit={(e) => { e.preventDefault(); run(async () => { await api.acceptCaregiverCode(code.trim()); setCode(""); }); }}>
        <input required minLength={20} placeholder="Invitation code" aria-label="Invitation code" value={code}
               className={`${field} flex-1`} onChange={(e) => setCode(e.target.value)} />
        <button className="btn btn-primary">Accept invitation</button>
      </form>
      {error && <p role="alert" className="text-neuro-critical">{error}</p>}
      {links.length === 0 && <p className="text-neuro-muted">No one is sharing information with you yet.</p>}
      {links.map((l) => {
        const v = views[l.id];
        return (
          <div key={l.id} className="card space-y-2">
            <h2 className="font-semibold">{v?.patient_name ?? "Patient"}</h2>
            <label className="text-neuro-muted">
              Email me{" "}
              <select aria-label="Notification choice" value={l.notify} className={field}
                      onChange={(e) => run(() => api.setCaregiverNotify(l.id, e.target.value))}>
                <option value="emergency_only">for emergencies only</option>
                <option value="all">for emergencies and caregiver notes</option>
                <option value="off">never</option>
              </select>
            </label>
            <h3 className="font-semibold">Alerts</h3>
            {!v?.alerts?.length && <p className="text-neuro-muted">No alerts.</p>}
            <ul>{v?.alerts?.map((a: any, i: number) => (
              <li key={i}>
                {String(a.created_at ?? "").slice(0, 10)} · {a.severity ? `${a.severity}: ` : ""}
                {a.reason ?? "An alert was raised"} ({a.status})
              </li>
            ))}</ul>
            {v?.alerts?.length > 0 && v.alert_detail !== "full" && (
              <p className="text-neuro-muted">Details are not shared. Ask the patient or their clinician.</p>
            )}
            {v?.medications && (
              <>
                <h3 className="font-semibold">Current medicines</h3>
                <ul>{v.medications.map((m: any, i: number) => <li key={i}>{m.name} {m.schedule}</li>)}</ul>
              </>
            )}
            {v?.readings && (
              <>
                <h3 className="font-semibold">Recent measurements</h3>
                <ul>{v.readings.slice(0, 20).map((r: any, i: number) => (
                  <li key={i}>{String(r.recorded_at).slice(0, 10)} · {r.metric}: {r.value}</li>
                ))}</ul>
              </>
            )}
            {v?.conditions && (
              <>
                <h3 className="font-semibold">Conditions and allergies</h3>
                <p>{v.conditions.map((c: any) => c.preferred_name).join(", ") || "No conditions recorded"}</p>
                <p>Allergies: {v.allergies?.join(", ") || "none recorded"}</p>
              </>
            )}
            <button type="button" className="underline" onClick={() => run(() => api.leaveCaregiverLink(l.id))}>
              Stop being a caregiver
            </button>
          </div>
        );
      })}
    </div>
  );
}

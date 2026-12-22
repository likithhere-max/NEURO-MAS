"use client";

// Who may see what. Only the patient can invite, change or remove a caregiver; emergency contacts can also be kept
// by the treating clinician. The server and the database enforce this, not this screen.

import { useEffect, useState } from "react";
import { api, loadSession } from "@/lib/api";
import { parseApiError, friendlyMessage } from "@/lib/errors";

const LEVELS: Record<string, string> = {
  alerts: "Alerts only",
  monitoring: "Alerts, current medicines and measurements",
  records: "Alerts, medicines, measurements, conditions and allergies",
};

const DETAIL: Record<string, string> = {
  minimal: "Only that there is an alert",
  summary: "Also how serious it is",
  full: "Also the alert text (may include health details)",
};

export function CaregiverManager({ patientId }: { patientId: string }) {
  const [role, setRole] = useState<string | null>(null);
  const [links, setLinks] = useState<any[]>([]);
  const [contacts, setContacts] = useState<any[]>([]);
  const [email, setEmail] = useState("");
  const [relationship, setRelationship] = useState("");
  const [permission, setPermission] = useState("alerts");
  const [consent, setConsent] = useState(false);
  const [code, setCode] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [error, setError] = useState<string | null>(null);

  const [failed, setFailed] = useState(false);
  const load = () => {
    setFailed(false);
    api.listCaregivers(patientId).then(setLinks).catch(() => setFailed(true));
    api.listEmergencyContacts(patientId).then(setContacts).catch(() => setFailed(true));
  };
  useEffect(() => {
    setRole(loadSession().role);
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [patientId]);

  async function run(action: () => Promise<unknown>) {
    setError(null);
    try {
      await action();
      load();
    } catch (err: any) {
      const { detail } = parseApiError(err?.message ?? "");
      setError(detail ?? friendlyMessage(err?.message ?? ""));
    }
  }

  const field = "input max-w-full";       // the long access-level options used to widen the page on a phone
  const isPatient = role === "patient";
  return (
    <div className="card text-sm space-y-3">
      <h2 className="font-semibold">Caregivers</h2>
      {failed && (
        <p role="alert" className="notice notice-critical">
          Caregivers and contacts could not be loaded. Someone may still have access.{" "}
          <button type="button" className="underline" onClick={load}>Try again</button>
        </p>
      )}
      {!failed && links.length === 0 && <p className="text-neuro-muted">Nobody has been invited.</p>}
      <ul className="space-y-2">
        {links.map((l) => (
          <li key={l.id} className="flex flex-wrap items-center gap-2">
            <span>{l.caregiver_name || l.invite_email}</span>
            <span className="text-neuro-muted">{l.relationship} · {l.status}</span>
            {isPatient && l.status !== "revoked" && (
              <>
                <select aria-label={`Access level for ${l.invite_email}`} value={l.permission} className={field}
                        onChange={(e) => run(() => api.updateCaregiver(patientId, l.id, { permission: e.target.value }))}>
                  {Object.entries(LEVELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
                <select aria-label={`Alert detail for ${l.invite_email}`} value={l.alert_detail ?? "minimal"}
                        className={field}
                        onChange={(e) => run(() => api.updateCaregiver(patientId, l.id, { alert_detail: e.target.value }))}>
                  {Object.entries(DETAIL)
                    .filter(([k]) => k !== "full" || l.permission === "records")
                    .map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
                <button type="button" className="underline"
                        onClick={() => run(() => api.revokeCaregiver(patientId, l.id))}>Remove access</button>
              </>
            )}
          </li>
        ))}
      </ul>
      {isPatient ? (
        <form className="space-y-2"
              onSubmit={(e) => {
                e.preventDefault();
                run(async () => {
                  const made = await api.inviteCaregiver(patientId, { email, relationship, permission, consent });
                  setCode(made.code); setEmail(""); setRelationship(""); setConsent(false);
                });
              }}>
          <div className="flex flex-wrap gap-2">
            <input required type="email" placeholder="Caregiver's email" aria-label="Caregiver's email" value={email}
                   className={field} onChange={(e) => setEmail(e.target.value)} />
            <input placeholder="Relationship (e.g. son)" aria-label="Relationship" value={relationship}
                   className={field} onChange={(e) => setRelationship(e.target.value)} />
            <select aria-label="Access level" value={permission} className={field}
                    onChange={(e) => setPermission(e.target.value)}>
              {Object.entries(LEVELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
          <label className="flex gap-2 items-start">
            <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            <span>I agree to share this level of my health information with this person. I can remove it any time.</span>
          </label>
          <button disabled={!consent} className="btn btn-primary">
            Create invitation
          </button>
        </form>
      ) : (
        <p className="text-neuro-muted">Only the patient can invite or change caregivers.</p>
      )}
      {code && (
        <p role="status">
          Give this code to your caregiver yourself. It is shown once and works for 7 days:{" "}
          <code className="break-all">{code}</code>
        </p>
      )}

      <h3 className="font-semibold pt-2">Emergency contacts</h3>
      <p className="text-neuro-muted">These are for people to phone. This app does not call or text them.</p>
      <ul>
        {contacts.map((c) => (
          <li key={c.id} className="flex flex-wrap gap-2">
            <span>{c.name}</span>
            <span className="text-neuro-muted">{c.relationship} {c.phone}</span>
            <button type="button" className="underline"
                    onClick={() => run(() => api.deleteEmergencyContact(patientId, c.id))}>Delete</button>
          </li>
        ))}
      </ul>
      <form className="flex flex-wrap gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                await api.addEmergencyContact(patientId, { name, phone, relationship: "" });
                setName(""); setPhone("");
              });
            }}>
        <input required placeholder="Name" aria-label="Contact name" value={name} className={field}
               onChange={(e) => setName(e.target.value)} />
        <input required placeholder="Phone number" aria-label="Contact phone" value={phone} className={field}
               onChange={(e) => setPhone(e.target.value)} />
        <button className="btn btn-primary">Add contact</button>
      </form>
      {error && <p role="alert" className="text-neuro-critical">{error}</p>}
    </div>
  );
}

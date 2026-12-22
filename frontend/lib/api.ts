import { EXPIRED_NOTE } from "./expiry";
// Thin fetch wrapper for the NEURO-MAS FastAPI backend. Auth token lives in
// memory + localStorage is deliberately NOT used here (Claude artifact/browser
// storage rules aside, a real clinical frontend should use httpOnly cookies or
// a proper session -- localStorage token storage is a prototype convenience,
// flagged in docs/SIMULATED_VS_REAL.md).
export const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000/api/v1";

let inMemoryToken: string | null = null;
let inMemoryRole: string | null = null;

export function setSession(token: string, role: string) {
  inMemoryToken = token;
  inMemoryRole = role;
  if (typeof window !== "undefined") {
    sessionStorage.setItem("neuromas_token", token);
    sessionStorage.setItem("neuromas_role", role);
  }
}

export function loadSession() {
  if (typeof window !== "undefined") {
    inMemoryToken = sessionStorage.getItem("neuromas_token");
    inMemoryRole = sessionStorage.getItem("neuromas_role");
  }
  return { token: inMemoryToken, role: inMemoryRole };
}

/** Sign out: ask the server to end this sign-in (best effort), then always forget the token in this browser. */
export async function signOutEverywhereHere() {
  try { if (loadSession().token) await api.logout(); } catch { /* the browser session is cleared regardless */ }
  clearSession();
}

export function clearSession() {
  inMemoryToken = null;
  inMemoryRole = null;
  if (typeof window !== "undefined") {
    sessionStorage.removeItem("neuromas_token");
    sessionStorage.removeItem("neuromas_role");
  }
}

/** Fired when the server rejects the signed-in session, so the app can send the person back to sign in. */
export const SESSION_EXPIRED = "neuromas:session-expired";
/** Fired after an alert is acknowledged, so the count in the header does not stay out of date. */
export const ALERTS_CHANGED = "neuromas:alerts-changed";

function checkExpired(status: number, path: string, token: string | null) {
  // /auth/* answers 401 for a wrong password or an old reset link; those are not an expired session.
  if (status !== 401 || !token || path.startsWith("/auth/") || typeof window === "undefined") return;
  clearSession();
  window.sessionStorage.setItem(EXPIRED_NOTE, "1");
  window.dispatchEvent(new Event(SESSION_EXPIRED));
}

async function request(path: string, options: RequestInit = {}) {
  const { token } = loadSession();
  const headers: Record<string, string> = {
    ...(options.body ? { "Content-Type": "application/json" } : {}),
    // Lets requests through ngrok's free-tier browser-warning interstitial
    // (harmless no-op against any other host, e.g. Render/Railway).
    "ngrok-skip-browser-warning": "true",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token && !headers["Authorization"]) headers["Authorization"] = `Bearer ${token}`;
  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!res.ok) {
    checkExpired(res.status, path, token);
    const text = await res.text();
    throw new Error(`${res.status} ${res.statusText}: ${text}`);
  }
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res.text();
}

/** POST that returns Server-Sent Events. Calls onStep for progress and resolves with the final result. */
export async function streamRequest(path: string, payload: unknown, onStep: (step: any) => void): Promise<any> {
  const { token } = loadSession();
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "ngrok-skip-browser-warning": "true", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify(payload),
  });
  if (!res.ok) checkExpired(res.status, path, token);
  if (!res.ok || !res.body) throw new Error(`${res.status} ${res.statusText}: ${await res.text()}`);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      if (!part.startsWith("data: ")) continue;
      const item = JSON.parse(part.slice(6));
      if (item.event === "result") return item.data;
      if (item.event === "error") throw new Error(`${item.status} Error: ${JSON.stringify({ detail: item.detail })}`);
      onStep(item);
    }
    if (done) throw new Error("The connection closed before the assessment finished. Check History before retrying.");
  }
}

export const api = {
  getClusters: () => request("/cohort/clusters"),
  streamSymptomAssessment: (patientId: string, payload: any, onStep: (step: any) => void) =>
    streamRequest(`/workflows/symptom-assessment/${patientId}/stream`, payload, onStep),
  register: (email: string, password: string, full_name: string, role: string, invite_code?: string, fictional_data_confirmed?: boolean) =>
    request("/auth/signup", { method: "POST", body: JSON.stringify({ email, password, full_name, role, ...(invite_code ? { invite_code } : {}), ...(fictional_data_confirmed ? { fictional_data_confirmed } : {}) }) }),
  // Ends this sign-in on the server too. Callers clear the browser session whatever the answer is.
  logout: () => request("/auth/logout", { method: "POST" }),
  forgotPassword: (email: string) => request("/auth/forgot-password", { method: "POST", body: JSON.stringify({ email }) }),
  changePassword: (current_password: string, new_password: string) =>
    request("/auth/change-password", { method: "POST", body: JSON.stringify({ current_password, new_password }) }),
  // The token comes from the e-mailed link, not from a signed-in session.
  resetPassword: (token: string, new_password: string) =>
    request("/auth/reset-password", { method: "POST", body: JSON.stringify({ new_password }), headers: { Authorization: `Bearer ${token}` } }),
  getModelHealth: () => request("/model-health"),
  getModelRegistry: () => request("/model-registry"),
  getResearchSignal: (patientId: string) => request(`/patients/${patientId}/research-signal`),
  runSandbox: (task: string, payload: { example?: number; text?: string }) =>
    request(`/research-sandbox/${task}`, { method: "POST", body: JSON.stringify(payload) }),
  runResearchModel: (id: string, modality: string, payload: { features?: Record<string, number>; gait_series_text?: string }) =>
    request(`/patients/${id}/research-models/${modality}`, { method: "POST", body: JSON.stringify(payload) }),
  login: (email: string, password: string) =>
    request("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),
  listPatients: () => request("/patients"),
  // Alerts across every patient the signed-in user may see (row-level security decides which).
  listAlerts: (status?: "open" | "acknowledged") => request(`/alerts${status ? `?status_filter=${status}` : ""}`),
  analyzeMotion: (id: string, kind: "tremor" | "gait", payload: any) =>
    request(`/patients/${id}/signals/${kind}`, { method: "POST", body: JSON.stringify(payload) }),
  analyzeSpiral: (id: string, payload: any) => request(`/patients/${id}/spiral`, { method: "POST", body: JSON.stringify(payload) }),
  analyzeVoice: (id: string, wav: Blob, save: boolean) =>
    request(`/patients/${id}/voice?save=${save}`, { method: "POST", body: wav, headers: { "Content-Type": "audio/wav" } }),
  getMonitoring: (id: string) => request(`/patients/${id}/monitoring`),
  getMedicationResponse: (id: string, metric: string, start: string) =>
    request(`/patients/${id}/medication-response?metric=${encodeURIComponent(metric)}&start_date=${start}`),
  // Medical report upload (backend/app/api/routes/reports.py). The file is the raw request body.
  extractReport: (id: string, file: Blob) =>
    request(`/patients/${id}/reports/extract`, { method: "POST", body: file, headers: { "Content-Type": "application/octet-stream" } }),
  saveReport: (id: string, payload: any) => request(`/patients/${id}/reports`, { method: "POST", body: JSON.stringify(payload) }),
  listReports: (id: string) => request(`/patients/${id}/reports`),
  getPatient: (id: string) => request(`/patients/${id}`),
  createPatient: (payload: any) => request("/patients", { method: "POST", body: JSON.stringify(payload) }),
  addObservations: (id: string, payload: any) => request(`/patients/${id}/observations`, { method: "POST", body: JSON.stringify(payload) }),
  listCaregivers: (id: string) => request(`/patients/${id}/caregivers`),
  inviteCaregiver: (id: string, payload: { email: string; relationship: string; permission: string; consent: boolean }) =>
    request(`/patients/${id}/caregivers`, { method: "POST", body: JSON.stringify(payload) }),
  updateCaregiver: (id: string, linkId: string, payload: { permission?: string; alert_detail?: string; is_emergency_contact?: boolean }) =>
    request(`/patients/${id}/caregivers/${linkId}`, { method: "PATCH", body: JSON.stringify(payload) }),
  revokeCaregiver: (id: string, linkId: string) => request(`/patients/${id}/caregivers/${linkId}`, { method: "DELETE" }),
  listEmergencyContacts: (id: string) => request(`/patients/${id}/emergency-contacts`),
  addEmergencyContact: (id: string, payload: { name: string; phone: string; relationship: string }) =>
    request(`/patients/${id}/emergency-contacts`, { method: "POST", body: JSON.stringify(payload) }),
  deleteEmergencyContact: (id: string, contactId: string) =>
    request(`/patients/${id}/emergency-contacts/${contactId}`, { method: "DELETE" }),
  acceptCaregiverCode: (code: string) => request(`/caregiver/accept`, { method: "POST", body: JSON.stringify({ code }) }),
  myCaregiverLinks: () => request(`/caregiver/links`),
  setCaregiverNotify: (linkId: string, notify: string) =>
    request(`/caregiver/links/${linkId}`, { method: "PATCH", body: JSON.stringify({ notify }) }),
  leaveCaregiverLink: (linkId: string) => request(`/caregiver/links/${linkId}`, { method: "DELETE" }),
  caregiverView: (patientId: string) => request(`/caregiver/patients/${patientId}`),
  listMedications: (id: string) => request(`/patients/${id}/medications`),
  changeMedication: (id: string, medicationId: string, payload: { started_on?: string; stopped_on?: string }) =>
    request(`/patients/${id}/medications/${medicationId}`, { method: "PATCH", body: JSON.stringify(payload) }),
  addMedication: (id: string, payload: any) => request(`/patients/${id}/medications`, { method: "POST", body: JSON.stringify(payload) }),
  getTimeline: (id: string) => request(`/patients/${id}/timeline`),
  getRisk: (id: string) => request(`/patients/${id}/risk`),
  getPatientAlerts: (id: string) => request(`/patients/${id}/alerts`),
  getExplanations: (id: string, workflowId: string) => request(`/patients/${id}/explanations?workflow_id=${workflowId}`),
  triggerWorkflow: (patientId: string, payload: any) =>
    request(`/workflows/neurological-assessment/${patientId}`, { method: "POST", body: JSON.stringify(payload) }),
  getWorkflow: (id: string) => request(`/workflows/${id}`),
  searchKnowledge: (query: string) => request("/knowledge/search", { method: "POST", body: JSON.stringify({ query, top_k: 5 }) }),
  listDiseases: () => request("/knowledge/diseases"),
  getDisease: (diseaseId: string) => request(`/knowledge/diseases/${diseaseId}`),
  acknowledgeAlert: async (id: string) => {
    const out = await request(`/alerts/${id}/acknowledge`, { method: "POST", body: JSON.stringify({}) });
    window.dispatchEvent(new Event(ALERTS_CHANGED));
    return out;
  },
  approveAction: (id: string) => request(`/alerts/actions/${id}/approve`, { method: "POST" }),
  listPendingActions: () => request("/alerts/actions/pending"),
  listAllergies: (id: string) => request(`/patients/${id}/allergies`),
  addAllergy: (id: string, substance: string) =>
    request(`/patients/${id}/allergies`, { method: "POST", body: JSON.stringify({ substance }) }),
  getAiConsent: (id: string) => request(`/patients/${id}/ai-consent`),
  setAiConsent: (id: string, choice: { granted: boolean; text_version?: string; patient_agreed_in_person?: boolean }) =>
    request(`/patients/${id}/ai-consent`, { method: "PUT", body: JSON.stringify(choice) }),
  exportRecord: (id: string) => request(`/patients/${id}/export`),
  agentsStatus: () => request("/agents/status"),
  addCondition: (patientId: string, payload: any) =>
    request(`/patients/${patientId}/conditions`, { method: "POST", body: JSON.stringify(payload) }),
  // Real natural-language symptom assessment (2-day review sprint feature).
  triggerSymptomAssessment: (patientId: string, payload: any) =>
    request(`/workflows/symptom-assessment/${patientId}`, { method: "POST", body: JSON.stringify(payload) }),
  getSymptomAssessmentHistory: (patientId: string) =>
    request(`/workflows/symptom-assessment/${patientId}/history`),
  // Context-aware AI Assistant chat (2-day review sprint feature).
  getChatHistory: (patientId: string) => request(`/patients/${patientId}/chat/history`),
  sendChat: (patientId: string, message: string) =>
    request(`/patients/${patientId}/chat`, { method: "POST", body: JSON.stringify({ message }) }),
  // ML Lab: standalone Phase-3 demonstration models (backend/app/api/routes/ml_demo.py).
  // Deliberately NOT patient-scoped -- these never read/write patient data, matching the
  // backend's own two-track decoupling design.
  mlClassifierInfo: () => request("/demo/parkinsons-classifier/info"),
  mlClassify: (payload: Record<string, number>) =>
    request("/demo/parkinsons-classifier", { method: "POST", body: JSON.stringify(payload) }),
  mlRiskClassifierInfo: () => request("/demo/parkinsons-risk-classifier/info"),
  mlRiskClassify: (payload: Record<string, number>) =>
    request("/demo/parkinsons-risk-classifier", { method: "POST", body: JSON.stringify(payload) }),
  // Longitudinal / personal-baseline tracking (feeds longitudinal_agent's real
  // baseline-comparison + own-history anomaly detection -- see backend/app/services/repository.py).
  addMetricReading: (patientId: string, payload: { metric: string; value: number; recorded_at?: string }) =>
    request(`/patients/${patientId}/metric-readings`, { method: "POST", body: JSON.stringify(payload) }),
  addLongitudinalMetric: (
    patientId: string,
    payload: { metric: string; baseline_value?: number; current_value?: number; window?: string }
  ) => request(`/patients/${patientId}/longitudinal-metrics`, { method: "POST", body: JSON.stringify(payload) }),
};
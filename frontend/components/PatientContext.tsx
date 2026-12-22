"use client";

// Shared "patient state" for the frontend (2-day review sprint rebuild).
//
// This is the UI-side analogue of the backend's shared blackboard
// (app/schemas/patient_state.py PatientState): every tab under
// /patient/[id]/* reads from and writes through THIS one context instead of
// independently re-fetching and re-deriving the same data, so "symptoms
// entered -> risk changes -> chat knows -> dashboard knows" is one real
// data flow, not several disconnected screens hitting the API separately.

import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";

type Ctx = {
  patientId: string;
  patient: any;
  loadingPatient: boolean;
  assessments: any[];
  latestAssessment: any | null;
  latestWorkflow: any | null;
  loadingWorkflow: boolean;
  alerts: any[];
  timeline: any[];
  chatHistory: any[];
  chatLoading: boolean;
  patientError: string | null;
  assessmentError: string | null;
  sideError: string | null;
  chatError: string | null;
  runAssessment: (payload: any, onStep?: (step: any) => void) => Promise<any>;
  sendChatMessage: (message: string) => Promise<void>;
  refreshAll: () => Promise<void>;
};

const PatientCtx = createContext<Ctx | null>(null);

// /workflows/{id} (GET) returns agent_events as a LIST; the trigger
// endpoints (/workflows/neurological-assessment/{id},
// /workflows/symptom-assessment/{id}) return agent_results as a DICT keyed
// by agent name. Every tab component expects the dict shape (that's what
// the pre-existing AgentActivityPanel/ConsensusPanel/etc. already consume),
// so this normalizes the GET shape to match rather than teaching every
// consumer both shapes.
export function normalizeWorkflowFromGet(wf: any) {
  const agent_results: Record<string, any> = {};
  for (const e of wf.agent_events || []) {
    agent_results[e.agent_name] = { ...e.result, agent_name: e.agent_name, status: e.status, confidence: e.confidence };
  }
  return {
    workflow_id: wf.workflow_id,
    patient_id: wf.patient_id,
    status: wf.status,
    is_emergency: wf.is_emergency,
    trigger_reason: wf.trigger_reason,
    started_at: wf.started_at,
    completed_at: wf.completed_at,
    consensus: wf.consensus,
    degraded: wf.degraded,
    failed_agents: wf.failed_agents,
    timed_out_agents: wf.timed_out_agents,
    deadline_exceeded: wf.deadline_exceeded,
    // Without these two, the AI review, the final explanation and the risk category vanished when the page was reloaded.
    verification: wf.verification,
    risk: wf.risk,
    agent_results,
    proposed_actions: wf.actions || [],
    audit_trail: wf.audit_trail || [],
  };
}

export function PatientProvider({ patientId, children }: { patientId: string; children: React.ReactNode }) {
  const [patient, setPatient] = useState<any>(null);
  const [loadingPatient, setLoadingPatient] = useState(true);
  const [assessments, setAssessments] = useState<any[]>([]);
  const [latestAssessment, setLatestAssessment] = useState<any | null>(null);
  const [latestWorkflow, setLatestWorkflow] = useState<any | null>(null);
  const [loadingWorkflow, setLoadingWorkflow] = useState(true);
  const [alerts, setAlerts] = useState<any[]>([]);
  const [timeline, setTimeline] = useState<any[]>([]);
  const [chatHistory, setChatHistory] = useState<any[]>([]);
  const [chatLoading, setChatLoading] = useState(false);
  const [patientError, setPatientError] = useState<string | null>(null);
  const [assessmentError, setAssessmentError] = useState<string | null>(null);
  const [sideError, setSideError] = useState<string | null>(null);
  const [chatError, setChatError] = useState<string | null>(null);

  const loadCore = useCallback(async () => {
    setLoadingPatient(true);
    setPatientError(null);
    try {
      setPatient(await api.getPatient(patientId));
    } catch (e: any) {
      setPatientError(friendlyMessage(e.message));
    } finally {
      setLoadingPatient(false);
    }
  }, [patientId]);

  const loadAssessments = useCallback(async () => {
    setLoadingWorkflow(true);
    setAssessmentError(null);
    try {
      const history = await api.getSymptomAssessmentHistory(patientId);
      setAssessments(history || []);
      const newest = (history || [])[0] || null;
      setLatestAssessment(newest);
      if (newest?.workflow_id) {
        const wf = await api.getWorkflow(newest.workflow_id);
        setLatestWorkflow(normalizeWorkflowFromGet(wf));
      } else {
        setLatestWorkflow(null);
      }
    } catch (e: any) {
      setAssessmentError(friendlyMessage(e.message));
    } finally {
      setLoadingWorkflow(false);
    }
  }, [patientId]);

  const loadSideData = useCallback(async () => {
    setSideError(null);
    try {
      const [t, a] = await Promise.all([api.getTimeline(patientId), api.getPatientAlerts(patientId)]);
      setTimeline(t);
      setAlerts(a);
    } catch (e: any) {
      // The tabs still work without these, but the screen must not claim there are no alerts.
      setSideError(friendlyMessage(e.message));
    }
  }, [patientId]);

  const loadChat = useCallback(async () => {
    setChatError(null);
    try {
      setChatHistory((await api.getChatHistory(patientId)) || []);
    } catch (e: any) {
      setChatError(friendlyMessage(e.message));
    }
  }, [patientId]);

  const refreshAll = useCallback(async () => {
    await Promise.all([loadCore(), loadAssessments(), loadSideData(), loadChat()]);
  }, [loadCore, loadAssessments, loadSideData, loadChat]);

  useEffect(() => {
    refreshAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [patientId]);

  async function runAssessment(payload: any, onStep: (step: any) => void = () => {}) {
    const result = await api.streamSymptomAssessment(patientId, payload, onStep);
    const assessmentRecord = result.assessment || {
      id: undefined,
      patient_id: patientId,
      workflow_id: result.workflow?.workflow_id,
      free_text: payload.free_text,
      extracted_json: result.extracted,
      created_at: new Date().toISOString(),
    };
    setLatestAssessment(assessmentRecord);
    setLatestWorkflow(result.workflow);
    // Its own new entry on top. The server's list (number, risk, follow-up) replaces this as soon as it is read again.
    setAssessments((prev) => [{ ...assessmentRecord, risk: result.workflow?.risk, is_emergency: result.workflow?.is_emergency,
      number: prev.length + 1, follow_up: prev.length > 0 }, ...prev]);
    api.getSymptomAssessmentHistory(patientId)
      .then((rows: any) => { if (Array.isArray(rows) && rows.length) { setAssessments(rows); } })
      .catch(() => {});               // the new entry above stays; a reload reads the list again
    await loadSideData();
    return result;
  }

  async function sendChatMessage(message: string) {
    setChatLoading(true);
    setChatHistory((prev) => [...prev, { role: "user", content: message, created_at: new Date().toISOString() }]);
    try {
      const result = await api.sendChat(patientId, message);
      setChatHistory((prev) => [...prev, { role: "assistant", content: result.answer, created_at: new Date().toISOString(), is_emergency: !!result.is_emergency, answer_source: result.answer_source, citations: result.citations ?? [] } as any]);
    } catch (e: any) {
      setChatHistory((prev) => [
        ...prev,
        { role: "assistant", content: `The assistant did not answer. ${friendlyMessage(e.message)}`, created_at: new Date().toISOString(), failed: true } as any,
      ]);
    } finally {
      setChatLoading(false);
    }
  }

  return (
    <PatientCtx.Provider
      value={{
        patientId,
        patient,
        loadingPatient,
        assessments,
        latestAssessment,
        latestWorkflow,
        loadingWorkflow,
        alerts,
        timeline,
        chatHistory,
        chatLoading,
        patientError,
        assessmentError,
        sideError,
        chatError,
        runAssessment,
        sendChatMessage,
        refreshAll,
      }}
    >
      {children}
    </PatientCtx.Provider>
  );
}

export function usePatient() {
  const ctx = useContext(PatientCtx);
  if (!ctx) throw new Error("usePatient must be used within a PatientProvider (app/patient/[id]/layout.tsx)");
  return ctx;
}

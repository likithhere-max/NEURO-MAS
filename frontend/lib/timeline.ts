// Turns one stored audit event into words. Pure (unit-tested in tests/timeline.test.ts). Rules: say only what the event
// records, never turn a machine suggestion into a finding, and never drop an event because its type is unfamiliar.

import { actionStatusLabel } from "./labels";

export type TimelineEvent = { timestamp?: string | null; event: string; detail?: any };
export type Described = { title: string; lines: string[]; tone: "info" | "warn" | "critical" };

const words = (v: unknown) => String(v ?? "").replaceAll("_", " ");
const agent = (v: unknown) => words(v).replace(/ agent$/, "") || "unnamed step";
const list = (v: unknown): string[] => (Array.isArray(v) ? v.map(words) : []);

export function describeEvent({ event, detail }: TimelineEvent): Described {
  const d = detail && typeof detail === "object" ? detail : {};
  const out = (title: string, lines: (string | false | undefined)[] = [], tone: Described["tone"] = "info"): Described =>
    ({ title, lines: lines.filter(Boolean) as string[], tone });

  switch (event) {
    case "workflow_started":
      return out("Assessment started", [d.trigger_reason && `Reason: ${words(d.trigger_reason)}`]);
    case "emergency_prescan":
      if (d.error) return out("Emergency check could not run", ["Treated as an emergency until a person has looked."], "critical");
      return d.is_emergency
        ? out("Emergency warning signs found by the first check", [list(d.matched).join(", ")], "critical")
        : out("First emergency check: no listed warning phrase found", ["This does not rule out an emergency."]);
    case "emergency_detected":
      return out("Possible emergency flagged", ["A clinician needs to review this."], "critical");
    case "emergency_agent_failed_closed":
      return out("The emergency check failed", ["Treated as an emergency until a person has looked."], "critical");
    case "agent_completed":
      return out(`Step finished: ${agent(d.agent)}`, [d.status && d.status !== "completed" && `Outcome: ${words(d.status)}`],
        d.status === "failed" ? "warn" : "info");
    case "agent_failed":
      return out(`Step failed: ${agent(d.agent)}`, ["Its part of the result is missing."], "warn");
    case "agent_timed_out":
      return out(`Step ran out of time: ${agent(d.agent)}`, ["Its part of the result is missing."], "warn");
    case "ml_inference": {
      const models = Object.entries((d.models ?? {}) as Record<string, any>);
      return out("Research models consulted (not clinically validated)",
        models.map(([name, m]) => `${words(name)}: ${words(m?.status ?? "no status")}${m?.reason ? ` (${words(m.reason)})` : ""}`));
    }
    case "consensus_computed":
      return out("Possibilities compared", [
        d.top_hypothesis ? `Most supported so far: ${words(d.top_hypothesis)} (not a diagnosis)` : "No possibility had enough support.",
        d.disagreement && "The steps disagreed with each other.",
      ]);
    case "data_quality_unknown_fail_closed":
      return out("Data quality could not be judged", ["Handled cautiously."], "warn");
    case "external_processing_summary":
      return out("External AI use", [
        `${d.calls_allowed ?? 0} request(s) sent, ${d.calls_blocked ?? 0} blocked`,
        d.mode && `Privacy mode: ${words(d.mode)}`,
      ]);
    case "action_proposed":
      return out(`Suggested action: ${words(d.action_type)}`, [d.status && `Status: ${actionStatusLabel(d.status)}`]);
    case "emergency_action_proposed":
      return out("Urgent review suggested", [], "critical");
    case "action_approved":
      return out(`Clinician approved: ${words(d.action_type) || "an action"}`, ["Approval is recorded; nothing was sent by this step."]);
    case "alert_acknowledged":
      return out("A clinician marked an alert as seen");
    case "workflow_completed": {
      const missing = [...list(d.failed_agents), ...list(d.timed_out_agents)];
      return out(d.degraded ? "Assessment finished with parts missing" : "Assessment finished",
        [missing.length > 0 && `Missing: ${missing.map(agent).join(", ")}`], d.degraded ? "warn" : "info");
    }
    case "checkpoint_failed":
      return out("An early safety record could not be saved", [], "warn");
    case "ai_consent_changed":
      return out(d.granted ? "Consent for external AI given" : "Consent for external AI withdrawn");
    case "record_exported":
      return out("A copy of the record was downloaded");
    case "caregiver_invited":
      return out("Caregiver invited", [d.permission && `Access: ${words(d.permission)}`]);
    case "caregiver_accepted":
      return out("Caregiver accepted the invitation");
    case "caregiver_changed":
      return out("Caregiver access changed", [d.permission && `Access: ${words(d.permission)}`]);
    case "caregiver_revoked":
      return out("Caregiver access ended");
    case "caregiver_notification":
      return out("Message to a caregiver", [d.state && `Delivery: ${words(d.state)}`], d.state === "failed" ? "warn" : "info");
    case "emergency_contact_insert":
      return out("Emergency contact added");
    case "emergency_contact_update":
      return out("Emergency contact changed");
    case "emergency_contact_delete":
      return out("Emergency contact removed");
    default:
      return out(words(event).replace(/^./, (c) => c.toUpperCase()) || "Recorded event");
  }
}

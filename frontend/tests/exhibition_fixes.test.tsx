// Owner request of 23 Dec 2026: one risk status, no Monitoring or Assessment tab, separate reports, honest AI review.
import fs from "node:fs";
import path from "node:path";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, setSession } from "@/lib/api";
import { reviewState } from "@/lib/review";
import { RISK_LABEL, riskOf } from "@/lib/risk";
import AgentPipeline from "@/components/AgentPipeline";
import NavBar, { PATIENT_SECTIONS } from "@/components/NavBar";
import RiskBadge from "@/components/RiskBadge";
import TabNav, { GROUPS } from "@/components/TabNav";
import VerificationNotice from "@/components/VerificationNotice";
import { normalizeWorkflowFromGet } from "@/components/PatientContext";
import DashboardPage from "@/app/page";
import PatientLayout from "@/app/patient/[id]/layout";
import SummaryPage from "@/app/patient/[id]/page";
import AssessmentPage from "@/app/patient/[id]/assessment/page";
import HistoryPage from "@/app/patient/[id]/history/page";
import SavedPage from "@/app/patient/[id]/history/[workflowId]/page";
import RiskPage from "@/app/patient/[id]/risk/page";
import ChatPage from "@/app/patient/[id]/chat/page";

let pathname = "/patient/p1";
let params: any = { id: "p1" };
const router = { push: vi.fn(), replace: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => pathname, useParams: () => params, useSearchParams: () => new URLSearchParams() }));

const text = () => document.body.textContent ?? "";
const EMERGENCY_LOW = { category: "EMERGENCY", rule_category: "LOW", is_emergency: true, scores: { fall_risk: 0, seizure_risk: 0.1, deterioration_risk: 0 },
  reasons: [], missing: [], contradictions: [], statement: "The emergency rules matched." };
const MEDIUM = { category: "MEDIUM", rule_category: "MEDIUM", is_emergency: false, scores: { fall_risk: 0.25, seizure_risk: 0, deterioration_risk: 0 },
  reasons: [{ level: "MEDIUM", text: "The patient says memory is getting worse.", source: "patient_report" }],
  missing: [{ input: "seizures", text: "Whether there were fits or blackouts" }], contradictions: ["Readings are steady, but the report says worse."], statement: "One warning point." };
const VERIFIED = { outcome: "PASS_WITH_WARNINGS", deterministic_outcome: "PASS", completed: true, ai: { status: "completed", layer_outcome: "PASS_WITH_WARNINGS", findings: [] } };
const row = (n: number, over: any = {}) => ({ id: `s${n}`, workflow_id: `w${n}`, patient_id: "p1", created_at: `2026-12-22T1${n}:00:00Z`, number: n, follow_up: n > 1,
  reported_text: `Report number ${n}`, free_text: `OLD TEXT Update: Report number ${n}`, extracted_json: { symptoms: [{ name: `symptom ${n}` }] }, is_emergency: false, risk: MEDIUM, ...over });
const stored = (n: number, over: any = {}) => ({ workflow_id: `w${n}`, patient_id: "p1", status: "completed", is_emergency: false, started_at: `2026-12-22T1${n}:00:00Z`,
  agent_events: [{ agent_name: "longitudinal_agent", status: "completed", confidence: 1, result: { reasoning_summary: "Compared with the earlier report.", raw_payload: {} } }],
  actions: [], audit_trail: [], verification: VERIFIED, risk: MEDIUM, ...over });

function serve(rows: any[], workflow: any = stored(rows[0]?.number ?? 1, rows[0] ? { risk: rows[0].risk, is_emergency: rows[0].is_emergency } : {})) {
  vi.spyOn(api, "getPatient").mockResolvedValue({ id: "p1", full_name: "Invented Person", age: 68, sex: "female", conditions: [] } as any);
  vi.spyOn(api, "getSymptomAssessmentHistory").mockResolvedValue(rows as any);
  vi.spyOn(api, "getTimeline").mockResolvedValue([] as any);
  vi.spyOn(api, "getPatientAlerts").mockResolvedValue([] as any);
  vi.spyOn(api, "getChatHistory").mockResolvedValue([] as any);
  vi.spyOn(api, "getAiConsent").mockResolvedValue({ ai_active: true } as any);
  return vi.spyOn(api, "getWorkflow").mockResolvedValue(workflow as any);
}
const open = (page: React.ReactNode) => render(<PatientLayout>{page}</PatientLayout>);

beforeEach(() => { pathname = "/patient/p1"; params = { id: "p1" }; sessionStorage.clear(); setSession("t", "clinician"); Element.prototype.scrollIntoView = vi.fn(); });
afterEach(() => { vi.restoreAllMocks(); });

describe("one risk status", () => {
  it.each(["LOW", "MEDIUM", "HIGH", "EMERGENCY", "UNASSESSABLE"] as const)("%s has its own label", (category) => {
    const { container } = render(<RiskBadge risk={{ category }} />);
    expect(screen.getByText(RISK_LABEL[category])).toBeTruthy();
    expect(container.querySelector("[data-risk]")!.getAttribute("data-risk")).toBe(category);
    expect(container.querySelector(".badge-ok") !== null).toBe(category === "LOW");
    expect(text()).not.toMatch(/MODERATE|URGENT/);
  });
  it("an emergency with a low rule score shows EMERGENCY everywhere and LOW nowhere", async () => {
    serve([row(1, { risk: EMERGENCY_LOW, is_emergency: true })]);
    const { unmount } = open(<SummaryPage />);
    await waitFor(() => expect(screen.getAllByText("EMERGENCY").length).toBeGreaterThanOrEqual(3));      // header, summary, saved list
    expect(screen.queryByText("LOW")).toBeNull();
    expect(text()).not.toMatch(/Rule-based risk|Emergency flagged/);
    unmount();
    open(<RiskPage />);
    await screen.findByText(/Rule score, separate from the emergency: low/);
    expect(screen.queryByText("LOW")).toBeNull();
    expect(text()).toContain("score 0.10 of 1");                                                          // the number is not touched
  });
  it("an emergency flag always wins over a contradictory category", () => {
    expect(riskOf({ risk: { category: "LOW", is_emergency: true } }).category).toBe("EMERGENCY");
  });
  it("the risk page gives reasons, what is missing and what does not agree", async () => {
    serve([row(1)]);
    open(<RiskPage />);
    for (const t of ["The patient says memory is getting worse.", "Whether there were fits or blackouts", "Readings are steady, but the report says worse."])
      expect(await screen.findByText(t)).toBeTruthy();
  });
});

describe("menus", () => {
  it("have no Monitoring and no Assessment entry, and nothing links to the removed pages", async () => {
    render(<><NavBar role="clinician" /><NavBar role="patient" /><TabNav patientId="p1" /></>);
    for (const name of [/^monitoring$/i, /^assess(ment)?s?$/i, /^trends$/i, /^motor and voice$/i]) expect(screen.queryByRole("link", { name })).toBeNull();
    const hrefs = [...document.querySelectorAll("a")].map((a) => a.getAttribute("href"));
    expect(hrefs.some((h) => /longitudinal|\/tests/.test(h!))).toBe(false);
    expect(Object.keys(PATIENT_SECTIONS)).not.toContain("monitoring");
    expect(GROUPS.map((g) => g.label)).toEqual(["Overview", "Records", "Results", "Medications", "AI assistant"]);
  });
  it("no screen of the app links to them, and the old addresses redirect instead of being empty", () => {
    const root = path.resolve(__dirname, "../app");
    const files = (fs.readdirSync(root, { recursive: true }) as string[]).filter((f) => f.endsWith(".tsx"));
    for (const f of files) expect(fs.readFileSync(path.join(root, f), "utf8"), f).not.toMatch(/\/longitudinal[`"]|\/tests[`"]/);
    for (const r of ["longitudinal", "tests"]) expect(fs.readFileSync(path.join(root, "patient/[id]", r, "page.tsx"), "utf8")).toContain("redirect(");
  });
  it("the symptom form counts as part of the overview", () => {
    pathname = "/patient/p1/assessment";
    render(<TabNav patientId="p1" />);
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute("aria-current", "true");
  });
  it("the dashboard has no graph and asks for no readings", async () => {
    pathname = "/";
    vi.spyOn(api, "listPatients").mockResolvedValue([{ id: "p1", full_name: "Invented Person" }] as any);
    vi.spyOn(api, "listAlerts").mockResolvedValue([] as any);
    vi.spyOn(api, "listReports").mockResolvedValue([] as any);
    vi.spyOn(api, "getSymptomAssessmentHistory").mockResolvedValue([row(1)] as any);
    const readings = vi.spyOn(api, "getMonitoring").mockResolvedValue({} as any);
    render(<DashboardPage />);
    expect(await screen.findByText("Report number 1")).toBeTruthy();
    expect(text()).not.toMatch(/Longitudinal observations|All trends|baseline/i);
    expect(readings).not.toHaveBeenCalled();
    expect(screen.getByRole("link", { name: /Report new symptoms/ })).toHaveAttribute("href", "/patient/p1/assessment");
  });
});

describe("every report is its own entry", () => {
  it("sends only the new words and only the answered questions", async () => {
    serve([row(1)]);
    const run = vi.spyOn(api, "streamSymptomAssessment").mockResolvedValue({ assessment: { ...row(2), risk: undefined, number: undefined }, extracted: { symptoms: [] },
      workflow: { workflow_id: "w2", is_emergency: false, agent_results: {}, verification: VERIFIED, risk: MEDIUM } } as any);
    pathname = "/patient/p1/assessment";
    open(<AssessmentPage />);
    const box = await screen.findByLabelText("Your symptoms");
    expect(text()).toContain("Each report is saved as its own entry with its own time.");
    expect(text()).not.toMatch(/previously reported|update your assessment/i);
    expect(text()).not.toContain("Report number 1");
    fireEvent.change(box, { target: { value: "  Today I dropped a cup. " } });
    fireEvent.click(within(screen.getByRole("group", { name: "Is it getting worse?" })).getByRole("button", { name: "Yes" }));
    fireEvent.click(within(screen.getByRole("group", { name: "Any shaking?" })).getByRole("button", { name: "No" }));
    fireEvent.click(within(screen.getByRole("group", { name: "Fits, blackouts or seizures?" })).getByRole("button", { name: "Not sure" }));
    fireEvent.click(screen.getByRole("button", { name: "Analyze Symptoms" }));
    await waitFor(() => expect(run).toHaveBeenCalled());
    const payload = run.mock.calls[0][1];
    expect(payload.free_text).toBe("Today I dropped a cup.");
    expect(payload.quick_check).toEqual({ worse: "yes", shaking: "no" });
    expect(await screen.findByText("Assessment complete")).toBeTruthy();
  });
  it("leaves out the quick check when nothing was answered", async () => {
    serve([]);
    const run = vi.spyOn(api, "streamSymptomAssessment").mockRejectedValue(new Error("503"));
    open(<AssessmentPage />);
    fireEvent.change(await screen.findByLabelText("Your symptoms"), { target: { value: "My hand shakes" } });
    fireEvent.click(screen.getByRole("button", { name: "Analyze Symptoms" }));
    await waitFor(() => expect(run).toHaveBeenCalled());
    expect("quick_check" in run.mock.calls[0][1]).toBe(false);
  });
  it("two reports of one day stay two rows, newest first, each with its own words, status and link", async () => {
    serve([row(2, { risk: EMERGENCY_LOW, is_emergency: true }), row(1)]);
    open(<HistoryPage />);
    const items = within(await screen.findByRole("list", { name: "Saved assessments" })).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0].textContent).toContain("Assessment 2");
    expect(items[0].textContent).toContain("Report number 2");
    expect(items[0].textContent).toContain("follow-up");
    expect(items[0].textContent).toContain("EMERGENCY");
    expect(items[1].textContent).toContain("Report number 1");
    expect(items[1].textContent).not.toContain("follow-up");
    expect(items[1].textContent).toContain("MEDIUM");
    expect(text()).not.toContain("OLD TEXT");
    expect(within(items[1]).getByRole("link")).toHaveAttribute("href", "/patient/p1/history/w1");
    expect(screen.getByRole("link", { name: /Report New Symptoms/ })).toHaveAttribute("href", "/patient/p1/assessment");
  });
  it("the overview offers the button before and after the first report", async () => {
    serve([]);
    const { unmount } = open(<SummaryPage />);
    expect(await screen.findByRole("link", { name: /Report New Symptoms/ })).toBeTruthy();
    unmount();
    serve([row(2), row(1)]);
    open(<SummaryPage />);
    expect(await screen.findByRole("list", { name: "Saved assessments" })).toBeTruthy();
    expect(screen.getByRole("link", { name: /Report New Symptoms/ })).toBeTruthy();
  });
  it("opens one old entry with its own words, symptoms, agents and checks", async () => {
    params = { id: "p1", workflowId: "w1" };
    const get = serve([row(2), row(1)]);
    get.mockImplementation(async (id: string) => stored(Number(id.slice(1))) as any);
    open(<SavedPage />);
    expect(await screen.findByText("Report number 1")).toBeTruthy();
    expect(get).toHaveBeenCalledWith("w1");
    expect(text()).toContain("symptom 1");
    expect(text()).not.toContain("symptom 2");
    expect(text()).toContain("Compared with the earlier report.");
    expect(text()).toContain("Completed with warnings");
  });
  it("does not show an assessment of someone else", async () => {
    params = { id: "p1", workflowId: "w1" };
    const get = serve([row(1)]);
    get.mockResolvedValue({ ...stored(1), patient_id: "p2" } as any);
    open(<SavedPage />);
    expect(await screen.findByText(/does not belong to this patient/)).toBeTruthy();
    expect(text()).not.toContain("Compared with the earlier report.");
  });
});

describe("the independent AI review", () => {
  it("is kept when the assessment is read again from the server", () => {
    const w = normalizeWorkflowFromGet({ ...stored(1), deadline_exceeded: true, timed_out_agents: ["knowledge_agent"] });
    expect(w.verification).toEqual(VERIFIED);
    expect(w.risk).toEqual(MEDIUM);
    expect(w.timed_out_agents).toEqual(["knowledge_agent"]);
    expect(w.deadline_exceeded).toBe(true);
  });
  const cases: [any, string][] = [
    [{ status: "completed", layer_outcome: "PASS" }, "Completed"],
    [{ status: "completed", layer_outcome: "PASS_WITH_WARNINGS" }, "Completed with warnings"],
    [{ status: "completed", layer_outcome: "BLOCKED" }, "Blocked"],
    [{ status: "failed_model_error", ran: false }, "Not completed"],
    [{ status: "failed_malformed", ran: true }, "Not completed"],
    [{ status: "skipped_ai_off" }, "Not completed"],
    [undefined, "Not completed"],
  ];
  it.each(cases)("case %#: one of four states, in the notice and in the run", (ai, expected) => {
    expect(reviewState({ ai })).toBe(expected);
    const { container } = render(<><VerificationNotice verification={{ outcome: "PASS", deterministic_outcome: "PASS", ai }} />
      <AgentPipeline steps={[]} running={false} stages={{ ai_review: ai?.status ?? "failed_timeout" }} verification={{ ai }} /></>);
    expect(screen.getAllByText(expected)).toHaveLength(2);
    expect(container.querySelector(".badge-ok") !== null).toBe(expected === "Completed");
    expect(container.querySelector(".notice-warn")).toBeNull();
    expect(text()).not.toContain("did not finish");
  });
});

describe("chat", () => {
  it("offers natural questions, sends what was asked and marks an answer made without AI", async () => {
    serve([row(2), row(1)]);
    const send = vi.spyOn(api, "sendChat").mockResolvedValueOnce({ answer: "They differ in one point.", answer_source: "ai" } as any)
      .mockResolvedValueOnce({ answer: "From the record.", answer_source: "fixed_template" } as any);
    open(<ChatPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Compare my last two assessments" }));
    expect(await screen.findByText("They differ in one point.")).toBeTruthy();
    expect(send).toHaveBeenCalledWith("p1", "Compare my last two assessments");
    expect(text()).not.toContain("without AI");
    fireEvent.change(screen.getByLabelText("Your question"), { target: { value: "Why?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("From the record.")).toBeTruthy();
    expect(text()).toContain("Answered from the record, without AI.");
  });
});

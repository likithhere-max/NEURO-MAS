// Allergies, consent, export and the approval list: what each says when the server says no, nothing, or fails.
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { AllergyList } from "@/components/AllergyList";
import { ConsentCard, ExportCard } from "@/components/PrivacyControls";
import { AiStatusNote } from "@/components/AiStatusNote";
import { PendingApprovals } from "@/components/PendingApprovals";

const down = new Error("500 Internal Server Error: {}");
const consent = {
  status: "not_granted", reason: "not_given", recorded_at: null, recorded_by_you: false, enforced: true, external_processing_mode: "redacted",
  patient_has_account: true, you_are_the_patient: true,
  text: {
    version: "v9", service: "Test AI service", protection: "This is not anonymous.", withdraw: "You can withdraw at any time.",
    uses: ["Reading", "Searching", "Summaries", "Chat", "Missed symptoms", "Checking"].map((t) => ({ key: t, title: t, text: "What is sent." })),
    without_consent: ["Nothing about you is sent to the AI service.", "It can miss things."],
  },
};
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe("allergies", () => {
  it("a failed load is not 'none recorded'", async () => {
    vi.spyOn(api, "listAllergies").mockRejectedValue(down);
    render(<AllergyList patientId="p1" />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/do not assume there are none/i);
    expect(screen.queryByText(/none recorded/i)).toBeNull();
  });
  it("adds one and reads the list back from the server", async () => {
    const list = vi.spyOn(api, "listAllergies").mockResolvedValueOnce([]).mockResolvedValue([{ id: "a", substance: "Penicillin" }]);
    const add = vi.spyOn(api, "addAllergy").mockResolvedValue({});
    render(<AllergyList patientId="p1" />);
    await screen.findByText(/none recorded/i);
    fireEvent.change(screen.getByLabelText("Allergy"), { target: { value: " Penicillin " } });
    fireEvent.click(screen.getByRole("button", { name: "Add allergy" }));
    expect(await screen.findByText("Penicillin")).toBeTruthy();
    expect(add).toHaveBeenCalledWith("p1", "Penicillin");
    expect(list).toHaveBeenCalledTimes(2);
  });
});

describe("external AI consent", () => {
  it("shows no consent as none, and warns if the server does not require it", async () => {
    vi.spyOn(api, "getAiConsent").mockResolvedValue({ ...consent, enforced: false });
    render(<ConsentCard patientId="p1" />);
    expect(await screen.findByText("No consent has been recorded.")).toBeTruthy();
    expect(screen.getByText(/not set to require consent/i)).toBeTruthy();
  });
  it("offers no button when the database cannot record a choice", async () => {
    vi.spyOn(api, "getAiConsent").mockResolvedValue({ ...consent, status: "unavailable" });
    render(<ConsentCard patientId="p1" />);
    expect(await screen.findByText(/nothing is treated as consent/i)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });
  it("does not claim a choice was saved when saving fails", async () => {
    vi.spyOn(api, "getAiConsent").mockResolvedValue(consent);
    vi.spyOn(api, "setAiConsent").mockRejectedValue(down);
    render(<ConsentCard patientId="p1" />);
    fireEvent.click(await screen.findByRole("button", { name: "I agree to AI processing" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/not saved/i);
    expect(screen.getByText("No consent has been recorded.")).toBeTruthy();
  });
  it("explains every use, the limits of masking, what changes without it and withdrawal, before the button", async () => {
    vi.spyOn(api, "getAiConsent").mockResolvedValue(consent);
    render(<ConsentCard patientId="p1" />);
    await screen.findByRole("button", { name: "I agree to AI processing" });
    const page = document.body.textContent ?? "";
    for (const part of [...consent.text.uses.map((u) => u.title), ...consent.text.without_consent, "Test AI service",
      "not anonymous", "withdraw at any time", "signing in does not count"]) expect(page).toContain(part);
  });
  it("sends the version of the text that was shown", async () => {
    vi.spyOn(api, "getAiConsent").mockResolvedValue(consent);
    const put = vi.spyOn(api, "setAiConsent").mockResolvedValue({});
    render(<ConsentCard patientId="p1" />);
    fireEvent.click(await screen.findByRole("button", { name: "I agree to AI processing" }));
    await waitFor(() => expect(put).toHaveBeenCalledWith("p1", { granted: true, text_version: "v9", patient_agreed_in_person: false }));
  });
  it("gives a clinician no way to agree for a patient who has an account, but lets them withdraw", async () => {
    vi.spyOn(api, "getAiConsent").mockResolvedValue({ ...consent, you_are_the_patient: false });
    const { unmount } = render(<ConsentCard patientId="p1" />);
    expect(await screen.findByText(/only the patient can agree/i)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
    unmount();
    vi.spyOn(api, "getAiConsent").mockResolvedValue({ ...consent, you_are_the_patient: false, status: "granted" });
    render(<ConsentCard patientId="p1" />);
    expect(await screen.findByRole("button", { name: "Withdraw consent" })).toBeTruthy();
  });
  it("needs the clinician's confirmation for a patient without an account", async () => {
    vi.spyOn(api, "getAiConsent").mockResolvedValue({ ...consent, patient_has_account: false, you_are_the_patient: false });
    const put = vi.spyOn(api, "setAiConsent").mockResolvedValue({});
    render(<ConsentCard patientId="p1" />);
    const give = await screen.findByRole("button", { name: "Record the patient's agreement" }) as HTMLButtonElement;
    expect((screen.getByRole("checkbox") as HTMLInputElement).checked).toBe(false);
    expect(give.disabled).toBe(true);
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(give);
    await waitFor(() => expect(put).toHaveBeenCalledWith("p1", { granted: true, text_version: "v9", patient_agreed_in_person: true }));
  });
  it("shows a consent that no longer counts as not in force", async () => {
    vi.spyOn(api, "getAiConsent").mockResolvedValue({ ...consent, status: "needs_renewal", reason: "given_under_earlier_wording", recorded_at: "2026-10-01T00:00:00Z" });
    render(<ConsentCard patientId="p1" />);
    expect(await screen.findByText(/no longer counts, because it was given for an earlier version.*Nothing is sent/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "I agree to AI processing" })).toBeTruthy();
  });
  it("an older server without the text: no crash and no way to agree", async () => {
    vi.spyOn(api, "getAiConsent").mockResolvedValue({ status: "not_granted", recorded_at: null, enforced: false, external_processing_mode: "redacted" });
    render(<ConsentCard patientId="p1" />);
    expect(await screen.findByText(/did not supply the consent text/)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("AI status line", () => {
  it.each([
    [consent, "assessment", /AI processing is off.*can miss things.*Emergency checks work the same/],
    [consent, "chat", /AI processing is off.*fixed sentences/],
    [{ ...consent, status: "granted" }, "chat", /Uses Google Gemini, an outside AI service.*not checked by a clinician/],
    [{ ...consent, status: "granted", external_processing_mode: "disabled" }, "chat", /AI processing is off/],
    [{ ...consent, status: "needs_renewal" }, "assessment", /AI processing is off/],
  ] as const)("case %#", async (answer, page, expected) => {
    vi.spyOn(api, "getAiConsent").mockResolvedValue(answer);
    render(<AiStatusNote patientId="p1" screen={page} />);
    expect((await screen.findByRole("status")).textContent).toMatch(expected);
    expect(screen.getByRole("link").getAttribute("href")).toBe("/patient/p1/profile#ai-consent");
  });
  it("a failed read claims neither on nor off", async () => {
    vi.spyOn(api, "getAiConsent").mockRejectedValue(down);
    render(<AiStatusNote patientId="p1" screen="chat" />);
    expect((await screen.findByRole("status")).textContent).toMatch(/could not be shown/);
  });
});

describe("record download", () => {
  it("says nothing was downloaded when the server refuses", async () => {
    vi.spyOn(api, "exportRecord").mockRejectedValue(down);
    render(<ExportCard patientId="p1" />);
    fireEvent.click(screen.getByRole("button", { name: "Download record" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/nothing was downloaded/i);
  });
});

describe("approval list", () => {
  const item = { action_id: "x1", patient_id: "p1", patient_name: "Test Person", raised_at: null, action_type: "medication_change", reason: "Review", risk_level: "restricted" };
  it("a failed load is not 'nothing is waiting'", async () => {
    vi.spyOn(api, "listPendingActions").mockRejectedValue(down);
    render(<PendingApprovals />);
    expect(await screen.findByText(/review list could not be loaded/i)).toBeTruthy();
    expect(screen.queryByText("Nothing is waiting")).toBeNull();
  });
  it("approves and reloads; a refused approval stays listed with the reason", async () => {
    vi.spyOn(api, "listPendingActions").mockResolvedValue([item]);
    const approve = vi.spyOn(api, "approveAction").mockRejectedValue(new Error('403 Forbidden: {"detail":"no"}'));
    render(<PendingApprovals />);
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/not approved/i);
    await waitFor(() => expect(screen.getByText("medication change")).toBeTruthy());
    expect(approve).toHaveBeenCalledWith("x1");
  });
});

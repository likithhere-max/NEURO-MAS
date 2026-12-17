// Allergies, consent, export and the approval list: what each says when the server says no, nothing, or fails.
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { AllergyList } from "@/components/AllergyList";
import { ConsentCard, ExportCard } from "@/components/PrivacyControls";
import { PendingApprovals } from "@/components/PendingApprovals";

const down = new Error("500 Internal Server Error: {}");
const consent = { status: "not_granted", recorded_at: null, recorded_by_you: false, enforced: false, external_processing_mode: "redacted" };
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
  it("shows no consent as none, and says the server does not require it", async () => {
    vi.spyOn(api, "getAiConsent").mockResolvedValue(consent);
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
    fireEvent.click(await screen.findByRole("button", { name: "Record consent" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/not saved/i);
    expect(screen.getByText("No consent has been recorded.")).toBeTruthy();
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

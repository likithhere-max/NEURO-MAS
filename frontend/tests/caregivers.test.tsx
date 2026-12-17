import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { CaregiverManager } from "../components/CaregiverManager";
import { api, setSession } from "../lib/api";

describe("CaregiverManager", () => {
  afterEach(() => { cleanup(); vi.restoreAllMocks(); });

  function stub() {
    vi.spyOn(api, "listCaregivers").mockResolvedValue([]);
    vi.spyOn(api, "listEmergencyContacts").mockResolvedValue([]);
  }

  it("needs the patient's consent before an invitation can be made", async () => {
    stub();
    const invite = vi.spyOn(api, "inviteCaregiver").mockResolvedValue({ code: "the-code" });
    setSession("t", "patient");
    render(<CaregiverManager patientId="p1" />);
    const button = await screen.findByRole("button", { name: "Create invitation" });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Caregiver's email"), { target: { value: "a@b.test" } });
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(button);
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("the-code"));
    expect(invite).toHaveBeenCalledWith("p1", { email: "a@b.test", relationship: "", permission: "alerts", consent: true });
  });

  it("does not offer invitations to a clinician", async () => {
    stub();
    setSession("t", "clinician");
    render(<CaregiverManager patientId="p1" />);
    expect(await screen.findByText(/Only the patient can invite/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create invitation" })).toBeNull();
  });
});

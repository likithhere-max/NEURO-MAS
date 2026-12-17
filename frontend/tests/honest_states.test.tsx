// A failed request must never read as "there is nothing", and a rejected session must not be left on screen.
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, loadSession, SESSION_EXPIRED, setSession } from "@/lib/api";
import { MedicationHistory } from "@/components/MedicationHistory";
import { CaregiverManager } from "@/components/CaregiverManager";
import NavBar from "@/components/NavBar";
import DashboardPage from "@/app/page";
import NotificationsPage from "@/app/notifications/page";
import PatientsPage from "@/app/patients/page";
import { metricLabel, shortNumber } from "@/lib/format";

let pathname = "/";
const router = { push: vi.fn(), replace: vi.fn() };
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => pathname,
  useSearchParams: () => new URLSearchParams("open=monitoring"),
}));

const down = new Error("503 Service Unavailable: {}");
const alert = { id: "a1", patient_id: "p1", severity: "high", reason: "Gait is slower", status: "open", created_at: "2026-12-01T00:00:00Z" };

beforeEach(() => {
  pathname = "/";
  sessionStorage.clear();
  setSession("t", "clinician");
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe("failed loads", () => {
  it("medicines: says they could not be loaded, not that there are none", async () => {
    vi.spyOn(api, "listMedications").mockRejectedValue(down);
    render(<MedicationHistory patientId="p1" />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/do not assume there are no medicines/i);
    expect(screen.queryByText("No medicines recorded.")).toBeNull();
  });

  it("caregivers: does not claim nobody has access", async () => {
    vi.spyOn(api, "listCaregivers").mockRejectedValue(down);
    vi.spyOn(api, "listEmergencyContacts").mockResolvedValue([]);
    render(<CaregiverManager patientId="p1" />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/may still have access/i);
    expect(screen.queryByText("Nobody has been invited.")).toBeNull();
  });

  it("dashboard: unknown alert counts show as unavailable, not zero", async () => {
    vi.spyOn(api, "listPatients").mockResolvedValue([]);
    vi.spyOn(api, "listAlerts").mockRejectedValue(down);
    render(<DashboardPage />);
    expect(await screen.findByText(/Alerts could not be loaded/)).toBeTruthy();
    expect(screen.getAllByText("Unavailable")).toHaveLength(2);
    expect(screen.queryByText("No open alerts")).toBeNull();
    expect(await screen.findByText("No patients yet")).toBeTruthy();
  });
});

describe("expired session", () => {
  it("is cleared and announced on a 401, but not for a wrong password", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 401 })));
    const seen = vi.fn();
    window.addEventListener(SESSION_EXPIRED, seen);
    await expect(api.login("a@b.test", "x")).rejects.toThrow("401");
    expect(seen).not.toHaveBeenCalled();
    expect(loadSession().token).toBe("t");
    await expect(api.listPatients()).rejects.toThrow("401");
    expect(seen).toHaveBeenCalledTimes(1);
    expect(loadSession().token).toBeNull();
    window.removeEventListener(SESSION_EXPIRED, seen);
  });
});

describe("navigation", () => {
  it("asks which patient before opening a patient section", () => {
    render(<NavBar role="clinician" />);
    expect(screen.getByRole("link", { name: "Monitoring" })).toHaveAttribute("href", "/patients?open=monitoring");
  });
  it("stays with the open patient and marks the current section", () => {
    pathname = "/patient/p9/longitudinal";
    render(<NavBar role="clinician" />);
    const link = screen.getByRole("link", { name: "Monitoring" });
    expect(link).toHaveAttribute("href", "/patient/p9/longitudinal");
    expect(link).toHaveAttribute("aria-current", "page");
  });
  it("offers patient groups to clinicians only, matching the server rule", () => {
    render(<NavBar role="patient" />);
    expect(screen.queryByRole("link", { name: "Patient groups" })).toBeNull();
  });
  it("offers a caregiver no clinical pages", () => {
    render(<NavBar role="caregiver" />);
    expect(screen.queryByRole("link", { name: "Patients" })).toBeNull();
    expect(screen.getByRole("link", { name: "Caregiver view" })).toBeTruthy();
  });
});

describe("notifications", () => {
  it("says when an acknowledgement was not saved", async () => {
    vi.spyOn(api, "listAlerts").mockResolvedValue([alert]);
    vi.spyOn(api, "listPatients").mockResolvedValue([{ id: "p1", full_name: "Test Person A" }]);
    vi.spyOn(api, "listPendingActions").mockResolvedValue([]);
    const ack = vi.spyOn(api, "acknowledgeAlert").mockRejectedValue(down);
    render(<NotificationsPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Acknowledge" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/not acknowledged/i);
    expect(ack).toHaveBeenCalledWith("a1");
  });
});

describe("patient directory", () => {
  it("links to the requested section and reports a half-finished creation", async () => {
    vi.spyOn(api, "listPatients").mockResolvedValue([{ id: "p1", full_name: "Test Person A", age: 62, sex: "female", conditions: [] }]);
    vi.spyOn(api, "listDiseases").mockResolvedValue({ diseases: [{ disease_id: "d1", preferred_name: "Essential tremor" }] });
    const create = vi.spyOn(api, "createPatient").mockResolvedValue({ id: "p2" });
    vi.spyOn(api, "addCondition").mockRejectedValue(down);
    render(<PatientsPage />);
    expect(await screen.findByRole("link", { name: "Open Test Person A" })).toHaveAttribute("href", "/patient/p1/longitudinal");
    fireEvent.change(screen.getByLabelText("Full name"), { target: { value: "New Person" } });
    fireEvent.change(screen.getByLabelText("Known condition (optional)"), { target: { value: "d1" } });
    const button = screen.getByRole("button", { name: "Create patient" });
    fireEvent.click(button);
    fireEvent.click(button);
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(/added, but the condition was not saved/));
    expect(create).toHaveBeenCalledTimes(1);
    expect(create).toHaveBeenCalledWith({ full_name: "New Person" }); // no invented age
  });
});

describe("display formatting", () => {
  it("names metrics and trims float noise", () => {
    expect(metricLabel("gait_speed_m_s")).toBe("Gait speed (m/s)");
    expect(metricLabel("handwriting_size_mm")).toBe("handwriting size mm");
    expect(shortNumber(0.9099999999999999)).toBe("0.91");
  });
});

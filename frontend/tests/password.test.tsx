import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { api, push } = vi.hoisted(() => ({
  api: { resetPassword: vi.fn(), changePassword: vi.fn(), getModelHealth: vi.fn(), getModelRegistry: vi.fn(), listPatients: vi.fn() },
  push: vi.fn(),
}));
vi.mock("@/lib/api", () => ({ api, clearSession: vi.fn(), loadSession: () => ({ token: "t", role: "clinician" }) }));
vi.mock("next/navigation", () => {
  const router = { push };
  return { useRouter: () => router };
});

import ResetPasswordPage from "../app/reset-password/page";
import AccountPage from "../app/account/page";
import ModelsPage from "../app/models/page";

const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

beforeEach(() => vi.clearAllMocks());

describe("password screens", () => {
  it("uses the token from the e-mail link and removes it from the address", async () => {
    window.history.replaceState(null, "", "/reset-password#access_token=abc&type=recovery");
    api.resetPassword.mockResolvedValue({});
    render(<ResetPasswordPage />);
    expect(window.location.hash).toBe("");
    type("New password", "a-long-password-1");
    type("Repeat new password", "a-long-password-1");
    fireEvent.click(screen.getByRole("button", { name: "Set new password" }));
    await waitFor(() => expect(api.resetPassword).toHaveBeenCalledWith("abc", "a-long-password-1"));
    expect(await screen.findByRole("status")).toHaveTextContent("Password changed");
  });

  it("does nothing without a link", async () => {
    window.history.replaceState(null, "", "/reset-password");
    render(<ResetPasswordPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("only works from the link");
  });

  it("stops mismatched passwords before calling the server", () => {
    render(<AccountPage />);
    type("Current password", "old-password");
    type("New password", "a-long-password-1");
    type("Repeat new password", "a-long-password-2");
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(screen.getByRole("alert")).toHaveTextContent("do not match");
    expect(api.changePassword).not.toHaveBeenCalled();
  });
});

describe("model status screen", () => {
  it("shows a missing model as unavailable and offers nothing to run", async () => {
    api.listPatients.mockResolvedValue([]);
    api.getModelRegistry.mockResolvedValue({ synthetic_research_enabled: false, models: [], neural_comparison: null });
    api.getModelHealth.mockResolvedValue({
      models: [{ model: "risk", configured: false, usable: false, reason: "not_configured" }],
      research_models: [{ modality: "app-gait", available: false, reason: "no_model_installed" }],
    });
    render(<ModelsPage />);
    expect(await screen.findByText("Research: app-gait")).toBeInTheDocument();
    expect(screen.getAllByText("Unavailable")).toHaveLength(2);
    expect(screen.getByText(/nothing to run/)).toBeInTheDocument();
  });
});

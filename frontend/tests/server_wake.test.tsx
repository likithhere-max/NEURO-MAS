import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ServerWake } from "@/components/ServerWake";

afterEach(() => { vi.unstubAllGlobals(); });
const ok = { ok: true } as Response;

describe("server start notice", () => {
  it("says nothing when the server answers at once, and asks the health address", async () => {
    const f = vi.fn().mockResolvedValue(ok);
    vi.stubGlobal("fetch", f);
    const { container } = render(<ServerWake quietMs={30} />);
    await new Promise((r) => setTimeout(r, 80));
    expect(container.textContent).toBe("");
    expect(f.mock.calls[0][0]).toMatch(/^https?:\/\/[^/]+\/health$/);
  });
  it("says it is starting, keeps trying after failures, then says it is ready", async () => {
    const f = vi.fn().mockRejectedValueOnce(new Error("x")).mockResolvedValueOnce({ ok: false } as Response).mockResolvedValue(ok);
    vi.stubGlobal("fetch", f);
    render(<ServerWake quietMs={5} retryMs={40} />);
    expect(await screen.findByText(/server is starting/i)).toBeTruthy();
    expect(await screen.findByText(/server is ready/i)).toBeTruthy();
    expect(f).toHaveBeenCalledTimes(3);
  });
  it("gives up with an alert, never claiming to be ready", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("x")));
    render(<ServerWake quietMs={5} retryMs={10} giveUpMs={30} />);
    await waitFor(() => expect(screen.getByRole("alert").textContent).toMatch(/did not answer/));
  });
});

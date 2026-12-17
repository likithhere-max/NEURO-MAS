import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import RiskBadge from "@/components/RiskBadge";

describe("risk with nothing to go on", () => {
  it("never reads as low", () => {
    render(<RiskBadge bucket="low" insufficient />);
    expect(screen.getByText("NOT ENOUGH INFORMATION")).toBeTruthy();
    expect(screen.queryByText("LOW")).toBeNull();
  });
});

import { describe, expect, it } from "vitest";
import t from "../lib/tokens.json";

// WCAG 2.2 relative luminance and contrast ratio.
function luminance(hex: string) {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
const ratio = (a: string, b: string) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

const WHITE = "#FFFFFF";
const TEXT: [string, string, string][] = [
  ["body text on page", t.text, t.bg],
  ["muted text on page", t.muted, t.bg],
  ["muted text on card", t.muted, t.panel],
  ["muted text on lavender", t.muted, t.lav],
  ["link on card", t.accent, t.panel],
  ["active navigation", t.accentdark, t.lav],
  ["primary button", WHITE, t.accent],
  ["ok badge", t.ok, t.mint],
  ["warning", t.warn, t.warnbg],
  ["high badge", t.high, t.highbg],
  ["critical", t.critical, t.criticalbg],
  ["teal tile", t.teal, t.tealbg],
];

describe("design tokens meet WCAG 2.2 AA", () => {
  it.each(TEXT)("%s has at least 4.5:1", (_name, fg, bg) => {
    expect(ratio(fg, bg)).toBeGreaterThanOrEqual(4.5);
  });
  it("form control borders have at least 3:1 against the card", () => {
    expect(ratio(t.control, t.panel)).toBeGreaterThanOrEqual(3);
  });
});

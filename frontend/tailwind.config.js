/** @type {import('tailwindcss').Config} */
// NEURO-MAS design tokens. Surfaces and accents follow the UI reference pack; text colours are darkened where the
// reference values would miss WCAG AA contrast (checked in tests/contrast.test.ts).
const colors = require("./lib/tokens.json");

module.exports = {
  content: ["./app/**/*.{js,ts,jsx,tsx}", "./components/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: { neuro: colors },
      fontFamily: { sans: ["Inter", "Segoe UI Variable Text", "Segoe UI", "system-ui", "-apple-system", "sans-serif"] },
      boxShadow: { card: "0 1px 2px rgba(40,38,56,0.04), 0 8px 24px -16px rgba(40,38,56,0.12)" },
      borderRadius: { card: "1rem" },
    },
  },
  plugins: [],
};

// One line-icon family for the whole app (drawn for this project).
const PATHS: Record<string, string> = {
  dashboard: "M4 4h7v7H4zM13 4h7v4h-7zM13 11h7v9h-7zM4 14h7v6H4z",
  patients: "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2.5 21a6.5 6.5 0 0 1 13 0M16 3.5a4 4 0 0 1 0 7.5M18 15a6.5 6.5 0 0 1 3.5 6",
  records: "M6 3h9l4 4v14H6zM15 3v4h4M9 12h7M9 16h7",
  diagnostics: "M9 4a3.5 3.5 0 0 0-3.5 3.5A3.5 3.5 0 0 0 4 14a3.5 3.5 0 0 0 5 5 3 3 0 0 0 3-1V6a3 3 0 0 0-3-2zM15 4a3.5 3.5 0 0 1 3.500 3.5A3.5 3.5 0 0 1 20 14a3.5 3.5 0 0 1-5 5 3 3 0 0 1-3-1",
  monitoring: "M3 12h4l3-8 4 16 3-8h4",
  assessments: "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3",
  treatments: "M10.5 20.500a4.95 4.95 0 0 1-7-7l10-10a4.95 4.95 0 0 1 7 7zM8.5 8.5l7 7",
  assistant: "M4 5h16v11H9l-5 4zM9 10h.01M12 10h.01M15 10h.01",
  bell: "M6 16v-5a6 6 0 0 1 12 0v5l1.5 2h-15zM10 21h4",
  caregivers: "M12 20s-8-4.8-8-11a4.500 4.500 0 0 1 8-2.800A4.500 4.500 0 0 1 20 9c0 6.2-8 11-8 11z",
  settings: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM12 2v3M12 19v3M2 12h3M19 12h3M4.900 4.900 7 7M17 17l2.100 2.100M19.100 4.900 17 7M7 17l-2.100 2.100",
  groups: "M7 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM17 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM12 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM8.500 8.500l2.500 7M15.500 8.500l-2.500 7M10 6h4",
  models: "M12 3l8 4.500v9L12 21l-8-4.500v-9zM4 7.500l8 4.500 8-4.500M12 12v9",
  lab: "M9 3h6M10 3v6l-5.500 10a1.500 1.500 0 0 0 1.300 2h12.400a1.500 1.500 0 0 0 1.300-2L14 9V3M7.500 15h9",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4",
  menu: "M4 6h16M4 12h16M4 18h16",
  close: "M6 6l12 12M18 6L6 18",
  plus: "M12 5v14M5 12h14",
  upload: "M12 16V4M7 9l5-5 5 5M4 20h16",
  alert: "M12 3 2 21h20zM12 10v5M12 18h.01",
  shield: "M12 3l8 3v6c0 5-3.500 8-8 9-4.500-1-8-4-8-9V6zM9 12l2 2 4-4",
  arrow: "M5 12h14M13 6l6 6-6 6",
  check: "M5 12.500l4.500 4.500L19 7",
  info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 8h.01",
};

export type IconName = keyof typeof PATHS;

export default function Icon({ name, className = "h-5 w-5" }: { name: IconName; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7} strokeLinecap="round"
      strokeLinejoin="round" className={`shrink-0 ${className}`} aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  );
}

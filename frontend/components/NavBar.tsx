"use client";

// Sidebar navigation. Records, monitoring and the other clinical sections belong to one patient: inside a patient they
// open that patient's page, elsewhere they ask which patient first, so a page is never opened on a guessed patient.

import Link from "next/link";
import { usePathname } from "next/navigation";
import Icon, { type IconName } from "@/components/icons";

export const PATIENT_SECTIONS: Record<string, { label: string; path: string }> = {
  records: { label: "Health records", path: "/reports" },
  diagnostics: { label: "Diagnostics", path: "/assessment" },
  monitoring: { label: "Monitoring", path: "/longitudinal" },
  assessments: { label: "Motor and voice tests", path: "/tests" },
  treatments: { label: "Treatments", path: "/medications" },
  assistant: { label: "AI assistant", path: "/chat" },
  caregivers: { label: "Caregivers and access", path: "/profile" },
};

const PAGES_OF: Record<string, string[]> = {
  records: ["reports", "history"],
  diagnostics: ["assessment", "analysis", "risk", "evidence", "next-steps"],
  monitoring: ["longitudinal"],
  assessments: ["tests"],
  treatments: ["medications"],
  assistant: ["chat"],
  caregivers: ["profile"],
};

type Item = { label: string; href: string; icon: IconName; active: boolean };

export default function NavBar({ role, openAlerts, onNavigate }: {
  role: string | null; openAlerts?: number | null; onNavigate?: () => void;
}) {
  const path = usePathname() ?? "/";
  const [, root, patientId, page] = path.split("/");
  const inPatient = root === "patient" && !!patientId;

  const section = (key: string, icon: IconName): Item => ({
    label: PATIENT_SECTIONS[key].label.replace("Motor and voice tests", "Assessments").replace("Caregivers and access", "Caregivers"),
    icon,
    href: inPatient ? `/patient/${patientId}${PATIENT_SECTIONS[key].path}` : `/patients?open=${key}`,
    active: inPatient && PAGES_OF[key].includes(page),
  });
  const plain = (label: string, href: string, icon: IconName, active = path.startsWith(href)): Item => ({ label, href, icon, active });

  const groups: [string, Item[]][] = role === "caregiver"
    ? [["Sharing", [plain("Caregiver view", "/caregiver", "caregivers"), plain("Settings", "/account", "settings")]]]
    : [
        ["Overview", [
          plain("Dashboard", "/", "dashboard", path === "/"),
          plain("Patients", "/patients", "patients", path === "/patients" || (inPatient && !page)),
          section("records", "records"),
          section("diagnostics", "diagnostics"),
          section("monitoring", "monitoring"),
          section("assessments", "assessments"),
          section("treatments", "treatments"),
          section("assistant", "assistant"),
        ]],
        // Research screens are tools for clinicians; a patient's menu stays about their own care.
        ...(role === "patient" ? [] : [["Research", [
          ...(role === "clinician" ? [plain("Patient groups", "/cohort", "groups")] : []),
          plain("Models", "/models", "models"),
          plain("ML Lab", "/ml-lab", "lab"),
        ]] as [string, Item[]]]),
        ["Alerts and admin", [
          plain("Notifications", "/notifications", "bell"),
          section("caregivers", "caregivers"),
          plain("Settings", "/account", "settings"),
        ]],
      ];

  return (
    <nav aria-label="Main" className="space-y-5">
      {groups.map(([title, items]) => (
        <div key={title}>
          <p className="mb-1 px-3 text-[11px] font-semibold uppercase tracking-wider text-neuro-muted">{title}</p>
          <ul className="space-y-0.5">
            {items.map((it) => (
              <li key={it.label}>
                <Link href={it.href} onClick={onNavigate} aria-current={it.active ? "page" : undefined}
                  className={`flex items-center gap-3 rounded-xl px-3 py-2 text-sm transition-colors ${it.active
                    ? "bg-neuro-lav font-semibold text-neuro-accentdark" : "text-neuro-muted hover:bg-neuro-panel2 hover:text-neuro-text"}`}>
                  <Icon name={it.icon} className="h-[18px] w-[18px]" />
                  <span>{it.label}</span>
                  {it.label === "Notifications" && !!openAlerts && (
                    <span className="badge badge-critical ml-auto">{openAlerts}<span className="sr-only"> open alerts</span></span>
                  )}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  );
}

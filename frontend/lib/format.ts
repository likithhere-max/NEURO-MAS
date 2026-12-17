// Display names for stored metric keys. Unknown keys are shown as written, with spaces.
const METRICS: Record<string, string> = {
  tremor_amplitude: "Tremor amplitude",
  gait_speed_m_s: "Gait speed (m/s)",
  sleep_hours: "Sleep (hours)",
  medication_adherence_pct: "Medication adherence (%)",
  seizure_frequency_per_week: "Seizures per week",
  balance_score: "Balance score",
};

export const metricLabel = (key: string) => METRICS[key] ?? key.replace(/_/g, " ");

/** Server sentences (alert and action reasons) can contain a stored metric key; show its display name instead. */
export const readableText = (text: string | null | undefined) =>
  Object.entries(METRICS).reduce((out, [key, label]) => out.replaceAll(key, label.toLowerCase()), text ?? "");

/** At most three decimals, so 0.9099999999999999 reads as 0.91. */
export const shortNumber = (v: number) => String(Number(Number(v).toFixed(3)));

/** "interaction:levodopa+risperidone" -> "Interaction: levodopa + risperidone" */
export function findingLabel(label: string) {
  const [kind, ...rest] = String(label).split(":");
  const head = kind.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
  return rest.length ? `${head}: ${rest.join(":").replace(/\+/g, " + ")}` : head;
}

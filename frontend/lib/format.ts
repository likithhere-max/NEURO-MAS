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

/** At most three decimals, so 0.9099999999999999 reads as 0.91. */
export const shortNumber = (v: number) => String(Number(Number(v).toFixed(3)));

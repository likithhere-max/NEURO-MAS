"use client";

// Always visible on the college prototype: invented patients only, and what goes to the outside AI service.
import { useAiSettings } from "@/lib/ai";

export function aiSentence(ai: { ai_processing_enabled: boolean; configured: boolean; service: string; consent_required: boolean }): string {
  if (!ai.ai_processing_enabled) return "AI is switched off: nothing is sent to an outside AI service, and fixed text is used instead.";
  if (!ai.configured) return "No outside AI service is set up, so fixed text is used.";
  return ai.consent_required
    ? `What is typed goes to ${ai.service}, an outside AI service, only if the patient agrees.`
    : `What is typed is sent to ${ai.service}, an outside AI service. Names and numbers are masked where recognised, but this is not anonymous.`;
}

export default function PrototypeNotice() {
  const ai = useAiSettings();
  if (!ai?.fictional_data_only) return null;
  return (
    <p role="note" aria-label="About this prototype" className="print:hidden border-b border-neuro-warn/30 bg-neuro-warnbg px-4 py-2 text-center text-xs text-neuro-warn">
      <strong>{ai.notice}</strong> {aiSentence(ai)}
    </p>
  );
}

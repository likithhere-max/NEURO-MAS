"use client";

// One line on the symptom and chat screens: is AI processing on for this patient, and what is different when it is off.
import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";

const OFF = {
  assessment: "AI processing is off for this patient. Symptoms are read by a built-in phrase list that knows fewer expressions, so it can miss things. Emergency checks work the same way.",
  chat: "AI processing is off for this patient. Answers are fixed sentences filled in from the record, so they may not address your exact question.",
};
const ON = {
  assessment: "Uses Google Gemini, an outside AI service. Please use invented details only.",
  chat: "Uses Google Gemini, an outside AI service. Answers use this patient's record and are not checked by a clinician.",
};

export function AiStatusNote({ patientId, screen }: { patientId: string; screen: "assessment" | "chat" }) {
  const [on, setOn] = useState<boolean | "unknown" | null>(null);
  useEffect(() => {
    let live = true;
    setOn(null);
    (async () => {
      try {
        const c = await api.getAiConsent(patientId);
        if (live) setOn(c.ai_active ?? (c.external_processing_mode !== "disabled" && (c.status === "granted" || c.enforced === false)));
      } catch {
        if (live) setOn("unknown");
      }
    })();
    return () => { live = false; };
  }, [patientId, screen]);
  if (on === null) return null;
  return (
    <p role="status" className="text-xs text-neuro-muted">
      {on === "unknown" ? "The AI processing choice for this patient could not be shown." : on ? ON[screen] : OFF[screen]}{" "}
      <Link href={`/patient/${patientId}/profile#ai-consent`} className="underline">AI settings</Link>
    </p>
  );
}

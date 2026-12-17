"use client";

import { useDemo } from "@/lib/demo";

export default function DemoBanner() {
  if (!useDemo()) return null;
  return (
    <div role="note" className="sticky bottom-0 z-50 border-t border-neuro-warn/30 bg-neuro-warnbg px-4 py-1.5 text-center text-xs font-semibold text-neuro-warn">
      DEMO MODE · invented patients and data · no AI language model is called · nothing is saved after the server stops
    </div>
  );
}

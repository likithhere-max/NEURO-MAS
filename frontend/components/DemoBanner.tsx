"use client";

import { useDemo } from "@/lib/demo";

export default function DemoBanner() {
  if (!useDemo()) return null;
  return (
    <div role="note" className="px-4 py-2 text-center text-xs text-neuro-muted">
      Offline demo · invented patients · no AI model is called
    </div>
  );
}

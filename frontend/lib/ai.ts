"use client";

// What the AI layer of the server is set to (backend/app/api/routes/system.py). An older server has no such address: null.
import { useEffect, useState } from "react";
import { API_BASE } from "@/lib/api";

export type AiSettings = {
  ai_processing_enabled: boolean; configured: boolean; service: string; consent_required: boolean;
  fictional_data_only: boolean; notice: string | null; verification: boolean; explanation: boolean; recovery: boolean;
};

let cached: Promise<AiSettings | null> | null = null;

export function fetchAiSettings(): Promise<AiSettings | null> {
  cached ??= Promise.resolve()
    .then(() => fetch(`${API_BASE}/system/ai`, { headers: { "ngrok-skip-browser-warning": "true" } }))
    .then(async (r) => {
      if (!r?.ok) { await r?.text?.(); return null; }
      const body = await r.json();
      return typeof body?.ai_processing_enabled === "boolean" ? (body as AiSettings) : null;
    })
    .catch(() => { cached = null; return null; });       // the server may still be waking up: ask again next time
  return cached;
}

export function resetAiSettingsCache() { cached = null; }

export function useAiSettings(): AiSettings | null {
  const [info, setInfo] = useState<AiSettings | null>(null);
  useEffect(() => {
    let live = true;
    fetchAiSettings().then((v) => live && setInfo(v));
    return () => { live = false; };
  }, []);
  return info;
}

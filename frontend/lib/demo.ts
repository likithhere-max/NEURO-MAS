"use client";

// Demo mode is announced by the server: only demo/demo_server.py has /system/demo. Any other answer means "not a demo".
import { useEffect, useState } from "react";
import { API_BASE } from "@/lib/api";

export type DemoAccount = { label: string; role: string; email: string; password: string };
export type DemoInfo = { demo: true; sample_symptoms: string; accounts: DemoAccount[] };

let cached: Promise<DemoInfo | null> | null = null;

export function fetchDemo(): Promise<DemoInfo | null> {
  cached ??= Promise.resolve()
    .then(() => fetch(`${API_BASE}/system/demo`, { headers: { "ngrok-skip-browser-warning": "true" } }))
    .then(async (r) => {
      if (!r?.ok) {
        await r?.text?.(); // read the body, or the browser keeps the request open
        return null;
      }
      const body = await r.json();
      return body?.demo === true && Array.isArray(body.accounts) ? (body as DemoInfo) : null;
    })
    .catch(() => {
      cached = null; // the server may still be starting: ask again next time
      return null;
    });
  return cached;
}

export function resetDemoCache() {
  cached = null;
}

export function useDemo(): DemoInfo | null {
  const [info, setInfo] = useState<DemoInfo | null>(null);
  useEffect(() => {
    let live = true;
    fetchDemo().then((v) => live && setInfo(v));
    return () => {
      live = false;
    };
  }, []);
  return info;
}

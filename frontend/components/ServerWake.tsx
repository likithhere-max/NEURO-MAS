"use client";

// The hosted API sleeps after a quiet period and needs up to a minute to start. Without this the first sign-in looks
// frozen or fails with "could not reach the server". Asks /health until it answers; says nothing when that is quick.
import { useEffect, useState } from "react";
import { API_BASE } from "@/lib/api";

const HEALTH = `${API_BASE.replace(/\/api\/v1\/?$/, "")}/health`;

export function ServerWake({ quietMs = 2500, retryMs = 4000, giveUpMs = 150000 }) {
  const [state, setState] = useState<"checking" | "starting" | "ready" | "failed">("checking");
  useEffect(() => {
    let live = true;
    let slow = false;
    const began = Date.now();
    const timer = setTimeout(() => { slow = true; if (live) setState("starting"); }, quietMs);
    (async () => {
      while (live) {
        try {
          const r = await fetch(HEALTH, { cache: "no-store" });
          if (r.ok) { clearTimeout(timer); if (live) setState(slow ? "ready" : "checking"); return; }
        } catch { /* still starting, or no connection: try again below */ }
        if (Date.now() - began > giveUpMs) { if (live) setState("failed"); return; }
        await new Promise((done) => setTimeout(done, retryMs));
      }
    })();
    return () => { live = false; clearTimeout(timer); };
  }, [quietMs, retryMs, giveUpMs]);
  if (state === "checking") return null;
  if (state === "ready") return <p role="status" className="notice notice-ok mb-4 text-sm">The server is ready. You can sign in.</p>;
  if (state === "failed") return <p role="alert" className="notice notice-critical mb-4 text-sm">The server did not answer. Check the internet connection and reload this page.</p>;
  return <p role="status" className="notice notice-info mb-4 text-sm">The server is starting. After a quiet period this takes up to a minute.</p>;
}

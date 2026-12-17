"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api, clearSession } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";
import AuthLayout from "@/components/AuthLayout";
import NewPasswordFields from "@/components/NewPasswordFields";

/** The reset e-mail opens this page with a one-time session after the # sign (never sent to any server). */
export default function ResetPasswordPage() {
  const [token, setToken] = useState<string | null | undefined>(undefined);
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const found = new URLSearchParams(window.location.hash.slice(1)).get("access_token");
    if (found) window.history.replaceState(null, "", window.location.pathname); // keep it out of history
    setToken((old) => found ?? old ?? null);
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (next !== again) return setError("The two new passwords do not match.");
    setBusy(true);
    try {
      await api.resetPassword(token as string, next);
      clearSession();
      setDone(true);
    } catch (err: any) {
      const message = String(err?.message ?? "");
      setError(/^40[13]/.test(message) ? "This reset link is no longer valid. Request a new one." : friendlyMessage(message));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthLayout>
      <div className="card p-7">
        <h1 className="mb-4">Choose a new password</h1>
        {done ? (
          <p role="status" className="text-sm">Password changed. You can sign in with it now.</p>
        ) : token === null ? (
          <p role="alert" className="text-sm">This page only works from the link in a reset e-mail.</p>
        ) : (
          <form onSubmit={submit} className="space-y-3">
            <NewPasswordFields value={next} again={again} onValue={setNext} onAgain={setAgain} />
            {error && <div role="alert" className="text-neuro-critical text-xs">{error}</div>}
            <button disabled={busy || !token} className="btn btn-primary w-full">
              {busy ? "Please wait..." : "Set new password"}
            </button>
          </form>
        )}
        <p className="mt-4 text-xs text-neuro-muted">
          <Link href="/login" className="underline">Sign in</Link> · <Link href="/forgot-password" className="underline">Send a new link</Link>
        </p>
      </div>
    </AuthLayout>
  );
}

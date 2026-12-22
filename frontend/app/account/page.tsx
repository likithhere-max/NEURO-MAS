"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, clearSession, loadSession, signOutEverywhereHere } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";
import { PageHeader } from "@/components/ui";
import NewPasswordFields, { inputClass } from "@/components/NewPasswordFields";

export default function AccountPage() {
  const router = useRouter();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!loadSession().token) router.push("/login");
  }, [router]);

  async function signOut() {
    await signOutEverywhereHere();
    router.push("/login");
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (next !== again) return setError("The two new passwords do not match.");
    setBusy(true);
    try {
      await api.changePassword(current, next);
      clearSession(); // every session is ended on the server; sign in again with the new password
      setDone(true);
    } catch (err: any) {
      const message = String(err?.message ?? "");
      setError(message.startsWith("401") ? "Your session has ended. Sign in again." : friendlyMessage(message));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="max-w-xl">
      <PageHeader title="Settings" subtitle="Your account and sign-in." />
      <div className="card">
        <h2 className="card-title mb-3">Change password</h2>
        {done ? (
          <>
            <p role="status" className="text-sm mb-3">Password changed. Sign in again with the new one.</p>
            <button className="underline text-sm" onClick={() => router.push("/login")}>Go to sign in</button>
          </>
        ) : (
          <form onSubmit={submit} className="space-y-3">
            <input className={inputClass} type="password" aria-label="Current password" placeholder="Current password"
              autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} />
            <NewPasswordFields value={next} again={again} onValue={setNext} onAgain={setAgain} />
            {error && <div role="alert" className="text-neuro-critical text-xs">{error}</div>}
            <button disabled={busy} className="btn btn-primary w-full">
              {busy ? "Please wait..." : "Change password"}
            </button>
          </form>
        )}
        {!done && <button type="button" className="btn btn-secondary mt-4" onClick={signOut}>Sign out</button>}
      </div>
    </div>
  );
}

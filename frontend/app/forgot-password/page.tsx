"use client";

import { useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { friendlyMessage } from "@/lib/errors";
import AuthLayout from "@/components/AuthLayout";
import { inputClass } from "@/components/NewPasswordFields";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const out = await api.forgotPassword(email);
      setSent(out.message);
    } catch (err: any) {
      setError(friendlyMessage(String(err?.message ?? "")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthLayout>
      <div className="card p-7">
        <h1 className="mb-4">Reset your password</h1>
        {sent ? (
          <p role="status" className="text-sm">{sent}</p>
        ) : (
          <form onSubmit={submit} className="space-y-3">
            <input className={inputClass} type="email" aria-label="Email" placeholder="Email" autoComplete="email" required
              value={email} onChange={(e) => setEmail(e.target.value)} />
            {error && <div role="alert" className="text-neuro-critical text-xs">{error}</div>}
            <button disabled={busy} className="btn btn-primary w-full">
              {busy ? "Please wait..." : "Send reset link"}
            </button>
          </form>
        )}
        <Link href="/login" className="underline text-xs text-neuro-muted mt-4 inline-block">Back to sign in</Link>
      </div>
    </AuthLayout>
  );
}

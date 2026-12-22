"use client";

import { useEffect, useState } from "react";
import { friendlyMessage } from "../../lib/errors";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { api, setSession } from "@/lib/api";
import { EXPIRED_NOTE } from "@/lib/expiry";
import AuthLayout from "@/components/AuthLayout";
import { ServerWake } from "@/components/ServerWake";
import { useAiSettings } from "@/lib/ai";
import { useDemo, type DemoAccount } from "@/lib/demo";

export default function LoginPage() {
  const router = useRouter();
  const demo = useDemo();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [role, setRole] = useState("clinician");
  const [inviteCode, setInviteCode] = useState("");
  const ai = useAiSettings();
  const [invented, setInvented] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const ended = new URLSearchParams(window.location.search).has("expired") || window.sessionStorage.getItem(EXPIRED_NOTE);
    window.sessionStorage.removeItem(EXPIRED_NOTE);
    if (ended) setNotice("Your session has ended. Sign in again.");
  }, []);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    setNotice(null);
    try {
      if (mode === "register") {
        const created = await api.register(email, password, fullName, role, inviteCode, invented);
        if (created && created.status === "confirmation_required") {
          // Email verification is enforced: no session exists until the address is confirmed.
          setNotice("Account created. Check your email and confirm your address, then sign in.");
          setMode("login");
          return;
        }
      }
      const data = await api.login(email, password);
      setSession(data.access_token, data.role);
      router.push("/");
    } catch (err: any) {
      setError(friendlyMessage(String(err?.message ?? "")));
    } finally {
      setLoading(false);
    }
  }

  async function demoSignIn(account: DemoAccount) {
    setLoading(true);
    setError(null);
    try {
      const data = await api.login(account.email, account.password);
      setSession(data.access_token, data.role);
      router.push("/");
    } catch (err: any) {
      setError(friendlyMessage(String(err?.message ?? "")));
    } finally {
      setLoading(false);
    }
  }

  const field = "input w-full";
  return (
    <AuthLayout>
      <div className="card p-7">
        <ServerWake />
        <h1 className="mb-1">{mode === "login" ? "Welcome back" : "Create an account"}</h1>
        <p className="mb-5 text-sm text-neuro-muted">
          {mode === "login" ? "Sign in to your NEURO-MAS workspace." : "Clinicians, patients and caregivers each see only what their role allows."}
        </p>
        {demo && (
          <div className="inset mb-5 p-3">
            <p className="mb-2 text-xs font-semibold text-neuro-muted">Demo sign-in (invented accounts)</p>
            <div className="flex flex-wrap gap-2">
              {demo.accounts.map((a) => (
                <button key={a.email} type="button" disabled={loading} onClick={() => demoSignIn(a)} className="btn btn-secondary btn-sm">
                  {a.label}
                </button>
              ))}
            </div>
          </div>
        )}
        <form onSubmit={handleSubmit} className="space-y-3">
          {mode === "register" && (
            <>
              <input className={field} placeholder="Full name" aria-label="Full name" autoComplete="name" value={fullName} onChange={(e) => setFullName(e.target.value)} />
              <select className={field} aria-label="Role" value={role} onChange={(e) => setRole(e.target.value)}>
                <option value="clinician">Clinician</option>
                <option value="patient">Patient</option>
                <option value="caregiver">Caregiver</option>
              </select>
              {role === "clinician" && (
                <input className={field} placeholder="Clinician invite code (required on deployed servers)" aria-label="Clinician invite code" value={inviteCode}
                  onChange={(e) => setInviteCode(e.target.value)} />
              )}
            </>
          )}
          <label className="block">
            <span className="field-label">Email</span>
            <input className={field} placeholder="you@example.com" aria-label="Email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label className="block">
            <span className="field-label">Password</span>
            <input className={field} aria-label="Password" type="password" required minLength={mode === "register" ? 8 : undefined} autoComplete={mode === "register" ? "new-password" : "current-password"} value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>
          {mode === "login" && (
            <p className="text-right"><Link href="/forgot-password" className="link text-xs">Forgot password?</Link></p>
          )}
          {mode === "register" && ai?.fictional_data_only && (
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" required className="mt-1" checked={invented} onChange={(e) => setInvented(e.target.checked)} />
              <span>I will use an invented name and invented health information only. What I type is processed by Google Gemini, an outside AI service.</span>
            </label>
          )}
          {error && <div role="alert" className="notice notice-critical">{error}</div>}
          {notice && <div role="status" className="notice notice-info">{notice}</div>}
          <button disabled={loading} className="btn btn-primary w-full">
            {loading ? "Please wait..." : mode === "login" ? "Sign in" : "Register & sign in"}
          </button>
        </form>
        <p className="mt-4 text-center">
          <button type="button" className="link text-sm" onClick={() => setMode(mode === "login" ? "register" : "login")}>
            {mode === "login" ? "New here? Create an account" : "Already have an account? Sign in"}
          </button>
        </p>
      </div>
    </AuthLayout>
  );
}

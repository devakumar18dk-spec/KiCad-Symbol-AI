"use client";

import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AppHeader } from "@/components/AppHeader";
import { Card } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { getAuthStatus, login, register } from "@/lib/authApi";

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [enabled, setEnabled] = useState<boolean | null>(null);

  useEffect(() => {
    getAuthStatus().then((s) => setEnabled(s.auth_enabled)).catch(() => setEnabled(true));
  }, []);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "login") await login(email, password);
      else await register(email, name, password);
      router.replace("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <AppHeader compact />
      <main className="mx-auto max-w-md px-6 py-12">
        <div className="label-eyebrow mb-1">{mode === "login" ? "Sign in" : "Create account"}</div>
        <h1 className="mb-6 text-2xl font-semibold text-neutral-50">{mode === "login" ? "Welcome back" : "Join your team's library"}</h1>
        {enabled === false && (
          <Card className="mb-4 text-sm text-neutral-300">Accounts are turned off on this server, so you do not need to sign in. (Set <code>AUTH_ENABLED=true</code> in backend/.env to turn them on.)</Card>
        )}
        <Card>
          <form onSubmit={submit} className="space-y-3">
            <label className="block text-[13px] text-neutral-300">Email
              <Input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
            </label>
            {mode === "register" && (
              <label className="block text-[13px] text-neutral-300">Your name
                <Input autoComplete="name" required maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
              </label>
            )}
            <label className="block text-[13px] text-neutral-300">Password
              <Input type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} required minLength={mode === "register" ? 10 : 1} value={password} onChange={(e) => setPassword(e.target.value)} />
            </label>
            {mode === "register" && <p className="text-[12px] text-neutral-500">At least 10 characters. The first account on a new server becomes the administrator.</p>}
            {error && <p className="text-sm text-confidence-low" role="alert">{error}</p>}
            <Button type="submit" disabled={busy} className="w-full">{busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}</Button>
          </form>
        </Card>
        <button type="button" className="mt-4 text-[13px] text-accent-300 hover:underline" onClick={() => { setMode(mode === "login" ? "register" : "login"); setError(null); }}>
          {mode === "login" ? "No account yet? Create one" : "Already have an account? Sign in"}
        </button>
      </main>
    </>
  );
}

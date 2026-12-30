"use client";
import { Bot } from "lucide-react";
import { useState } from "react";
import { Button, Input, Notice } from "@/components/ui";
import { api, useAction } from "@/lib/api";

export default function Login() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { busy, error, run } = useAction();
  return (
    <main className="grid min-h-dvh place-items-center p-4">
      <form className="w-full max-w-sm space-y-4 rounded-lg border border-line bg-surface p-6" onSubmit={async (event) => {
        event.preventDefault();
        if (await run(() => api("/auth/login", "POST", { email, password }))) window.location.href = "/";
      }}>
        <div className="flex items-center gap-3">
          <span className="grid size-9 place-items-center rounded bg-accent text-accent-ink"><Bot size={20} /></span>
          <h1 className="text-xl font-semibold">Sign in to Receptionist</h1>
        </div>
        <Input label="Email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <Input label="Password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        <Notice>{error}</Notice>
        <Button type="submit" tone="primary" disabled={busy} className="w-full">{busy ? "Signing in…" : "Sign in"}</Button>
      </form>
    </main>
  );
}

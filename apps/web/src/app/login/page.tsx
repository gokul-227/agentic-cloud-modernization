"use client";

import { Boxes } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, ErrorNotice, Field, Input } from "@/components/ui";
import { api, session } from "@/lib/api";
import { useAuthMode } from "@/lib/hooks";

const FALLBACK_MODE = process.env.NEXT_PUBLIC_AUTH_MODE ?? "dev";

export default function Login() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [passcode, setPasscode] = useState("");
  const mode = useAuthMode() ?? FALLBACK_MODE;
  const demo = mode === "demo";
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { access_token } = await api<{ access_token: string }>(demo ? "/api/v1/auth/demo-token" : "/api/v1/auth/dev-token", {
        body: { email, name: name || email.split("@")[0], ...(demo ? { passcode } : {}) },
        org: false,
      });
      session.setToken(access_token);
      router.replace("/select/");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex items-center gap-2 font-semibold">
          <Boxes className="size-5 text-brand-600" aria-hidden /> Sign in
        </div>
        {mode === "dev" || demo ? (
          <form onSubmit={submit} className="space-y-4 rounded-lg border border-slate-200 bg-white p-6 dark:border-slate-800 dark:bg-slate-900">
            <p className="rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-950 dark:text-amber-200">
              {demo
                ? "Demo environment. Enter the demo passcode you were given; data here may be reset at any time."
                : "Development sign-in. Production uses single sign-on through the identity provider."}
            </p>
            <Field label="Work email">
              <Input type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
            </Field>
            <Field label="Name">
              <Input value={name} autoComplete="name" onChange={(e) => setName(e.target.value)} />
            </Field>
            {demo && (
              <Field label="Demo passcode">
                <Input type="password" required autoComplete="current-password" value={passcode} onChange={(e) => setPasscode(e.target.value)} />
              </Field>
            )}
            <ErrorNotice error={error} />
            <Button type="submit" loading={busy} className="w-full">
              Continue
            </Button>
          </form>
        ) : (
          <div className="rounded-lg border border-slate-200 bg-white p-6 text-sm dark:border-slate-800 dark:bg-slate-900">
            Single sign-on is not configured for this deployment yet.
          </div>
        )}
      </div>
    </div>
  );
}

"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, ErrorNotice, Field, Input } from "@/components/ui";
import { api, session, type Org, type Workspace } from "@/lib/api";
import { newIdempotencyKey } from "@/lib/hooks";

export default function Onboarding() {
  const router = useRouter();
  const qc = useQueryClient();
  const [orgName, setOrgName] = useState("");
  const [wsName, setWsName] = useState("Default");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [keys] = useState(() => ({ org: newIdempotencyKey(), ws: newIdempotencyKey() }));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const org = await api<Org>("/api/v1/organizations", { body: { name: orgName }, org: false, idempotencyKey: keys.org });
      session.setOrg(org.id);
      const slug = wsName.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").padEnd(3, "0").slice(0, 63);
      await api<Workspace>("/api/v1/workspaces", { body: { name: wsName, slug }, idempotencyKey: keys.ws });
      qc.removeQueries({ queryKey: ["me"] }); // drop stale membership list before navigating
      router.replace("/app/get-started/");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-lg px-4 py-20">
      <h1 className="text-xl font-semibold">Set up your organization</h1>
      <p className="mt-1 text-sm text-slate-500">You become its owner. You can invite your team afterwards.</p>
      <form onSubmit={submit} className="mt-6 space-y-4 rounded-lg border border-slate-200 bg-white p-6 dark:border-slate-800 dark:bg-slate-900">
        <Field label="Organization name">
          <Input required minLength={2} value={orgName} onChange={(e) => setOrgName(e.target.value)} placeholder="Acme Ltd" />
        </Field>
        <Field label="First workspace" hint="Workspaces group projects, for example by business unit or client.">
          <Input required minLength={2} value={wsName} onChange={(e) => setWsName(e.target.value)} />
        </Field>
        <ErrorNotice error={error} />
        <Button type="submit" loading={busy} className="w-full">
          Create organization
        </Button>
      </form>
    </div>
  );
}

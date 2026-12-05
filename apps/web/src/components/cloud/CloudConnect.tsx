"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { useState } from "react";
import { Badge, Button, ErrorNotice, Field, Input } from "@/components/ui";
import { api } from "@/lib/api";
import { type CloudConnectResult, type CloudProvider, isAwsAccountId, roleArnAccount } from "@/lib/cloud";

const FIELDS: Record<Exclude<CloudProvider, "aws">, { key: string; label: string }[]> = {
  azure: [
    { key: "tenant_id", label: "Directory (tenant) id" },
    { key: "client_id", label: "Application (client) id" },
    { key: "subscription_id", label: "Subscription id" },
  ],
  gcp: [
    { key: "project_id", label: "Project id" },
    { key: "project_number", label: "Project number" },
    { key: "pool_id", label: "Workload identity pool id" },
    { key: "provider_id", label: "Pool provider id" },
    { key: "service_account_email", label: "Service account email" },
  ],
};

/** Connect flow for a cloud card: create a pending connection, follow setup, then verify. */
export function CloudConnect({ provider }: { provider: CloudProvider }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [account, setAccount] = useState("");
  const [form, setForm] = useState<Record<string, string>>({});
  const [roleArn, setRoleArn] = useState("");
  const [pending, setPending] = useState<CloudConnectResult | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["integrations"] });

  const connect = useMutation({
    mutationFn: () =>
      api<CloudConnectResult>(`/api/v1/integrations/${provider}/connect`, {
        body: provider === "aws" ? { account_id: account.trim() } : form,
      }),
    onSuccess: (d) => {
      setPending(d);
      refresh();
    },
  });
  const verify = useMutation({
    mutationFn: () =>
      api(`/api/v1/integrations/${pending!.integration.id}/verify`, {
        body: provider === "aws" ? { role_arn: roleArn.trim() } : {},
      }),
    onSuccess: () => {
      setPending(null);
      setOpen(false);
      refresh();
    },
  });

  if (!open) return <Button className="mt-3" onClick={() => setOpen(true)}>Connect {provider.toUpperCase()}</Button>;

  const arnAccount = roleArnAccount(roleArn);
  const expected = String(pending?.integration.config.account_id ?? "");
  return (
    <div className="mt-3 space-y-3 border-t border-slate-200 pt-3 text-sm dark:border-slate-800">
      {provider !== "aws" && <Badge tone="amber">Unverified connector</Badge>}
      {!pending ? (
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); connect.mutate(); }}>
          {provider === "aws" ? (
            <Field label="AWS account id" hint="12 digits. We create nothing in your account; you launch the stack.">
              <Input required value={account} onChange={(e) => setAccount(e.target.value)} placeholder="123456789012" />
            </Field>
          ) : (
            FIELDS[provider].map((f) => (
              <Field key={f.key} label={f.label}>
                <Input required value={form[f.key] ?? ""} onChange={(e) => setForm({ ...form, [f.key]: e.target.value.trim() })} />
              </Field>
            ))
          )}
          <ErrorNotice error={connect.error} />
          <Button type="submit" loading={connect.isPending} disabled={provider === "aws" && !isAwsAccountId(account)}>
            Continue
          </Button>
        </form>
      ) : (
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); verify.mutate(); }}>
          <ol className="list-decimal space-y-1 pl-5 text-slate-600 dark:text-slate-400">
            {pending.instructions.map((s) => <li key={s}>{s}</li>)}
          </ol>
          {pending.quick_create_url && (
            <a className="inline-flex items-center gap-1 text-brand-600 hover:underline" href={pending.quick_create_url} target="_blank" rel="noreferrer noopener">
              Open CloudFormation (read-only role) <ExternalLink className="size-3" />
            </a>
          )}
          {pending.template && (
            <details>
              <summary className="cursor-pointer text-xs text-slate-500">View template</summary>
              <pre className="mt-2 max-h-64 overflow-auto rounded-md bg-slate-900 p-3 text-xs text-slate-100">{pending.template}</pre>
            </details>
          )}
          {provider === "aws" && (
            <Field label="Role ARN (stack output)" hint={arnAccount && arnAccount !== expected ? `This role is in account ${arnAccount}, expected ${expected}.` : undefined}>
              <Input required value={roleArn} onChange={(e) => setRoleArn(e.target.value)} placeholder="arn:aws:iam::123456789012:role/..." />
            </Field>
          )}
          <ErrorNotice error={verify.error} />
          <Button type="submit" loading={verify.isPending} disabled={provider === "aws" && arnAccount !== expected}>
            Verify
          </Button>
        </form>
      )}
    </div>
  );
}

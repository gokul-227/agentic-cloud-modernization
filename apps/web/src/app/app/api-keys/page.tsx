"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Badge, Button, Card, Empty, ErrorNotice, Field, Input, Loading, PageHeader, Select, Table, Td, fmtDate } from "@/components/ui";
import { api, API_URL, type ApiKey, type Role } from "@/lib/api";

export default function ApiKeys() {
  const qc = useQueryClient();
  const keys = useQuery({ queryKey: ["api-keys"], queryFn: () => api<ApiKey[]>("/api/v1/api-keys"), retry: false });
  const roles = useQuery({ queryKey: ["roles"], queryFn: () => api<Role[]>("/api/v1/roles") });
  const [form, setForm] = useState({ name: "", role_key: "read_only", expires_in_days: 90 });
  const [created, setCreated] = useState<ApiKey | null>(null);
  const create = useMutation({
    mutationFn: () => api<ApiKey>("/api/v1/api-keys", { body: form }),
    onSuccess: (k) => {
      setCreated(k);
      setForm({ ...form, name: "" });
      qc.invalidateQueries({ queryKey: ["api-keys"] });
    },
  });
  const revoke = useMutation({
    mutationFn: (id: string) => api(`/api/v1/api-keys/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["api-keys"] }),
  });

  return (
    <>
      <PageHeader
        title="API keys"
        description="Keys authenticate automation against the REST API. Each key belongs to this organization and acts with the role you choose."
        actions={
          <a className="text-sm text-brand-600 hover:underline" href={`${API_URL}/api/docs`} target="_blank" rel="noreferrer">
            API reference
          </a>
        }
      />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Keys" className="lg:col-span-2">
          {keys.isLoading ? (
            <Loading />
          ) : keys.error ? (
            <ErrorNotice error={keys.error} />
          ) : keys.data?.length ? (
            <Table head={["Name", "Prefix", "Role", "Expires", "Status", ""]}>
              {keys.data.map((k) => (
                <tr key={k.id}>
                  <Td className="font-medium">{k.name}</Td>
                  <Td className="font-mono text-xs">{k.prefix}…</Td>
                  <Td>{k.role_key}</Td>
                  <Td className="text-slate-500">{fmtDate(k.expires_at)}</Td>
                  <Td>{k.revoked_at ? <Badge tone="red">revoked</Badge> : <Badge tone="green">active</Badge>}</Td>
                  <Td className="text-right">
                    {!k.revoked_at && (
                      <Button variant="ghost" onClick={() => revoke.mutate(k.id)}>
                        Revoke
                      </Button>
                    )}
                  </Td>
                </tr>
              ))}
            </Table>
          ) : (
            <Empty title="No API keys" />
          )}
          <ErrorNotice error={revoke.error} />
        </Card>
        <Card title="Create key">
          <form
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              create.mutate();
            }}
          >
            <Field label="Name">
              <Input required minLength={2} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="CI pipeline" />
            </Field>
            <Field label="Role">
              <Select value={form.role_key} onChange={(e) => setForm({ ...form, role_key: e.target.value })}>
                {roles.data?.map((r) => (
                  <option key={r.key} value={r.key}>
                    {r.name}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Expires after (days)">
              <Input type="number" min={1} max={365} value={form.expires_in_days} onChange={(e) => setForm({ ...form, expires_in_days: Number(e.target.value) })} />
            </Field>
            <ErrorNotice error={create.error} />
            <Button type="submit" loading={create.isPending}>
              Create key
            </Button>
          </form>
          {created?.key && (
            <div className="mt-4 space-y-1 text-xs">
              <p className="font-medium">Copy this key now. It will not be shown again.</p>
              <code className="block break-all rounded bg-slate-100 p-2 dark:bg-slate-800">{created.key}</code>
            </div>
          )}
        </Card>
      </div>
    </>
  );
}

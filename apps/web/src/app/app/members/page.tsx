"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Badge, Button, Card, ErrorNotice, Field, Input, Loading, PageHeader, Select, Table, Td, fmtDate } from "@/components/ui";
import { api, type Invitation, type Member, type Page, type Role } from "@/lib/api";
import { useMe } from "@/lib/hooks";

export default function Members() {
  const qc = useQueryClient();
  const me = useMe();
  const members = useQuery({ queryKey: ["members"], queryFn: () => api<Member[]>("/api/v1/members") });
  const roles = useQuery({ queryKey: ["roles"], queryFn: () => api<Role[]>("/api/v1/roles") });
  const invites = useQuery({ queryKey: ["invitations"], queryFn: () => api<Page<Invitation>>("/api/v1/invitations"), retry: false });
  const [invite, setInvite] = useState({ email: "", role_key: "developer" });
  const [created, setCreated] = useState<Invitation | null>(null);
  const roleName = (k: string) => roles.data?.find((r) => r.key === k)?.name ?? k;
  const refresh = () => ["members", "invitations", "me"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));

  const changeRole = useMutation({
    mutationFn: ({ user_id, role_key }: { user_id: string; role_key: string }) =>
      api(`/api/v1/members/${user_id}`, { method: "PATCH", body: { role_key } }),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: (id: string) => api(`/api/v1/members/${id}`, { method: "DELETE" }), onSuccess: refresh });
  const sendInvite = useMutation({
    mutationFn: () => api<Invitation>("/api/v1/invitations", { body: invite }),
    onSuccess: (inv) => {
      setCreated(inv);
      setInvite({ email: "", role_key: invite.role_key });
      refresh();
    },
  });
  const revoke = useMutation({ mutationFn: (id: string) => api(`/api/v1/invitations/${id}`, { method: "DELETE" }), onSuccess: refresh });
  const inviteLink = created?.accept_token ? `${window.location.origin}/accept/?token=${created.accept_token}` : null;

  return (
    <>
      <PageHeader title="Members & roles" description="Who can access this organization, and what they can do. You can only grant roles with permissions you hold yourself." />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Members" className="lg:col-span-2">
          {members.isLoading ? (
            <Loading />
          ) : (
            <Table head={["Member", "Role", "Joined", ""]}>
              {members.data?.map((m) => (
                <tr key={m.user_id}>
                  <Td>
                    <span className="font-medium">{m.display_name}</span>
                    <p className="text-xs text-slate-500">{m.email}</p>
                  </Td>
                  <Td>
                    <Select
                      aria-label={`Role for ${m.email}`}
                      value={m.role_key}
                      onChange={(e) => changeRole.mutate({ user_id: m.user_id, role_key: e.target.value })}
                      className="py-1"
                    >
                      {roles.data?.map((r) => (
                        <option key={r.key} value={r.key}>
                          {r.name}
                        </option>
                      ))}
                    </Select>
                  </Td>
                  <Td className="text-slate-500">{fmtDate(m.joined_at)}</Td>
                  <Td className="text-right">
                    {m.user_id !== me.data?.id && (
                      <Button variant="ghost" onClick={() => remove.mutate(m.user_id)}>
                        Remove
                      </Button>
                    )}
                  </Td>
                </tr>
              ))}
            </Table>
          )}
          <ErrorNotice error={members.error ?? changeRole.error ?? remove.error} />
        </Card>
        <div className="space-y-6">
          <Card title="Invite a member">
            <form
              className="space-y-4"
              onSubmit={(e) => {
                e.preventDefault();
                sendInvite.mutate();
              }}
            >
              <Field label="Email">
                <Input type="email" required value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} />
              </Field>
              <Field label="Role">
                <Select value={invite.role_key} onChange={(e) => setInvite({ ...invite, role_key: e.target.value })}>
                  {roles.data?.map((r) => (
                    <option key={r.key} value={r.key}>
                      {r.name}
                    </option>
                  ))}
                </Select>
              </Field>
              <ErrorNotice error={sendInvite.error} />
              <Button type="submit" loading={sendInvite.isPending}>
                Create invitation
              </Button>
            </form>
            {inviteLink && (
              <div className="mt-4 space-y-1 text-xs">
                <p className="font-medium">Share this link with {created?.email}. It is shown only once and expires in 7 days.</p>
                <code className="block break-all rounded bg-slate-100 p-2 dark:bg-slate-800">{inviteLink}</code>
                <p className="text-slate-500">Email delivery arrives with the notification service.</p>
              </div>
            )}
          </Card>
          <Card title="Pending invitations">
            {invites.data?.items.filter((i) => !i.accepted_at && !i.revoked_at).length ? (
              <ul className="space-y-2 text-sm">
                {invites.data.items
                  .filter((i) => !i.accepted_at && !i.revoked_at)
                  .map((i) => (
                    <li key={i.id} className="flex items-center justify-between gap-2">
                      <span>
                        {i.email} <Badge>{roleName(i.role_key)}</Badge>
                      </span>
                      <Button variant="ghost" onClick={() => revoke.mutate(i.id)}>
                        Revoke
                      </Button>
                    </li>
                  ))}
              </ul>
            ) : (
              <p className="text-sm text-slate-500">None</p>
            )}
            <ErrorNotice error={invites.error ?? revoke.error} />
          </Card>
        </div>
      </div>
      <Card title="Roles" className="mt-6">
        <Table head={["Role", "Type", "Permissions"]}>
          {roles.data?.map((r) => (
            <tr key={r.key}>
              <Td className="font-medium">{r.name}</Td>
              <Td>
                <Badge tone={r.builtin ? "slate" : "brand"}>{r.builtin ? "built-in" : "custom"}</Badge>
              </Td>
              <Td className="font-mono text-[11px] text-slate-500">{r.permissions.join(", ")}</Td>
            </tr>
          ))}
        </Table>
      </Card>
    </>
  );
}

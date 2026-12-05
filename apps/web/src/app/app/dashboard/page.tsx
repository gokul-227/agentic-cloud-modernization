"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Card, Empty, ErrorNotice, Loading, PageHeader, fmtDate } from "@/components/ui";
import { api, type AuditEvent, type Member, type Page, type Project, type Workspace } from "@/lib/api";
import { useCurrentMembership } from "@/lib/hooks";

function Stat({ label, value, href }: { label: string; value: string; href: string }) {
  return (
    <Link href={href} className="rounded-lg border border-slate-200 bg-white p-5 hover:border-brand-500 dark:border-slate-800 dark:bg-slate-900">
      <p className="text-sm text-slate-500">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
    </Link>
  );
}

const count = (p?: Page<unknown>) => (p ? `${p.items.length}${p.next_cursor ? "+" : ""}` : "…");

export default function Dashboard() {
  const { membership } = useCurrentMembership();
  const ws = useQuery({ queryKey: ["workspaces"], queryFn: () => api<Page<Workspace>>("/api/v1/workspaces?limit=200") });
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api<Page<Project>>("/api/v1/projects?limit=200") });
  const members = useQuery({ queryKey: ["members"], queryFn: () => api<Member[]>("/api/v1/members") });
  const audit = useQuery({
    queryKey: ["audit", "recent"],
    queryFn: () => api<{ items: AuditEvent[] }>("/api/v1/audit-events?limit=8"),
    retry: false,
  });

  return (
    <>
      <PageHeader title={membership?.organization.name ?? "Dashboard"} description="Your organization at a glance." />
      <div className="grid gap-4 sm:grid-cols-3">
        <Stat label="Workspaces" value={count(ws.data)} href="/app/workspaces/" />
        <Stat label="Projects" value={count(projects.data)} href="/app/projects/" />
        <Stat label="Members" value={members.data ? String(members.data.length) : "…"} href="/app/members/" />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card title="Recent activity" className="lg:col-span-2">
          {audit.isLoading ? (
            <Loading />
          ) : audit.error ? (
            <ErrorNotice error={audit.error} />
          ) : audit.data?.items.length ? (
            <ul className="space-y-3 text-sm">
              {audit.data.items.map((e) => (
                <li key={e.id} className="flex justify-between gap-4">
                  <span>
                    <span className="font-mono text-xs text-brand-700 dark:text-brand-100">{e.action}</span>{" "}
                    <span className="text-slate-500">{e.resource_type}</span>
                  </span>
                  <time className="shrink-0 text-xs text-slate-500">{fmtDate(e.occurred_at)}</time>
                </li>
              ))}
            </ul>
          ) : (
            <Empty title="No activity yet" />
          )}
        </Card>
        <Card title="Next steps">
          <ol className="list-decimal space-y-2 pl-4 text-sm text-slate-600 dark:text-slate-400">
            <li>
              <Link className="text-brand-600 hover:underline" href="/app/projects/">Create a project</Link> for an application you want to modernize.
            </li>
            <li>
              <Link className="text-brand-600 hover:underline" href="/app/members/">Invite your team</Link> and assign roles.
            </li>
            <li>Connecting repositories and cloud accounts arrives with the integrations hub (Phase 2).</li>
          </ol>
        </Card>
      </div>
    </>
  );
}

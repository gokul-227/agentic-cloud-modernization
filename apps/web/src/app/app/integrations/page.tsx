"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, Cloud, Code2, Copy, MessageSquare, Ticket, Activity } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, ErrorNotice, Loading, PageHeader, Table, Td, fmtDate } from "@/components/ui";
import { CloudConnect } from "@/components/cloud/CloudConnect";
import { API_URL, api, isTracker, needsReconnect, skippedSites, type Connector, type Integration, type Tracker } from "@/lib/api";
import { CLOUD_PROVIDERS, type CloudProvider } from "@/lib/cloud";
import type { SlackUserLink } from "@/lib/slack";

const CATEGORIES: { key: Connector["category"]; label: string; icon: typeof Bot }[] = [
  { key: "code", label: "Code", icon: Code2 },
  { key: "agent", label: "AI agents & IDEs", icon: Bot },
  { key: "chat", label: "Chat", icon: MessageSquare },
  { key: "tickets", label: "Tickets", icon: Ticket },
  { key: "cloud", label: "Cloud accounts", icon: Cloud },
  { key: "observability", label: "Observability", icon: Activity },
];
const STATUS = {
  available: { label: "Available", tone: "green" },
  needs_platform_setup: { label: "Awaiting app registration", tone: "amber" },
  planned: { label: "Planned", tone: "slate" },
} as const;

function McpSetup() {
  const [copied, setCopied] = useState(false);
  const snippet = JSON.stringify(
    { mcpServers: { "agentic-cloud-factory": { type: "http", url: `${API_URL}/mcp`, headers: { Authorization: "Bearer <your API key>" } } } },
    null,
    2,
  );
  return (
    <Card title="Connect your AI agent (MCP)">
      <p className="mb-3 text-sm text-slate-600 dark:text-slate-400">
        Claude, Cursor, VS Code and other MCP clients can list projects, start reviews and work through findings. Create an{" "}
        <Link className="text-brand-600 hover:underline" href="/app/api-keys/">API key</Link> (its role limits what the agent can do), then add:
      </p>
      <pre className="overflow-x-auto rounded-md bg-slate-900 p-3 text-xs text-slate-100">{snippet}</pre>
      <Button
        variant="secondary"
        className="mt-3"
        onClick={() => navigator.clipboard.writeText(snippet).then(() => setCopied(true))}
      >
        <Copy className="size-4" /> {copied ? "Copied" : "Copy configuration"}
      </Button>
    </Card>
  );
}

function MySlackLink() {
  const qc = useQueryClient();
  const links = useQuery({ queryKey: ["slack-link"], queryFn: () => api<SlackUserLink[]>("/api/v1/integrations/slack/link") });
  const unlink = useMutation({
    mutationFn: () => api("/api/v1/integrations/slack/link", { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["slack-link"] }),
  });
  return (
    <Card title="Your Slack link">
      {links.isLoading ? <Loading /> : !links.data?.length ? (
        <p className="text-sm text-slate-500">
          Not linked. Message the Slack bot (say <code>link</code>) to get a one-time link; the bot only runs commands for linked users.
        </p>
      ) : (
        <div className="flex items-center justify-between gap-4 text-sm">
          <span>
            {links.data.map((l) => `${l.slack_user_id}${l.workspace ? ` in ${l.workspace}` : ""}`).join(", ")} · the bot acts with your permissions
          </span>
          <Button variant="secondary" loading={unlink.isPending} onClick={() => unlink.mutate()}>Unlink</Button>
        </div>
      )}
      <ErrorNotice error={links.error ?? unlink.error} />
    </Card>
  );
}

export default function IntegrationsHub() {
  const qc = useQueryClient();
  const catalogue = useQuery({ queryKey: ["catalogue"], queryFn: () => api<Connector[]>("/api/v1/integrations/catalogue") });
  const installed = useQuery({ queryKey: ["integrations"], queryFn: () => api<Integration[]>("/api/v1/integrations") });
  const connectGithub = useMutation({
    mutationFn: () => api<{ url: string }>("/api/v1/integrations/github/install"),
    onSuccess: (d) => {
      window.location.href = d.url;
    },
  });
  const connectSlack = useMutation({
    mutationFn: () => api<{ url: string }>("/api/v1/integrations/slack/install"),
    onSuccess: (d) => {
      window.location.href = d.url;
    },
  });
  const connectTracker = useMutation({
    mutationFn: (provider: Tracker) => api<{ url: string }>(`/api/v1/integrations/${provider}/install`),
    onSuccess: (d) => {
      window.location.href = d.url;
    },
  });
  const params = typeof window !== "undefined" ? new URLSearchParams(window.location.search) : null;
  const disconnect = useMutation({
    mutationFn: (id: string) => api(`/api/v1/integrations/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["integrations"] }),
  });

  return (
    <>
      <PageHeader
        title="Integrations hub"
        description="Connect where your product lives. Every connection is read-only by default; anything that changes your systems needs an approval."
      />
      <div className="space-y-6">
        {params?.get("connected") && <p className="rounded-md bg-emerald-50 p-3 text-sm text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200">Connected {params.get("connected")}.</p>}
        {skippedSites(params).length > 0 && (
          <p role="alert" className="rounded-md bg-amber-50 p-3 text-sm text-amber-800 dark:bg-amber-950 dark:text-amber-200">
            Skipped {skippedSites(params).join(", ")}: already connected to another organization. Disconnect it there first, then reconnect here.
          </p>
        )}
        {params?.get("error") && <p className="rounded-md bg-red-50 p-3 text-sm text-red-800 dark:bg-red-950 dark:text-red-200">Connection failed: {params.get("error")?.replaceAll("_", " ")}.</p>}
        <ErrorNotice error={connectGithub.error ?? connectSlack.error ?? connectTracker.error} />
        <Card title="Connected">
          {installed.isLoading ? <Loading /> : !installed.data?.length ? (
            <p className="text-sm text-slate-500">
              Nothing connected yet. Uploads and public repositories need no connection: add them on a project.
            </p>
          ) : (
            <Table head={["Connector", "Account", "Status", "Connected", ""]}>
              {installed.data.map((i) => (
                <tr key={i.id}>
                  <Td>{i.provider}</Td>
                  <Td>{i.display_name}</Td>
                  <Td>
                    {needsReconnect(i) ? (
                      <span className="flex items-center gap-2">
                        <Badge tone="amber">Reconnect</Badge>
                        {isTracker(i.provider) && (
                          <Button variant="ghost" onClick={() => connectTracker.mutate(i.provider as Tracker)} disabled={connectTracker.isPending}>
                            Reconnect
                          </Button>
                        )}
                      </span>
                    ) : (
                      <Badge tone={i.status === "active" ? "green" : "amber"}>{i.status}</Badge>
                    )}
                  </Td>
                  <Td className="text-slate-500">{fmtDate(i.created_at)}</Td>
                  <Td className="text-right"><Button variant="ghost" onClick={() => disconnect.mutate(i.id)}>Disconnect</Button></Td>
                </tr>
              ))}
            </Table>
          )}
          <ErrorNotice error={installed.error ?? disconnect.error} />
        </Card>

        {installed.data?.some((i) => i.provider === "slack") && <MySlackLink />}

        <McpSetup />

        {catalogue.isLoading ? <Loading /> : (
          CATEGORIES.map(({ key, label, icon: Icon }) => {
            const items = catalogue.data?.filter((c) => c.category === key) ?? [];
            if (!items.length) return null;
            return (
              <section key={key}>
                <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-slate-500">
                  <Icon className="size-4" /> {label}
                </h2>
                <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                  {items.map((c) => (
                    <div key={c.key} className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
                      <div className="mb-2 flex items-center justify-between">
                        <span className="font-medium">{c.name}</span>
                        <span className="flex gap-1">
                          {c.extra?.verification === "unverified" && <Badge tone="amber">Unverified</Badge>}
                          <Badge tone={STATUS[c.status].tone}>{STATUS[c.status].label}</Badge>
                        </span>
                      </div>
                      <p className="text-sm text-slate-600 dark:text-slate-400">{c.description}</p>
                      {!!c.reads.length && <p className="mt-2 text-xs text-slate-500">Reads: {c.reads.join(", ")}</p>}
                      {!!c.actions.length && <p className="text-xs text-slate-500">Can: {c.actions.join(", ")}</p>}
                      {c.key === "github" && c.status === "available" && (
                        <Button className="mt-3" loading={connectGithub.isPending} onClick={() => connectGithub.mutate()}>Connect GitHub</Button>
                      )}
                      {c.key === "slack" && c.status === "available" && (
                        <Button className="mt-3" loading={connectSlack.isPending} onClick={() => connectSlack.mutate()}>Connect Slack</Button>
                      )}
                      {isTracker(c.key) && c.status === "available" && (
                        <Button
                          className="mt-3"
                          loading={connectTracker.isPending && connectTracker.variables === c.key}
                          onClick={() => connectTracker.mutate(c.key as Tracker)}
                        >
                          Connect {c.name}
                        </Button>
                      )}
                      {(CLOUD_PROVIDERS as readonly string[]).includes(c.key) && c.status === "available" && (
                        <CloudConnect provider={c.key as CloudProvider} />
                      )}
                      {c.key === "upload" || c.key === "public_git" ? (
                        <Link className="mt-3 inline-block text-sm text-brand-600 hover:underline" href="/app/projects/">Add on a project →</Link>
                      ) : null}
                    </div>
                  ))}
                </div>
              </section>
            );
          })
        )}
        <ErrorNotice error={catalogue.error} />
      </div>
    </>
  );
}

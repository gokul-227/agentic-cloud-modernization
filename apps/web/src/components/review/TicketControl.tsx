"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, ErrorNotice, Select } from "@/components/ui";
import {
  api,
  defaultIssueType,
  ticketRequest,
  type Finding,
  type FindingTicket,
  type Integration,
  type JiraIssueType,
  type Tracker,
  type TrackerTarget,
} from "@/lib/api";

/** Create a Jira/Linear ticket from a finding: tracker → project/team → (Jira) issue type. */
export function TicketControl({ f, trackers, tickets }: { f: Finding; trackers: Integration[]; tickets: FindingTicket[] }) {
  const qc = useQueryClient();
  const [integrationId, setIntegrationId] = useState("");
  const [target, setTarget] = useState("");
  const [issueType, setIssueType] = useState("");
  const integration = trackers.find((t) => t.id === integrationId);
  const targets = useQuery({
    queryKey: ["tracker-targets", integrationId],
    queryFn: () => api<TrackerTarget[]>(`/api/v1/integrations/${integrationId}/targets`),
    enabled: !!integration,
    staleTime: 300_000,
  });
  const isJira = integration?.provider === "jira";
  const issueTypes = useQuery({
    queryKey: ["jira-issue-types", integrationId, target],
    queryFn: () =>
      api<JiraIssueType[]>(`/api/v1/integrations/${integrationId}/targets/${encodeURIComponent(target)}/issue-types`),
    enabled: isJira && !!target,
    staleTime: 300_000,
  });
  const chosenType = issueType || (issueTypes.data ? defaultIssueType(issueTypes.data)?.name ?? "" : "");
  const create = useMutation({
    mutationFn: () =>
      api<FindingTicket>(`/api/v1/findings/${f.id}/ticket`, {
        method: "POST",
        body: ticketRequest(integration!.provider as Tracker, integrationId, target, isJira ? chosenType : undefined),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tickets", f.review_id] }),
  });
  const linked = new Set(tickets.map((t) => t.integration_id));
  const available = trackers.filter((t) => !linked.has(t.id));
  return (
    <div className="space-y-2">
      {tickets.map((t) => (
        <p key={t.id} className="text-xs">
          <span className="text-slate-500">{t.provider === "jira" ? "Jira" : "Linear"} ticket: </span>
          <a className="text-brand-600 hover:underline" href={t.url} target="_blank" rel="noreferrer">{t.external_key}</a>
        </p>
      ))}
      {available.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <Select
            aria-label="Tracker"
            value={integrationId}
            onChange={(e) => {
              setIntegrationId(e.target.value);
              setTarget("");
              setIssueType("");
            }}
          >
            <option value="">Create ticket in…</option>
            {available.map((t) => (
              <option key={t.id} value={t.id}>{t.provider === "jira" ? "Jira" : "Linear"} · {t.display_name}</option>
            ))}
          </Select>
          {integration && (
            <Select aria-label={integration.provider === "jira" ? "Jira project" : "Linear team"} value={target} onChange={(e) => {
              setTarget(e.target.value);
              setIssueType("");
            }}>
              <option value="">{targets.isLoading ? "Loading…" : integration.provider === "jira" ? "Project" : "Team"}</option>
              {targets.data?.map((t) => <option key={t.id} value={t.id}>{t.key ? `${t.key} — ${t.name}` : t.name}</option>)}
            </Select>
          )}
          {isJira && target && (
            <Select aria-label="Jira issue type" value={chosenType} onChange={(e) => setIssueType(e.target.value)}>
              {issueTypes.isLoading && <option value="">Loading…</option>}
              {issueTypes.data?.map((t) => <option key={t.id} value={t.name}>{t.name}</option>)}
            </Select>
          )}
          {integration && (
            <Button variant="secondary" disabled={!target || (isJira && !chosenType)} loading={create.isPending} onClick={() => create.mutate()}>
              Create ticket
            </Button>
          )}
        </div>
      )}
      <ErrorNotice error={targets.error ?? issueTypes.error ?? create.error} />
    </div>
  );
}

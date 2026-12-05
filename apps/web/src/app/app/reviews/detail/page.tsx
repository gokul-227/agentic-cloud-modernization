"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { Suspense, useMemo, useState } from "react";
import { statusTone } from "@/components/review/ProductReview";
import { Badge, Button, Card, Empty, ErrorNotice, Input, Loading, PageHeader, Select, fmtDate } from "@/components/ui";
import {
  AREAS,
  AREA_LABEL,
  api,
  isTracker,
  ticketRequest,
  type Area,
  type Finding,
  type FindingTicket,
  type Integration,
  type Project,
  type Review,
  type Tracker,
  type TrackerTarget,
} from "@/lib/api";
import { pullRequestOf, visibleAreas } from "@/lib/github";

const SEV_TONE = { critical: "red", high: "red", medium: "amber", low: "slate", info: "brand" } as const;

function scoreColor(v: number) {
  return v >= 80 ? "text-emerald-600" : v >= 50 ? "text-amber-600" : "text-red-600";
}

function TicketControl({ f, trackers, tickets }: { f: Finding; trackers: Integration[]; tickets: FindingTicket[] }) {
  const qc = useQueryClient();
  const [integrationId, setIntegrationId] = useState("");
  const [target, setTarget] = useState("");
  const integration = trackers.find((t) => t.id === integrationId);
  const targets = useQuery({
    queryKey: ["tracker-targets", integrationId],
    queryFn: () => api<TrackerTarget[]>(`/api/v1/integrations/${integrationId}/targets`),
    enabled: !!integration,
    staleTime: 300_000,
  });
  const create = useMutation({
    mutationFn: () =>
      api<FindingTicket>(`/api/v1/findings/${f.id}/ticket`, {
        method: "POST",
        body: ticketRequest(integration!.provider as Tracker, integrationId, target),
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
            }}
          >
            <option value="">Create ticket in…</option>
            {available.map((t) => (
              <option key={t.id} value={t.id}>{t.provider === "jira" ? "Jira" : "Linear"} · {t.display_name}</option>
            ))}
          </Select>
          {integration && (
            <Select aria-label={integration.provider === "jira" ? "Jira project" : "Linear team"} value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="">{targets.isLoading ? "Loading…" : integration.provider === "jira" ? "Project" : "Team"}</option>
              {targets.data?.map((t) => <option key={t.id} value={t.id}>{t.key ? `${t.key} — ${t.name}` : t.name}</option>)}
            </Select>
          )}
          {integration && (
            <Button variant="secondary" disabled={!target} loading={create.isPending} onClick={() => create.mutate()}>
              Create ticket
            </Button>
          )}
        </div>
      )}
      <ErrorNotice error={targets.error ?? create.error} />
    </div>
  );
}

function FindingCard({ f, trackers, tickets }: { f: Finding; trackers: Integration[]; tickets: FindingTicket[] }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const update = useMutation({
    mutationFn: (status: Finding["status"]) =>
      api<Finding>(`/api/v1/findings/${f.id}`, { method: "PATCH", body: { status, reason: reason || null } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["findings", f.review_id] }),
  });
  return (
    <li className="rounded-md border border-slate-200 p-4 dark:border-slate-800">
      <button className="flex w-full items-start gap-3 text-left" onClick={() => setOpen(!open)} aria-expanded={open}>
        <Badge tone={SEV_TONE[f.severity]}>{f.severity}</Badge>
        <span className="flex-1 font-medium">{f.title}</span>
        <span className="text-xs text-slate-500">{AREA_LABEL[f.area]}</span>
        {f.origin === "ai" && <Badge tone="brand">AI · {Math.round(f.confidence * 100)}%</Badge>}
        {f.status !== "open" && <Badge tone={f.status === "dismissed" ? "slate" : "green"}>{f.status}</Badge>}
        {tickets.length > 0 && <Badge tone="brand">{tickets.map((t) => t.external_key).join(", ")}</Badge>}
      </button>
      {open && (
        <div className="mt-3 space-y-3 text-sm">
          <p className="text-slate-700 dark:text-slate-300">{f.description}</p>
          <p>
            <span className="font-semibold">Recommendation: </span>
            {f.recommendation}
            {f.effort && <span className="ml-2 text-xs text-slate-500">Effort {f.effort}</span>}
          </p>
          {f.evidence.some((e) => e.path || e.url || e.source) && (
            <ul className="space-y-1 rounded bg-slate-50 p-2 font-mono text-xs dark:bg-slate-900">
              {f.evidence.map((e, i) =>
                e.url ? (
                  <li key={i}>
                    <a className="text-brand-600 hover:underline" href={e.url} target="_blank" rel="noreferrer">{e.id}</a>
                  </li>
                ) : e.path || e.source ? (
                  <li key={i}>
                    {e.path ?? e.source}
                    {e.line ? `:${e.line}` : ""}
                    {e.snippet ? <span className="text-slate-500"> — {e.snippet}</span> : null}
                  </li>
                ) : null,
              )}
            </ul>
          )}
          {f.status_reason && <p className="text-xs text-slate-500">Reason: {f.status_reason}</p>}
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="secondary" loading={update.isPending} onClick={() => update.mutate("accepted")}>Accept</Button>
            <Button variant="secondary" onClick={() => update.mutate("fixed")}>Mark fixed</Button>
            <Input placeholder="Reason for dismissing" value={reason} onChange={(e) => setReason(e.target.value)} className="max-w-xs" />
            <Button variant="ghost" onClick={() => update.mutate("dismissed")}>Dismiss</Button>
            {f.status !== "open" && <Button variant="ghost" onClick={() => update.mutate("open")}>Reopen</Button>}
          </div>
          <ErrorNotice error={update.error} />
          {(trackers.length > 0 || tickets.length > 0) && <TicketControl f={f} trackers={trackers} tickets={tickets} />}
        </div>
      )}
    </li>
  );
}

function Report() {
  const id = useSearchParams().get("id") ?? "";
  const review = useQuery({
    queryKey: ["review", id],
    queryFn: () => api<Review>(`/api/v1/reviews/${id}`),
    enabled: !!id,
    refetchInterval: (q) => (q.state.data && ["queued", "running"].includes(q.state.data.status) ? 2000 : false),
  });
  const done = review.data?.status === "completed";
  const findings = useQuery({
    queryKey: ["findings", id],
    queryFn: () => api<Finding[]>(`/api/v1/reviews/${id}/findings`),
    enabled: done,
  });
  const integrations = useQuery({
    queryKey: ["integrations"],
    queryFn: () => api<Integration[]>("/api/v1/integrations"),
    enabled: done,
  });
  const tickets = useQuery({
    queryKey: ["tickets", id],
    queryFn: () => api<FindingTicket[]>(`/api/v1/reviews/${id}/tickets`),
    enabled: done,
  });
  const trackers = useMemo(
    () => (integrations.data ?? []).filter((i) => isTracker(i.provider) && i.status === "active"),
    [integrations.data],
  );
  const project = useQuery({
    queryKey: ["project", review.data?.project_id],
    queryFn: () => api<Project>(`/api/v1/projects/${review.data!.project_id}`),
    enabled: !!review.data,
  });
  const [area, setArea] = useState<Area | "all">("all");
  const [status, setStatus] = useState("open");
  const shown = useMemo(
    () => (findings.data ?? []).filter((f) => (area === "all" || f.area === area) && (status === "all" || f.status === status)),
    [findings.data, area, status],
  );

  if (review.isLoading) return <Loading />;
  if (review.error || !review.data) return <ErrorNotice error={review.error ?? new Error("Review not found")} />;
  const r = review.data;
  const ai = r.profile.ai;
  const prof = r.profile as Record<string, unknown>;
  const pr = pullRequestOf(r.profile);
  const areas = visibleAreas(AREAS, r);

  return (
    <>
      <PageHeader
        title={`Product review${project.data ? ` — ${project.data.name}` : ""}`}
        description={`Started ${fmtDate(r.created_at)} · stage: ${r.product_stage} · cloud: ${r.target_cloud ?? "undecided"}`}
        actions={project.data && <Link className="text-sm text-brand-600 hover:underline" href={`/app/projects/detail/?id=${r.project_id}`}>Back to project</Link>}
      />
      {pr && (
        <p className="mb-4 text-sm">
          <a className="text-brand-600 hover:underline" href={pr.url} target="_blank" rel="noreferrer">
            Pull request #{pr.number} in {pr.repository}
          </a>
          {pr.title && <span className="text-slate-500"> — {pr.title}</span>}
          <span className="ml-2 text-xs text-slate-500">Only issues introduced in the changed files are listed.</span>
        </p>
      )}
      {r.status !== "completed" && (
        <Card>
          <div className="flex items-center gap-3">
            <Badge tone={statusTone(r.status)}>{r.status}</Badge>
            {r.stage && <span className="text-sm">{r.stage}…</span>}
            {r.error && <span className="text-sm text-red-600">{r.error}</span>}
          </div>
        </Card>
      )}
      {done && (
        <div className="space-y-6">
          <div className="grid gap-6 lg:grid-cols-3">
            <Card title="Overall health">
              <div className={clsx("text-5xl font-bold", r.overall_score != null && scoreColor(r.overall_score))}>
                {r.overall_score != null ? Math.round(r.overall_score) : "—"}
                <span className="text-lg text-slate-400">/100</span>
              </div>
              <p className="mt-2 text-xs text-slate-500">
                Average of the areas analysed. Each area starts at 100 and loses points per finding by severity.
              </p>
              <div className="mt-3 flex flex-wrap gap-1">
                {(["critical", "high", "medium", "low", "info"] as const).map((s) =>
                  r.finding_counts[s] ? <Badge key={s} tone={SEV_TONE[s]}>{r.finding_counts[s]} {s}</Badge> : null,
                )}
              </div>
            </Card>
            <Card title="Summary" className="lg:col-span-2">
              {r.summary ? <p className="text-sm leading-6">{r.summary}</p> : <p className="text-sm text-slate-500">No AI summary for this review.</p>}
              <dl className="mt-4 grid grid-cols-2 gap-2 text-xs text-slate-600 dark:text-slate-400 sm:grid-cols-4">
                <div><dt>Files analysed</dt><dd className="font-semibold">{r.coverage.files_analysed ?? 0}</dd></div>
                <div><dt>Lines of code</dt><dd className="font-semibold">{String(prof.lines_of_code ?? "—")}</dd></div>
                <div><dt>Dependencies checked</dt><dd className="font-semibold">{r.coverage.dependencies?.checked ? r.coverage.dependencies.pinned_dependencies : "no"}</dd></div>
                <div><dt>AI analysis</dt><dd className="font-semibold">{r.coverage.ai?.used ? r.coverage.ai.model : "not used"}</dd></div>
              </dl>
              {!r.coverage.ai?.used && r.coverage.ai?.reason && <p className="mt-2 text-xs text-amber-600">AI analysis unavailable: {r.coverage.ai.reason}</p>}
              {r.coverage.dependencies?.error && <p className="mt-1 text-xs text-amber-600">{r.coverage.dependencies.error}</p>}
            </Card>
          </div>

          <Card title="Scores by area">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-9">
              {areas.map((a) => {
                const v = r.scores[a];
                return (
                  <button
                    key={a}
                    onClick={() => setArea(area === a ? "all" : a)}
                    className={clsx("rounded-md border p-3 text-left", area === a ? "border-brand-600" : "border-slate-200 dark:border-slate-800")}
                  >
                    <div className="text-xs text-slate-500">{AREA_LABEL[a]}</div>
                    <div className={clsx("text-2xl font-semibold", v != null ? scoreColor(v) : "text-slate-400")}>{v ?? "—"}</div>
                    {v == null && <div className="text-[10px] text-slate-400">not analysed</div>}
                  </button>
                );
              })}
            </div>
          </Card>

          {ai?.target_architecture && (
            <Card title={`Recommended architecture — ${ai.target_architecture.cloud}`}>
              <p className="mb-3 text-sm">{ai.target_architecture.overview}</p>
              <div className="grid gap-3 md:grid-cols-2">
                {ai.target_architecture.components?.map((c) => (
                  <div key={c.name} className="rounded-md border border-slate-200 p-3 text-sm dark:border-slate-800">
                    <div className="font-medium">{c.name} <span className="text-brand-600">· {c.service}</span></div>
                    <div className="text-slate-600 dark:text-slate-400">{c.why}</div>
                  </div>
                ))}
              </div>
              {!!ai.target_architecture.migration_steps?.length && (
                <ol className="mt-4 list-decimal space-y-1 pl-5 text-sm">
                  {ai.target_architecture.migration_steps.map((s, i) => <li key={i}>{s}</li>)}
                </ol>
              )}
              <p className="mt-3 text-xs text-slate-500">AI-generated proposal. Validate with your architects before acting on it.</p>
            </Card>
          )}

          {!!ai?.requirements_refined?.length && (
            <Card title="Refined requirements">
              <ul className="list-disc space-y-1 pl-5 text-sm">
                {ai.requirements_refined.map((q, i) => <li key={i}>{q}</li>)}
              </ul>
            </Card>
          )}

          <Card
            title={`Findings (${shown.length})`}
            actions={
              <div className="flex gap-2">
                <Select value={area} onChange={(e) => setArea(e.target.value as Area | "all")} aria-label="Area">
                  <option value="all">All areas</option>
                  {areas.map((a) => <option key={a} value={a}>{AREA_LABEL[a]}</option>)}
                </Select>
                <Select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
                  <option value="open">Open</option>
                  <option value="accepted">Accepted</option>
                  <option value="fixed">Fixed</option>
                  <option value="dismissed">Dismissed</option>
                  <option value="all">All</option>
                </Select>
              </div>
            }
          >
            {findings.isLoading ? <Loading /> : !shown.length ? <Empty title="No findings match" /> : (
              <ul className="space-y-2">{shown.map((f) => (
                <FindingCard key={f.id} f={f} trackers={trackers} tickets={(tickets.data ?? []).filter((t) => t.finding_id === f.id)} />
              ))}</ul>
            )}
            <ErrorNotice error={findings.error} />
          </Card>
        </div>
      )}
    </>
  );
}

export default function ReviewDetail() {
  return (
    <Suspense fallback={<Loading />}>
      <Report />
    </Suspense>
  );
}

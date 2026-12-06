"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { Suspense, useMemo, useState } from "react";
import { Architecture } from "@/components/review/Architecture";
import { CloudOptions } from "@/components/review/CloudOptions";
import { CostEfficiency } from "@/components/review/CostEfficiency";
import { CoveragePanel } from "@/components/review/CoveragePanel";
import { statusTone } from "@/components/review/ProductReview";
import { ReportExport } from "@/components/review/ReportExport";
import { TicketControl } from "@/components/review/TicketControl";
import { Badge, Button, Card, Empty, ErrorNotice, Input, Loading, PageHeader, Select, fmtDate } from "@/components/ui";
import {
  AREAS,
  AREA_LABEL,
  api,
  cloudOptionsPending, narrativePending,
  isTracker,
  type Area,
  type Finding,
  type FindingTicket,
  type Integration,
  type Project,
  type Review,
} from "@/lib/api";
import { architectureView } from "@/lib/architecture";
import { cloudView } from "@/lib/cloudOptions";
import { costView } from "@/lib/costView";
import { pullRequestOf, visibleAreas } from "@/lib/github";
import { anyRetryPending, findingMeta, groupFindings, SEV_TONE, countsSummary } from "@/lib/reviewDetails";


function scoreColor(v: number) {
  return v >= 80 ? "text-emerald-600" : v >= 50 ? "text-amber-600" : "text-red-600";
}

function FindingCard({
  f,
  trackers,
  tickets,
  subFindings = [],
  allTickets = [],
}: {
  f: Finding;
  trackers: Integration[];
  tickets: FindingTicket[];
  subFindings?: Finding[];
  allTickets?: FindingTicket[];
}) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const meta = findingMeta(f);
  const grouped = meta.manifests.length > 0 || meta.advisories.length > 0;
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
        {meta.cwe.map((c) => <Badge key={c} tone="slate">{c}</Badge>)}
        {meta.evidenceCount > 1 && <span className="text-xs text-slate-500" title="Evidence merged from duplicate findings and locations">{meta.evidenceCount} evidence</span>}
        {f.origin === "ai" && <Badge tone="brand">AI · {Math.round(f.confidence * 100)}%</Badge>}
        {meta.needsVerification && <Badge tone="amber">needs verification</Badge>}
        {meta.aiContext.length > 0 && <span className="text-xs text-slate-500" title="AI findings merged into this one as duplicates">+AI context</span>}
        {f.status !== "open" && <Badge tone={f.status === "dismissed" ? "slate" : "green"}>{f.status}</Badge>}
        {tickets.length > 0 && <Badge tone="brand">{tickets.map((t) => t.external_key).join(", ")}</Badge>}
      </button>
      {open && (
        <div className="mt-3 space-y-3 text-sm">
          <p className="text-slate-700 dark:text-slate-300">{f.description}</p>
          {meta.needsVerification && (
            <p className="text-xs text-amber-700 dark:text-amber-300">
              Not counted in the score: {meta.needsVerification.reason ?? "no cited line shows this issue."}
              {meta.needsVerification.claimedSeverity && ` The AI rated it ${meta.needsVerification.claimedSeverity}.`}
            </p>
          )}
          {meta.aiContext.length > 0 && (
            <details>
              <summary className="cursor-pointer text-sm font-medium">AI review also noted ({meta.aiContext.length})</summary>
              <ul className="mt-1 space-y-1 pl-4 text-xs text-slate-600 dark:text-slate-400">
                {meta.aiContext.map((c, i) => (
                  <li key={i}>
                    <span className="font-medium">{c.title}</span>
                    {!c.verified && <span className="text-amber-600"> (location not verified)</span>}: {c.text}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {subFindings.length > 0 && (
            <details aria-label="Packages">
              <summary className="cursor-pointer text-sm font-medium">{subFindings.length} vulnerable package{subFindings.length === 1 ? "" : "s"}</summary>
              <ul className="mt-2 space-y-2">
                {subFindings.map((c) => (
                  <FindingCard key={c.id} f={c} trackers={trackers} tickets={allTickets.filter((t) => t.finding_id === c.id)} />
                ))}
              </ul>
            </details>
          )}
          {(meta.cwe.length > 0 || meta.owasp.length > 0) && (
            <div className="flex flex-wrap items-center gap-1" aria-label="Classification">
              {meta.cwe.map((c) => (
                <a key={c} href={`https://cwe.mitre.org/data/definitions/${c.replace(/\D/g, "")}.html`} target="_blank" rel="noreferrer" className="hover:underline">
                  <Badge tone="slate">{c}</Badge>
                </a>
              ))}
              {meta.owasp.map((o) => <Badge key={o} tone="amber">OWASP {o}</Badge>)}
            </div>
          )}
          {meta.isFlow && (
            <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 dark:border-emerald-900 dark:bg-emerald-950">
              <span className="font-semibold">How to fix: </span>
              {f.recommendation}
            </div>
          )}
          {grouped && (
            <div className="space-y-1">
              {meta.manifests.length > 0 && (
                <details>
                  <summary className="cursor-pointer text-sm font-medium">Pinned in {meta.manifests.length} manifest{meta.manifests.length === 1 ? "" : "s"}</summary>
                  <ul className="mt-1 space-y-0.5 pl-4 font-mono text-xs">{meta.manifests.map((m) => <li key={m}>{m}</li>)}</ul>
                </details>
              )}
              {meta.advisories.length > 0 && (
                <details>
                  <summary className="cursor-pointer text-sm font-medium">{meta.advisories.length} advisor{meta.advisories.length === 1 ? "y" : "ies"}</summary>
                  <ul className="mt-1 flex flex-wrap gap-2 pl-4 font-mono text-xs">
                    {meta.advisories.map((a) => (
                      <li key={a.id}>{a.url ? <a className="text-brand-600 hover:underline" href={a.url} target="_blank" rel="noreferrer">{a.id}</a> : a.id}</li>
                    ))}
                  </ul>
                </details>
              )}
            </div>
          )}
          {!meta.isFlow && <p>
            <span className="font-semibold">Recommendation: </span>
            {f.recommendation}
            {f.effort && <span className="ml-2 text-xs text-slate-500">Effort {f.effort}</span>}
          </p>}
          {!grouped && f.evidence.some((e) => e.path || e.url || e.source) && (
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
    refetchInterval: (q) =>
      q.state.data && ["queued", "running"].includes(q.state.data.status) ? 2000 : anyRetryPending(q.state.data) ? 30000 : false,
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
  const archView = architectureView(prof);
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
              {r.coverage.score_coverage && (
                <p className="mt-1 text-xs text-slate-500">
                  Covers {r.coverage.score_coverage.analysed} of {r.coverage.score_coverage.total} areas ({r.coverage.score_coverage.percent}%); areas not analysed are excluded, not counted as 100.
                </p>
              )}
              <div className="mt-3 flex flex-wrap gap-1">
                {countsSummary(r.finding_counts).severities.map(({ severity, count }) => (
                  <Badge key={severity} tone={SEV_TONE[severity]}>{count} {severity}</Badge>
                ))}
              </div>
              {countsSummary(r.finding_counts).extras.length > 0 && (
                <p className="mt-2 text-xs text-slate-500">Not in the counts above: {countsSummary(r.finding_counts).extras.join(", ")}.</p>
              )}
            </Card>
            <Card title="Summary" className="lg:col-span-2">
              {r.summary ? <p className="text-sm leading-6">{r.summary}</p> : <p className="text-sm text-slate-500">No AI summary for this review.</p>}
              <dl className="mt-4 grid grid-cols-2 gap-2 text-xs text-slate-600 dark:text-slate-400 sm:grid-cols-4">
                <div><dt>Files analysed</dt><dd className="font-semibold">{r.coverage.files_analysed ?? 0}</dd></div>
                <div><dt>Lines of code</dt><dd className="font-semibold">{String(prof.lines_of_code ?? "—")}</dd></div>
                <div><dt>Dependencies checked</dt><dd className="font-semibold">{r.coverage.dependencies?.checked ? r.coverage.dependencies.pinned_dependencies : "no"}</dd></div>
                <div><dt>AI analysis</dt><dd className="font-semibold">{r.coverage.ai?.used ? r.coverage.ai.model : "not used"}</dd></div>
              </dl>
              {cloudOptionsPending(r) && (
                <p className="mt-2 text-xs text-sky-700 dark:text-sky-300">
                  Cloud options are being generated, check back in a few minutes.
                </p>
              )}
              {r.coverage.ai?.partial && !cloudOptionsPending(r) && <p className="mt-2 text-xs text-amber-600">AI analysis partial: {r.coverage.ai.partial_reason}</p>}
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

          <CoveragePanel coverage={r.coverage} />

          {archView && <Architecture view={archView} narrativePending={narrativePending(review.data)} />}

          <CloudOptions view={cloudView(prof, r.target_cloud)} aiReason={r.coverage.ai?.used ? r.coverage.ai.partial_reason : r.coverage.ai?.reason} />

          <CostEfficiency view={costView(prof)} />

          {!!ai?.requirements_refined?.length && (
            <Card title={ai.requirements_basis === "inferred_from_code" ? "Inferred product capabilities" : "Refined requirements"}>
              {ai.requirements_basis === "inferred_from_code" && (
                <p className="mb-2 text-xs text-slate-500">Inferred from code (routes, models, pages). No requirements document was provided.</p>
              )}
              <ul className="list-disc space-y-1 pl-5 text-sm">
                {ai.requirements_refined.map((q, i) => <li key={i}>{q}</li>)}
              </ul>
            </Card>
          )}

          {!!r.profile.suggestions?.length && (
            <Card title={`Suggestions (${r.profile.suggestions.length})`}>
              <p className="mb-2 text-xs text-slate-500">Feature ideas from the AI review. They are not findings and do not affect the score.</p>
              <ul className="space-y-2 text-sm">
                {r.profile.suggestions.map((sg, i) => (
                  <li key={i} className="flex items-start gap-2">
                    <Badge tone={sg.kind === "new" ? "brand" : "slate"}>{sg.kind === "new" ? "new" : sg.kind === "build" ? "build plan" : "enhance"}</Badge>
                    <div className="flex-1">
                      <span className="font-medium">{sg.title}</span>
                      {sg.effort && <span className="ml-2 text-xs text-slate-500">Effort {sg.effort}</span>}
                      {sg.why && <p className="text-slate-600 dark:text-slate-400">{sg.why}</p>}
                    </div>
                  </li>
                ))}
              </ul>
            </Card>
          )}

          <ReportExport reviewId={r.id} />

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
              <ul className="space-y-2">{groupFindings(shown).map(({ finding: f, children }) => (
                <FindingCard
                  key={f.id}
                  f={f}
                  trackers={trackers}
                  tickets={(tickets.data ?? []).filter((t) => t.finding_id === f.id)}
                  subFindings={children}
                  allTickets={tickets.data ?? []}
                />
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

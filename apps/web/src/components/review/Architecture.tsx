"use client";

import clsx from "clsx";
import {
  Box, Brain, Clock, Cog, Database, Globe, HardDrive, Inbox, KeyRound, MemoryStick, Monitor, Network, Search, Server,
  Shuffle, SlidersHorizontal, Zap, type LucideIcon,
} from "lucide-react";
import { useMemo, useState } from "react";
import { MermaidDiagram } from "@/components/review/MermaidDiagram";
import { Badge, Card } from "@/components/ui";
import {
  STRATEGY_LABEL, existingResource, kindStyle, styleMermaid, truncationNotice, type ArchEvidence, type ArchitectureView,
} from "@/lib/architecture";
import { CLOUD_KEYS, CLOUD_NAME, type CloudKey } from "@/lib/cloudOptions";

type Tab = "current" | CloudKey;

const KIND_ICON: Record<string, LucideIcon> = {
  service: Server, frontend: Monitor, worker: Cog, function: Zap, cron: Clock, database: Database, cache: MemoryStick,
  storage: HardDrive, search: Search, queue: Inbox, ai: Brain, identity: KeyRound, config: SlidersHorizontal,
  network: Network, external: Globe, ingress: Shuffle,
};

function KindBadge({ kind }: { kind: string }) {
  const s = kindStyle(kind);
  const Icon = KIND_ICON[kind] ?? Box;
  return (
    <span className={clsx("inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-medium", s.badge)}>
      <Icon className="size-3" aria-hidden />
      {s.label}
    </span>
  );
}

const paths = (ev: ArchEvidence[]) => ev.map((e) => (e.env ? `${e.path} (${e.env})` : e.path)).join(", ");

function SideList({ title, hint, items }: { title: string; hint: string; items: { name: string; meta?: string; evidence: ArchEvidence[] }[] }) {
  if (!items.length) return null;
  return (
    <section aria-label={title}>
      <h4 className="mb-1 text-sm font-semibold">{title} <span className="font-normal text-slate-500">({items.length})</span></h4>
      <p className="mb-2 text-xs text-slate-500">{hint}</p>
      <ul className="space-y-1 text-xs">
        {items.map((it, i) => (
          <li key={`${it.name}-${i}`}>
            <span className="font-medium">{it.name}</span>
            {it.meta && <span className="text-slate-600 dark:text-slate-400"> · {it.meta}</span>}
            {!!it.evidence.length && <span className="ml-1 font-mono text-[11px] text-slate-500">{paths(it.evidence)}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

export function Architecture({ view, narrativePending = false }: { view: ArchitectureView; narrativePending?: boolean }) {
  const [tab, setTab] = useState<Tab>("current");
  const target = tab === "current" ? null : view.targets[tab];
  const names = new Map(view.nodes.map((n) => [n.id, n.name]));
  const tabs: Tab[] = ["current", ...CLOUD_KEYS.filter((k) => view.targets[k])];
  const notice = truncationNotice(view);
  const currentChart = useMemo(() => styleMermaid(view.currentMermaid, view.nodes, view.edges), [view]);
  const targetChart = useMemo(() => (target ? styleMermaid(target.mermaid, view.nodes, view.edges) : ""), [target, view]);
  const protocols = view.edges.filter((e) => e.protocol);
  return (
    <Card title="Architecture">
      {notice && (
        <p role="status" className="mb-3 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">
          {notice}
        </p>
      )}
      {view.demoHidden && (
        <p role="note" className="mb-3 text-xs text-slate-500">
          {view.demoHidden} (example, demo and sample manifests are not part of the product graph).
        </p>
      )}
      <div role="tablist" aria-label="Architecture view" className="mb-4 flex gap-1 border-b border-slate-200 dark:border-slate-800">
        {tabs.map((k) => (
          <button
            key={k}
            role="tab"
            aria-selected={tab === k}
            onClick={() => setTab(k)}
            className={clsx("-mb-px border-b-2 px-3 py-2 text-sm", tab === k ? "border-brand-600 font-semibold" : "border-transparent text-slate-500")}
          >
            {k === "current" ? (view.proposed ? "Proposed (from requirements)" : "Current") : `Target: ${CLOUD_NAME[k]}`}
          </button>
        ))}
      </div>

      {tab === "current" ? (
        <div className="space-y-4">
          {view.proposed && <p className="text-sm text-slate-600 dark:text-slate-400">No source code was provided: these components are proposed from the requirement text by rules, not detected.</p>}
          {currentChart && <MermaidDiagram chart={currentChart} label={view.proposed ? "Proposed architecture diagram" : "Current architecture diagram"} />}
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-slate-500">
                <tr>
                  <th className="py-1 pr-3">Component</th>
                  <th className="py-1 pr-3">Kind</th>
                  <th className="py-1 pr-3">Technology</th>
                  <th className="py-1 pr-3">Evidence</th>
                </tr>
              </thead>
              <tbody>
                {view.nodes.map((n) => (
                  <tr key={n.id} className="border-t border-slate-100 align-top dark:border-slate-800">
                    <td className="py-1 pr-3 font-medium">
                      {n.name}
                      {!!n.ports?.length && <span className="ml-1 text-slate-500">:{n.ports.join(", :")}</span>}
                    </td>
                    <td className="py-1 pr-3"><KindBadge kind={n.kind} /></td>
                    <td className="py-1 pr-3">
                      {n.tech}
                      {(n.language || n.protocol) && (
                        <span className="ml-1 inline-flex flex-wrap gap-1 align-middle">
                          {n.language && <Badge tone="slate"><span className="sr-only">Language: </span>{n.language}</Badge>}
                          {n.protocol && <Badge tone="brand"><span className="sr-only">Protocol: </span>{n.protocol}</Badge>}
                        </span>
                      )}
                    </td>
                    <td className="py-1 pr-3 font-mono text-[11px] text-slate-500">{paths(n.evidence)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!!view.auth.length && (
            <p className="text-sm">
              <span className="font-semibold">Authentication: </span>
              {view.auth.map((a) => a.approach).join("; ")}
            </p>
          )}
          {!!protocols.length && (
            <p className="text-sm">
              <span className="font-semibold">Protocols: </span>
              {protocols.map((e) => `${names.get(e.source) ?? e.source} → ${names.get(e.target) ?? e.target} (${e.protocol})`).join("; ")}
            </p>
          )}
          <div className="grid gap-4 md:grid-cols-2">
            <SideList
              title="Jobs"
              hint="One-off and scheduled jobs found in the configuration."
              items={view.jobs.map((j) => ({ name: j.name, meta: j.kind, evidence: j.evidence }))}
            />
            <SideList
              title="Tooling & tests (not migrated)"
              hint="Load generators and test harnesses; listed for completeness, not part of the target architecture."
              items={view.tooling.map((t) => ({ name: t.name, meta: t.reason, evidence: t.evidence }))}
            />
          </div>
        </div>
      ) : target ? (
        <div className="space-y-4">
          {target.platform && (
            <div className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-sm dark:border-slate-800 dark:bg-slate-900">
              <span className="font-semibold">Compute platform: </span>
              {target.platform}
              {view.platformReason && <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">{view.platformReason}</p>}
            </div>
          )}
          <MermaidDiagram chart={targetChart} label={`Target architecture on ${CLOUD_NAME[tab as CloudKey]}`} />
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-slate-500">
                <tr>
                  <th className="py-1 pr-3">Component</th>
                  <th className="py-1 pr-3">Today</th>
                  <th className="py-1 pr-3">{CLOUD_NAME[tab as CloudKey]} service</th>
                  <th className="py-1 pr-3">Default strategy</th>
                  <th className="py-1 pr-3">
                    AI suggestion <Badge tone="slate">AI</Badge>
                  </th>
                  <th className="py-1 pr-3">Evidence</th>
                </tr>
              </thead>
              <tbody>
                {target.rows.map((r) => {
                  const svc = existingResource(r.service, r.existing);
                  return (
                  <tr key={r.component} className={clsx("border-t border-slate-100 align-top dark:border-slate-800", svc.existing && "bg-emerald-50/50 dark:bg-emerald-950/30")}>
                    <td className="py-1 pr-3 font-medium">
                      {r.name}
                      <div className="mt-0.5"><KindBadge kind={r.kind} /></div>
                    </td>
                    <td className="py-1 pr-3">{r.current ?? <span className="text-slate-400">new</span>}</td>
                    <td className="py-1 pr-3">
                      {svc.existing && <Badge tone="green">Existing resource</Badge>} {svc.service}
                      {r.note && <div className="mt-0.5 text-slate-500">{r.note}</div>}
                    </td>
                    <td className="py-1 pr-3">{STRATEGY_LABEL[r.strategy] ?? r.strategy}</td>
                    <td className="py-1 pr-3">
                      {view.aiStrategies[r.component] ? (
                        STRATEGY_LABEL[view.aiStrategies[r.component]] ?? view.aiStrategies[r.component]
                      ) : (
                        <span className="text-slate-400">{narrativePending ? "pending" : "—"}</span>
                      )}
                    </td>
                    <td className="py-1 pr-3 font-mono text-[11px] text-slate-500">{r.evidence.join(", ")}</td>
                  </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
      <p className="mt-2 text-xs text-slate-500">
        Components, diagrams and service mapping are extracted from the sources by rules, without running the code or AI. Dotted
        arrows are inferred from dependencies or environment variable names; solid arrows are declared in configuration.
        Rows marked &quot;Existing resource&quot; are already declared on that cloud in your infrastructure code.
      </p>

      <div className="mt-6">
        <h4 className="mb-2 text-sm font-semibold">
          {view.proposed ? "Build phases" : "Migration phases"} {view.narrative && <Badge tone="slate">AI-generated</Badge>}
        </h4>
        {narrativePending && !view.narrative ? (
          <p className="text-sm text-slate-500" role="status">
            Migration plan is being generated… This page refreshes automatically.
          </p>
        ) : view.narrative ? (
          <div className="space-y-3 text-sm">
            {view.narrative.rationale && <p>{view.narrative.rationale}</p>}
            <ol className="list-decimal space-y-2 pl-5">
              {view.narrative.phases.map((p, i) => (
                <li key={i}>
                  <div className="font-medium">{p.name}</div>
                  <ul className="mt-1 space-y-1">
                    {p.components.map((c) => (
                      <li key={c.id}>
                        <Badge tone="brand">{STRATEGY_LABEL[c.strategy] ?? c.strategy}</Badge> {names.get(c.id) ?? c.id}
                        {c.why && <span className="text-slate-600 dark:text-slate-400"> — {c.why}</span>}
                      </li>
                    ))}
                  </ul>
                </li>
              ))}
            </ol>
            {!!view.narrative.risks.length && (
              <div>
                <h5 className="mb-1 text-xs font-semibold uppercase text-slate-500">Risks</h5>
                <ul className="list-disc space-y-1 pl-5">{view.narrative.risks.map((r, i) => <li key={i}>{r}</li>)}</ul>
              </div>
            )}
            <p className="text-xs text-slate-500">AI-generated plan over the extracted component graph. Validate with your architects.</p>
          </div>
        ) : (
          <p className="text-sm text-slate-500">
            No AI migration plan for this review{view.narrativeUnavailable ? ` (${view.narrativeUnavailable})` : ""}. Default strategies are shown in each target tab.
          </p>
        )}
      </div>
    </Card>
  );
}

"use client";

import clsx from "clsx";
import { useState } from "react";
import { MermaidDiagram } from "@/components/review/MermaidDiagram";
import { Badge, Card } from "@/components/ui";
import { STRATEGY_LABEL, truncationNotice, type ArchitectureView } from "@/lib/architecture";
import { CLOUD_KEYS, CLOUD_NAME, type CloudKey } from "@/lib/cloudOptions";

type Tab = "current" | CloudKey;

export function Architecture({ view, narrativePending = false }: { view: ArchitectureView; narrativePending?: boolean }) {
  const [tab, setTab] = useState<Tab>("current");
  const target = tab === "current" ? null : view.targets[tab];
  const names = new Map(view.nodes.map((n) => [n.id, n.name]));
  const tabs: Tab[] = ["current", ...CLOUD_KEYS.filter((k) => view.targets[k])];
  const notice = truncationNotice(view);
  return (
    <Card title="Architecture">
      {notice && (
        <p role="status" className="mb-3 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">
          {notice}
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
            {k === "current" ? "Current" : `Target: ${CLOUD_NAME[k]}`}
          </button>
        ))}
      </div>

      {tab === "current" ? (
        <div className="space-y-4">
          {view.currentMermaid && <MermaidDiagram chart={view.currentMermaid} label="Current architecture diagram" />}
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
                    <td className="py-1 pr-3">{n.kind}</td>
                    <td className="py-1 pr-3">{n.tech}</td>
                    <td className="py-1 pr-3 font-mono text-[11px] text-slate-500">
                      {n.evidence.map((e) => (e.env ? `${e.path} (${e.env})` : e.path)).join(", ")}
                    </td>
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
        </div>
      ) : target ? (
        <div className="space-y-4">
          <MermaidDiagram chart={target.mermaid} label={`Target architecture on ${CLOUD_NAME[tab as CloudKey]}`} />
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
                {target.rows.map((r) => (
                  <tr key={r.component} className="border-t border-slate-100 align-top dark:border-slate-800">
                    <td className="py-1 pr-3 font-medium">{r.name}</td>
                    <td className="py-1 pr-3">{r.current}</td>
                    <td className="py-1 pr-3">{r.service}</td>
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
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
      <p className="mt-2 text-xs text-slate-500">
        Components, diagrams and service mapping are extracted from the sources by rules, without running the code or AI. Dotted
        arrows are inferred from dependencies or environment variable names; solid arrows are declared in configuration.
      </p>

      <div className="mt-6">
        <h4 className="mb-2 text-sm font-semibold">
          Migration phases {view.narrative && <Badge tone="slate">AI-generated</Badge>}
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

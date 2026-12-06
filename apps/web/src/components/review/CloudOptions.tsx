"use client";

import clsx from "clsx";
import { useState } from "react";
import { Badge, Card } from "@/components/ui";
import { CLOUD_KEYS, CLOUD_NAME, COST_LABEL, recommendationCopy, type CloudKey, type CloudOption, type CloudView, type Ranking } from "@/lib/cloudOptions";

function List({ title, items }: { title: string; items?: string[] }) {
  if (!items?.length) return null;
  return (
    <div>
      <h4 className="mb-1 text-xs font-semibold uppercase text-slate-500">{title}</h4>
      <ul className="list-disc space-y-1 pl-5 text-sm">{items.map((s, i) => <li key={i}>{s}</li>)}</ul>
    </div>
  );
}

function OptionBody({ o }: { o: CloudOption }) {
  return (
    <div className="space-y-4">
      <p className="text-sm">{o.overview}</p>
      {o.relative_cost?.level && (
        <p className="text-sm">
          <Badge tone={o.relative_cost.level === "lower" ? "green" : o.relative_cost.level === "higher" ? "amber" : "slate"}>
            {COST_LABEL[o.relative_cost.level]}
          </Badge>
          {o.relative_cost.reasoning && <span className="ml-2 text-slate-600 dark:text-slate-400">{o.relative_cost.reasoning}</span>}
        </p>
      )}
      {!!o.components.length && (
        <div className="grid gap-3 md:grid-cols-2">
          {o.components.map((c, i) => (
            <div key={`${c.name}-${i}`} className="rounded-md border border-slate-200 p-3 text-sm dark:border-slate-800">
              <div className="font-medium">{c.name} <span className="text-brand-600">· {c.service}</span></div>
              <div className="text-slate-600 dark:text-slate-400">{c.why}</div>
            </div>
          ))}
        </div>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        <List title="Strengths" items={o.strengths} />
        <List title="Trade-offs" items={o.trade_offs} />
      </div>
      {!!o.migration_steps.length && (
        <div>
          <h4 className="mb-1 text-xs font-semibold uppercase text-slate-500">Migration steps</h4>
          <ol className="list-decimal space-y-1 pl-5 text-sm">{o.migration_steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
        </div>
      )}
    </div>
  );
}

function RankingPanel({ ranking, showCosts }: { ranking: Ranking; showCosts: boolean }) {
  return (
    <details className="mb-4 rounded-md border border-slate-200 p-3 text-sm dark:border-slate-800" open={showCosts}>
      <summary className="cursor-pointer font-semibold">
        Evidence ranking (rule-based{ranking.confidence ? `, ${ranking.confidence} confidence` : ""})
      </summary>
      <ol className="mt-2 space-y-2">
        {ranking.ranked.map((r) => (
          <li key={r.cloud}>
            <div className="font-medium">
              {CLOUD_NAME[r.cloud]} <span className="text-slate-500">score {r.score}</span>
              {ranking.invested.includes(r.cloud) && <Badge tone="brand">Existing investment</Badge>}
              {showCosts && ranking.costs[r.cloud] && (
                <Badge tone={ranking.costs[r.cloud]!.level === "lower" ? "green" : ranking.costs[r.cloud]!.level === "higher" ? "amber" : "slate"}>
                  {COST_LABEL[ranking.costs[r.cloud]!.level]}
                </Badge>
              )}
            </div>
            {r.signals.length ? (
              <ul className="list-disc pl-5 text-slate-600 dark:text-slate-400">
                {r.signals.map((s) => <li key={s.id}>{s.detail}</li>)}
              </ul>
            ) : (
              <p className="text-slate-500">No signals.</p>
            )}
            {showCosts && ranking.costs[r.cloud]?.reasoning && <p className="text-xs text-slate-500">{ranking.costs[r.cloud]!.reasoning}</p>}
          </li>
        ))}
      </ol>
      {!!ranking.notes.length && <ul className="mt-2 list-disc pl-5 text-xs text-slate-500">{ranking.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
    </details>
  );
}

export function CloudOptions({ view, aiReason }: { view: CloudView; aiReason?: string | null }) {
  const [tab, setTab] = useState<CloudKey>(view.initial);
  const hasOptions = Object.keys(view.options).length > 0;
  if (!hasOptions && !view.legacy && !view.mapping.length && !view.ranking) return null;
  const current = view.options[tab];
  const copy = recommendationCopy(view);
  return (
    <Card title="Cloud options">
      {hasOptions ? (
        <>
          {copy && (
            <div className="mb-3 space-y-1 text-sm">
              <p>
                <span className="font-semibold">{copy.heading}</span> {view.lowConfidence && <Badge tone="amber">Low confidence</Badge>} {copy.reason}
              </p>
              {copy.note && <p className="text-slate-600 dark:text-slate-400">{copy.note}</p>}
            </div>
          )}
          {view.ranking && <RankingPanel ranking={view.ranking} showCosts={false} />}
          <div role="tablist" aria-label="Cloud provider" className="mb-4 flex gap-1 border-b border-slate-200 dark:border-slate-800">
            {CLOUD_KEYS.map((k) => (
              <button
                key={k}
                role="tab"
                aria-selected={tab === k}
                onClick={() => setTab(k)}
                className={clsx(
                  "-mb-px flex items-center gap-2 border-b-2 px-3 py-2 text-sm",
                  tab === k ? "border-brand-600 font-semibold" : "border-transparent text-slate-500",
                )}
              >
                {CLOUD_NAME[k]}
                {view.recommended === k && <Badge tone="green">Recommended</Badge>}
                {view.preferred === k && <Badge tone="brand">Your preference</Badge>}
              </button>
            ))}
          </div>
          {current ? <OptionBody o={current} /> : <p className="text-sm text-slate-500">No proposal for {CLOUD_NAME[tab]} in this review.</p>}
          <p className="mt-3 text-xs text-slate-500">
            AI-generated proposal{view.ranking ? "; the recommended cloud and relative cost levels are checked against the rule-based ranking" : ""}. Costs are relative guidance only, not quotes. Validate with your architects before acting on it.
          </p>
        </>
      ) : view.legacy ? (
        <>
          <h3 className="mb-2 text-sm font-semibold">Recommended architecture — {view.legacy.cloud}</h3>
          <OptionBody o={{ ...view.legacy, components: view.legacy.components ?? [], migration_steps: view.legacy.migration_steps ?? [] }} />
          <p className="mt-3 text-xs text-slate-500">AI-generated proposal. Validate with your architects before acting on it.</p>
        </>
      ) : (
        <>
          <p className="mb-3 text-sm text-amber-600">
            AI cloud proposals are not available for this review{aiReason ? `: ${aiReason}` : "."} The ranking and service mapping below are computed without AI.
          </p>
          {copy && (
            <p className="mb-3 text-sm">
              <span className="font-semibold">{copy.heading}</span> {view.lowConfidence && <Badge tone="amber">Low confidence</Badge>} {copy.reason ?? copy.note}
            </p>
          )}
          {view.ranking && <RankingPanel ranking={view.ranking} showCosts />}
        </>
      )}
      {!!view.mapping.length && (
        <div className="mt-6 overflow-x-auto">
          <h4 className="mb-2 text-sm font-semibold">Service mapping (deterministic)</h4>
          <table className="w-full text-left text-xs">
            <thead className="text-slate-500">
              <tr>
                <th className="py-1 pr-3">Capability</th>
                {CLOUD_KEYS.map((k) => <th key={k} className={clsx("py-1 pr-3", k === tab && hasOptions && "text-brand-600")}>{CLOUD_NAME[k]}</th>)}
              </tr>
            </thead>
            <tbody>
              {view.mapping.map((r) => (
                <tr key={r.key} className="border-t border-slate-100 align-top dark:border-slate-800">
                  <td className="py-1 pr-3">
                    <div className="font-medium">{r.capability}</div>
                    <div className="text-slate-500">{r.basis === "detected" ? `detected: ${r.detected_from}` : `baseline: ${r.detected_from}`}</div>
                  </td>
                  {CLOUD_KEYS.map((k) => <td key={k} className="py-1 pr-3">{r[k]}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-xs text-slate-500">Rule-based mapping from the detected stack to each cloud&apos;s managed services; not AI-generated.</p>
        </div>
      )}
    </Card>
  );
}

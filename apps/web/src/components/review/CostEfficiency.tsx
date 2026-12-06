"use client";

import clsx from "clsx";
import { useState } from "react";
import { Badge, Card } from "@/components/ui";
import { COST_CLOUDS, type CostCloud, type CostView } from "@/lib/costView";

const CLOUD_NAME: Record<CostCloud, string> = { aws: "AWS", azure: "Azure", gcp: "Google Cloud" };
const IMPACT_TONE = { high: "red", medium: "amber", low: "slate" } as const;
const LEVEL_TONE: Record<string, "green" | "slate" | "amber"> = { lower: "green", similar: "slate", higher: "amber" };

/** Cost drivers, optimisation opportunities and per-cloud pricing-model guidance. Relative levels only, no prices. */
export function CostEfficiency({ view }: { view: CostView | null }) {
  const [cloud, setCloud] = useState<CostCloud>("aws");
  if (!view) return null;
  const pricing = view.pricing[cloud];
  const rel = view.byCloud[cloud];
  const fromRequirements = view.source === "requirements";
  return (
    <Card title="Cost & efficiency">
      <p className="mb-4 text-xs text-slate-500">
        {fromRequirements
          ? "From the proposed architecture for the requirements. Shows cost drivers and relative cost per cloud; no prices are estimated."
          : "Static analysis of infrastructure, manifests and architecture. Shows cost drivers and relative impact; no prices are estimated."}
      </p>
      {!!view.drivers.length && (
        <section aria-label="Cost drivers" className="mb-5">
          <h4 className="mb-2 text-sm font-semibold">Cost drivers</h4>
          <ul className="flex flex-wrap gap-2 text-sm">
            {view.drivers.map((d, i) => (
              <li key={i} className="rounded-md border border-slate-200 px-2 py-1 dark:border-slate-800">
                {d.driver} <span className="text-slate-500">× {d.count}</span>{" "}
                <Badge tone={d.level === "usage" ? "green" : "slate"}>{d.level === "usage" ? "usage-based" : "always-on"}</Badge>
              </li>
            ))}
          </ul>
        </section>
      )}
      <section aria-label="Optimisation opportunities" className="mb-5">
        <h4 className="mb-2 text-sm font-semibold">Opportunities ({view.opportunities.length})</h4>
        {!view.opportunities.length ? (
          <p className="text-sm text-slate-500">No cost optimisation opportunities detected.</p>
        ) : (
          <ul className="space-y-3">
            {view.opportunities.map((o) => (
              <li key={o.rule_id || o.title} className="rounded-md border border-slate-200 p-3 text-sm dark:border-slate-800">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{o.title}</span>
                  <Badge tone={IMPACT_TONE[o.impact]}>{o.impact} impact</Badge>
                  {o.effort && <Badge>effort {o.effort}</Badge>}
                </div>
                <p className="mt-1 text-slate-600 dark:text-slate-400">{o.description}</p>
                <p className="mt-1">{o.recommendation}</p>
                {o.clouds[cloud] && (
                  <p className="mt-1 text-slate-600 dark:text-slate-400">
                    <span className="font-medium">{CLOUD_NAME[cloud]}:</span> {o.clouds[cloud]}
                  </p>
                )}
                {!!o.evidence.length && (
                  <ul className="mt-2 space-y-0.5 font-mono text-xs text-slate-500">
                    {o.evidence.slice(0, 5).map((e, i) => (
                      <li key={i}>
                        {e.path}
                        {e.line ? `:${e.line}` : ""}
                        {e.detail ? ` · ${e.detail}` : ""}
                      </li>
                    ))}
                    {o.occurrences > 5 && <li>… {o.occurrences - 5} more</li>}
                  </ul>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-label="Pricing models per cloud">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <h4 className="text-sm font-semibold">Pricing models</h4>
          {COST_CLOUDS.map((c) => (
            <button
              key={c}
              type="button"
              onClick={() => setCloud(c)}
              aria-pressed={cloud === c}
              className={clsx("rounded-md border px-2 py-0.5 text-xs", cloud === c ? "border-brand-600 text-brand-600" : "border-slate-200 dark:border-slate-800")}
            >
              {CLOUD_NAME[c]}
            </button>
          ))}
        </div>
        {rel && (
          <div aria-label={`Relative cost on ${CLOUD_NAME[cloud]}`} className="mb-3 text-sm">
            <span className="font-medium">Relative cost:</span> <Badge tone={LEVEL_TONE[rel.level] ?? "slate"}>{rel.level}</Badge>
            {!!rel.drivers.length && (
              <ul className="mt-1 list-disc pl-5 text-slate-600 dark:text-slate-400">
                {rel.drivers.map((d, i) => (
                  <li key={i}>
                    <span className="font-medium">{d.driver}</span> ({d.effect}): {d.detail}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
        {!pricing.length ? (
          <p className="text-sm text-slate-500">No mapped services for {CLOUD_NAME[cloud]}.</p>
        ) : (
          <ul className="space-y-2 text-sm">
            {pricing.map((p, i) => (
              <li key={i}>
                <span className="font-medium">{p.name}</span> <span className="text-brand-600">· {p.service}</span>
                <div className="text-slate-600 dark:text-slate-400">{p.pricing}</div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </Card>
  );
}

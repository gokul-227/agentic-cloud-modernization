"use client";

import { useEffect, useState } from "react";
import { Badge, Card } from "@/components/ui";
import type { Review } from "@/lib/api";
import { aiSteps, countdown, excludedRows, type StepState } from "@/lib/reviewDetails";

const STATE: Record<StepState, { tone: "green" | "amber" | "red" | "slate"; label: string }> = {
  done: { tone: "green", label: "Done" },
  pending: { tone: "amber", label: "Retry pending" },
  failed: { tone: "red", label: "Failed" },
  unavailable: { tone: "slate", label: "Not run" },
};

/** What was analysed: excluded files by reason and AI status per step, with live retry countdowns. */
export function CoveragePanel({ coverage }: { coverage: Review["coverage"] }) {
  const steps = aiSteps(coverage.ai);
  const excluded = excludedRows(coverage.excluded);
  const ticking = steps.some((s) => s.state === "pending" && s.retry?.next_attempt_at);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!ticking) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [ticking]);

  return (
    <Card title="Coverage">
      <div className="grid gap-6 md:grid-cols-2">
        <section aria-label="AI analysis steps">
          <h4 className="mb-2 text-sm font-semibold">AI analysis {coverage.ai?.model && <span className="font-normal text-slate-500">· {coverage.ai.model}</span>}</h4>
          {!steps.length ? (
            <p className="text-sm text-slate-500">No AI status recorded.</p>
          ) : (
            <ul className="space-y-2 text-sm">
              {steps.map((s) => {
                const when = s.state === "pending" ? countdown(s.retry?.next_attempt_at, now) : null;
                return (
                  <li key={s.key} className="flex flex-wrap items-baseline gap-2">
                    <span className="min-w-40 font-medium">{s.label}</span>
                    <Badge tone={STATE[s.state].tone}>{STATE[s.state].label}</Badge>
                    {s.retry && s.state === "pending" && (
                      <span className="text-xs text-slate-600 dark:text-slate-400">
                        attempt {s.retry.attempts + 1}
                        {s.retry.max_attempts ? ` of ${s.retry.max_attempts}` : ""}
                        {when && <> · next try <span aria-live="off">{when}</span></>}
                      </span>
                    )}
                    {s.model && s.state === "done" && <span className="text-xs text-slate-500">{s.model}</span>}
                    {s.detail && <span className="text-xs text-slate-500">{s.detail}</span>}
                    {s.retry?.last_error && s.state !== "done" && (
                      <span className="w-full truncate text-xs text-slate-500" title={s.retry.last_error}>Last error: {s.retry.last_error}</span>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
          {steps.some((s) => s.state === "pending") && (
            <p className="mt-2 text-xs text-slate-500" role="status">Retries run in the background; this page refreshes every 30 seconds.</p>
          )}
        </section>
        <section aria-label="Excluded files">
          <h4 className="mb-2 text-sm font-semibold">
            Excluded from code rules <span className="font-normal text-slate-500">({coverage.excluded?.excluded_files ?? 0} files)</span>
          </h4>
          {excluded.length ? (
            <table className="w-full text-left text-xs">
              <thead className="sr-only">
                <tr><th>Reason</th><th>Files</th></tr>
              </thead>
              <tbody>
                {excluded.map((r) => (
                  <tr key={r.reason} className="border-t border-slate-100 dark:border-slate-800">
                    <td className="py-1 pr-3">{r.label}</td>
                    <td className="py-1 text-right font-semibold tabular-nums">{r.count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p className="text-sm text-slate-500">No files excluded.</p>
          )}
          {!!coverage.excluded?.skipped_at_load && (
            <p className="mt-2 text-xs text-slate-500">{coverage.excluded.skipped_at_load} files skipped at load (binary, oversized or ignored paths).</p>
          )}
        </section>
      </div>
    </Card>
  );
}

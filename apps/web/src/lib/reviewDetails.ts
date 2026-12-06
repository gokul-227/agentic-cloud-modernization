/** Pure helpers for the review report: finding metadata and coverage / AI step status. */
import type { CloudRetry, Evidence, Finding, FindingCounts, Review } from "@/lib/api";

const uniq = (xs: (string | undefined)[]) => [...new Set(xs.filter((x): x is string => !!x))];

export type FindingMeta = {
  /** CWE ids (e.g. CWE-89) from flow.* evidence. */
  cwe: string[];
  /** OWASP Top 10 categories (e.g. "A03:2021 Injection"). */
  owasp: string[];
  isFlow: boolean;
  /** Grouped dependency finding: manifests the package is pinned in, and its advisories. */
  manifests: string[];
  advisories: { id: string; url?: string }[];
  /** Evidence items on the finding (evidence of duplicate findings is merged into the kept one). */
  evidenceCount: number;
  /** AI findings folded into this one as duplicates (their text is extra context). */
  aiContext: { title: string; text: string; verified: boolean }[];
  /** AI claim without a cited line that shows it: downgraded to info, not scored. */
  needsVerification: { claimedSeverity?: string; reason?: string } | null;
};

export function findingMeta(f: Pick<Finding, "rule_id" | "evidence">): FindingMeta {
  const ev: Evidence[] = Array.isArray(f.evidence) ? f.evidence : [];
  const isDep = f.rule_id.startsWith("dep.");
  return {
    cwe: uniq(ev.map((e) => e.cwe)),
    owasp: uniq(ev.map((e) => e.owasp)),
    isFlow: f.rule_id.startsWith("flow."),
    manifests: isDep ? uniq(ev.filter((e) => e.type === "code").map((e) => e.path)) : [],
    advisories: isDep ? ev.filter((e) => e.type === "advisory" && e.id).map((e) => ({ id: e.id!, url: e.url })) : [],
    evidenceCount: ev.filter((e) => e.type !== "ai_context" && e.type !== "needs_verification").length,
    aiContext: ev
      .filter((e) => e.type === "ai_context")
      .map((e) => ({ title: e.title ?? "", text: e.text ?? "", verified: e.verified !== false })),
    needsVerification: (() => {
      const nv = ev.find((e) => e.type === "needs_verification");
      return nv ? { claimedSeverity: nv.claimed_severity, reason: nv.reason } : null;
    })(),
  };
}

export const DEP_ROLLUP = "dep.rollup";

export type FindingGroup<F> = { finding: F; children: F[] };

/** Nest per-package dependency findings (dep.*) under the "Vulnerable dependencies" roll-up when it is
 * in the list; everything else (and dep.* findings without a roll-up) stays top level, in order. */
export function groupFindings<F extends Pick<Finding, "rule_id">>(findings: F[]): FindingGroup<F>[] {
  const rollup = findings.find((f) => f.rule_id === DEP_ROLLUP);
  const isChild = (f: F) => !!rollup && f.rule_id.startsWith("dep.") && f.rule_id !== DEP_ROLLUP;
  return findings
    .filter((f) => !isChild(f))
    .map((f) => ({ finding: f, children: f === rollup ? findings.filter(isChild) : [] }));
}

export type StepState = "done" | "pending" | "failed" | "unavailable";
export type AiStep = { key: "summary" | "cloud" | "plan"; label: string; state: StepState; retry?: CloudRetry; detail?: string; model?: string };
type AiCoverage = NonNullable<Review["coverage"]["ai"]>;

function fromRetry(retry: CloudRetry | undefined, used: boolean): StepState {
  if (!retry) return used ? "done" : "unavailable";
  if (retry.pending) return "pending";
  return retry.succeeded ? "done" : "failed";
}

/** AI status per step: summary/findings (review_retry), cloud options (cloud_retry), migration plan (narrative_retry). */
export function aiSteps(ai: AiCoverage | undefined): AiStep[] {
  if (!ai) return [];
  const used = !!ai.used;
  const waits = !!ai.cloud_retry?.waiting_for;
  const steps: AiStep[] = [
    { key: "summary", label: "Summary & AI findings", state: fromRetry(ai.review_retry, used), retry: ai.review_retry },
    {
      key: "cloud",
      label: "Cloud options",
      state: waits ? (ai.cloud_retry!.pending ? "pending" : fromRetry(ai.review_retry, used)) : fromRetry(ai.cloud_retry, used),
      retry: waits ? undefined : ai.cloud_retry,
      detail: waits && ai.cloud_retry!.pending ? "runs again with the summary retry" : undefined,
    },
    {
      key: "plan",
      label: "Migration plan",
      state: ai.narrative_retry ? fromRetry(ai.narrative_retry, used) : waits && ai.cloud_retry!.pending ? "pending" : used ? "done" : "unavailable",
      retry: ai.narrative_retry,
      detail: !ai.narrative_retry && waits && ai.cloud_retry!.pending ? "runs again with the summary retry" : undefined,
    },
  ];
  const models = ai.models ?? {};
  steps[0].model = models.summary;
  steps[1].model = models.cloud_options;
  steps[2].model = models.narrative;
  if (!used && ai.reason) for (const s of steps) if (s.state === "unavailable") s.detail = ai.reason;
  return steps;
}

/** True while any background AI retry is scheduled for a completed review. */
export function anyRetryPending(r: Pick<Review, "status" | "coverage"> | undefined): boolean {
  const ai = r?.coverage?.ai;
  return !!r && r.status === "completed" && !!(ai?.review_retry?.pending || ai?.cloud_retry?.pending || ai?.narrative_retry?.pending);
}

/** "in 2m 05s" / "any moment now" for a retry's next_attempt_at; null without a valid time. */
export function countdown(nextAt: string | undefined, now: number): string | null {
  if (!nextAt) return null;
  const t = Date.parse(nextAt);
  if (Number.isNaN(t)) return null;
  const s = Math.round((t - now) / 1000);
  if (s <= 0) return "any moment now";
  const m = Math.floor(s / 60);
  return m ? `in ${m}m ${String(s % 60).padStart(2, "0")}s` : `in ${s}s`;
}

export const EXCLUDE_REASON_LABEL: Record<string, string> = {
  lockfile: "Lock files",
  vendored: "Vendored / third-party",
  minified: "Minified bundles",
  generated: "Generated code",
};

/** Excluded file counts by reason, largest first, with readable labels. */
export function excludedRows(ex: { by_reason?: Record<string, number> } | undefined): { reason: string; label: string; count: number }[] {
  return Object.entries(ex?.by_reason ?? {})
    .filter(([, n]) => typeof n === "number" && n > 0)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([reason, count]) => ({
      reason,
      count,
      label: EXCLUDE_REASON_LABEL[reason] ?? reason.replace(/[_-]/g, " ").replace(/^./, (c) => c.toUpperCase()),
    }));
}

export const SEVERITY_ORDER = ["critical", "high", "medium", "low", "info"] as const;
export type Severity = (typeof SEVERITY_ORDER)[number];
export const SEV_TONE = { critical: "red", high: "red", medium: "amber", low: "slate", info: "brand" } as const;

/** Non-zero severity counts (roll-up children and unverified claims already excluded by the API) and a
 * short note for the separately counted items. */
export function countsSummary(c: FindingCounts | undefined | null): {
  severities: { severity: Severity; count: number }[];
  scored: number;
  extras: string[];
} {
  const counts = c ?? {};
  const severities = SEVERITY_ORDER.map((severity) => ({ severity, count: counts[severity] ?? 0 })).filter((x) => x.count > 0);
  const scored = counts.scored ?? severities.filter((x) => x.severity !== "info").reduce((n, x) => n + x.count, 0);
  const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
  const extras: string[] = [];
  if (counts.dependencies_rollup) extras.push(`${plural(counts.dependencies_rollup, "package", "packages")} in the dependency roll-up`);
  if (counts.needs_verification) extras.push(`${counts.needs_verification} needs verification`);
  if (counts.suggestions) extras.push(plural(counts.suggestions, "suggestion", "suggestions"));
  return { severities, scored, extras };
}

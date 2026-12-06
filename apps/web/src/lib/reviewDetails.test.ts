import { describe, expect, it } from "vitest";
import { aiSteps, anyRetryPending, countdown, countsSummary, excludedRows, findingMeta, groupFindings } from "./reviewDetails";

describe("findingMeta", () => {
  it("collects CWE/OWASP from flow evidence", () => {
    const m = findingMeta({
      rule_id: "flow.sql-injection",
      evidence: [
        { type: "code", path: "a.py", line: 3, cwe: "CWE-89", owasp: "A03:2021 Injection" },
        { type: "code", path: "b.py", line: 9, cwe: "CWE-89", owasp: "A03:2021 Injection" },
      ],
    });
    expect(m).toMatchObject({ isFlow: true, cwe: ["CWE-89"], owasp: ["A03:2021 Injection"], evidenceCount: 2, manifests: [], advisories: [] });
  });

  it("splits grouped dependency findings into manifests and advisories", () => {
    const m = findingMeta({
      rule_id: "dep.osv",
      evidence: [
        { type: "code", path: "requirements.txt", snippet: "x==1" },
        { type: "code", path: "requirements.txt", snippet: "x==2" },
        { type: "code", path: "poetry.lock", snippet: "x==1" },
        { type: "advisory", id: "GHSA-1", url: "https://osv.dev/vulnerability/GHSA-1" },
      ],
    });
    expect(m.manifests).toEqual(["requirements.txt", "poetry.lock"]);
    expect(m.advisories).toEqual([{ id: "GHSA-1", url: "https://osv.dev/vulnerability/GHSA-1" }]);
    expect(m.isFlow).toBe(false);
  });
});

describe("aiSteps", () => {
  it("is empty without AI coverage and done when AI ran cleanly", () => {
    expect(aiSteps(undefined)).toEqual([]);
    expect(aiSteps({ used: true, model: "m" }).map((s) => s.state)).toEqual(["done", "done", "done"]);
  });

  it("shows the model used per stage so fallbacks are visible", () => {
    const s = aiSteps({ used: true, model: "groq:a", models: { summary: "groq:a", cloud_options: "cloudflare:b", narrative: "groq:a" } });
    expect(s.map((x) => x.model)).toEqual(["groq:a", "cloudflare:b", "groq:a"]);
  });

  it("reports per-step retries", () => {
    const s = aiSteps({
      used: true,
      cloud_retry: { pending: true, attempts: 0, max_attempts: 3, next_attempt_at: "2026-01-01T00:01:00Z" },
      narrative_retry: { pending: false, attempts: 3, last_error: "rate limited" },
    });
    expect(s.map((x) => x.state)).toEqual(["done", "pending", "failed"]);
  });

  it("marks every step pending while the whole review retries", () => {
    const st = { pending: true, attempts: 0, max_attempts: 4 };
    const s = aiSteps({ used: false, reason: "rate limited", review_retry: st, cloud_retry: { ...st, waiting_for: "review_retry" } });
    expect(s.map((x) => x.state)).toEqual(["pending", "pending", "pending"]);
  });

  it("explains steps that never ran", () => {
    const s = aiSteps({ used: false, reason: "no model provider configured" });
    expect(s.every((x) => x.state === "unavailable" && x.detail === "no model provider configured")).toBe(true);
  });
});

describe("anyRetryPending", () => {
  const r = (ai: object, status = "completed") => ({ status, coverage: { ai } }) as never;
  it("is true only for completed reviews with a pending retry", () => {
    expect(anyRetryPending(undefined)).toBe(false);
    expect(anyRetryPending(r({ used: true }))).toBe(false);
    expect(anyRetryPending(r({ used: false, review_retry: { pending: true, attempts: 0 } }))).toBe(true);
    expect(anyRetryPending(r({ used: true, narrative_retry: { pending: true, attempts: 1 } }, "running"))).toBe(false);
  });
});

describe("countdown", () => {
  const now = Date.parse("2026-01-01T00:00:00Z");
  it("formats the time to the next attempt", () => {
    expect(countdown(undefined, now)).toBeNull();
    expect(countdown("garbage", now)).toBeNull();
    expect(countdown("2026-01-01T00:00:45Z", now)).toBe("in 45s");
    expect(countdown("2026-01-01T00:02:05Z", now)).toBe("in 2m 05s");
    expect(countdown("2025-12-31T23:59:00Z", now)).toBe("any moment now");
  });
});

describe("excludedRows", () => {
  it("sorts reasons by count with labels and drops zeros", () => {
    expect(excludedRows(undefined)).toEqual([]);
    expect(excludedRows({ by_reason: { minified: 2, vendored: 10, lockfile: 0, weird_reason: 2 } })).toEqual([
      { reason: "vendored", count: 10, label: "Vendored / third-party" },
      { reason: "minified", count: 2, label: "Minified bundles" },
      { reason: "weird_reason", count: 2, label: "Weird reason" },
    ]);
  });
});

describe("groupFindings", () => {
  it("nests per-package dependency findings under the roll-up, collapsed as children", () => {
    const fs = [
      { id: "1", rule_id: "flow.xss" },
      { id: "2", rule_id: "dep.rollup" },
      { id: "3", rule_id: "dep.osv" },
      { id: "4", rule_id: "qa.todos" },
      { id: "5", rule_id: "dep.osv" },
    ];
    const g = groupFindings(fs);
    expect(g.map((x) => x.finding.id)).toEqual(["1", "2", "4"]);
    expect(g[1].children.map((c) => c.id)).toEqual(["3", "5"]);
    expect(g[0].children).toEqual([]);
  });

  it("keeps dependency findings top level when there is no roll-up", () => {
    const g = groupFindings([{ id: "3", rule_id: "dep.osv" }]);
    expect(g).toEqual([{ finding: { id: "3", rule_id: "dep.osv" }, children: [] }]);
  });
});

describe("findingMeta AI context and verification", () => {
  it("exposes merged AI context and needs-verification separately from evidence", () => {
    const m = findingMeta({
      rule_id: "sec.private-key",
      evidence: [
        { type: "code", path: "k.pem", line: 1 },
        { type: "ai_context", title: "Private key committed in source", text: "ctx", verified: false },
        { type: "needs_verification", claimed_severity: "high", reason: "no line" },
      ],
    });
    expect(m.evidenceCount).toBe(1);
    expect(m.aiContext).toEqual([{ title: "Private key committed in source", text: "ctx", verified: false }]);
    expect(m.needsVerification).toEqual({ claimedSeverity: "high", reason: "no line" });
  });
});

describe("countsSummary", () => {
  it("lists non-zero severities and the separately counted items", () => {
    const c = countsSummary({
      critical: 1, high: 0, medium: 2, low: 0, info: 1,
      scored: 3, suggestions: 1, needs_verification: 2, dependencies_rollup: 5,
    });
    expect(c.severities).toEqual([
      { severity: "critical", count: 1 },
      { severity: "medium", count: 2 },
      { severity: "info", count: 1 },
    ]);
    expect(c.scored).toBe(3);
    expect(c.extras).toEqual(["5 packages in the dependency roll-up", "2 needs verification", "1 suggestion"]);
  });

  it("handles legacy severity-only counts and missing counts", () => {
    expect(countsSummary({ high: 2, info: 4 }).scored).toBe(2);
    expect(countsSummary(undefined)).toEqual({ severities: [], scored: 0, extras: [] });
  });
});

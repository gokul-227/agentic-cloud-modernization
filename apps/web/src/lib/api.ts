// Typed client for the control-plane API. Errors follow RFC 9457 problem+json.
export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
const TOKEN_KEY = "acf.token";
const ORG_KEY = "acf.org";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    public title: string,
    public detail?: string | null,
    public body?: Record<string, unknown>,
  ) {
    super(detail || title);
  }
}

export const session = {
  token: () => (typeof window === "undefined" ? null : localStorage.getItem(TOKEN_KEY)),
  setToken: (t: string | null) => (t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY)),
  org: () => (typeof window === "undefined" ? null : localStorage.getItem(ORG_KEY)),
  setOrg: (o: string | null) => (o ? localStorage.setItem(ORG_KEY, o) : localStorage.removeItem(ORG_KEY)),
};

type Opts = { method?: string; body?: unknown; org?: boolean; idempotencyKey?: string };

export async function api<T>(path: string, opts: Opts = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = session.token();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (opts.org !== false && session.org()) headers["X-Organization-Id"] = session.org()!;
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  if (opts.idempotencyKey) headers["Idempotency-Key"] = opts.idempotencyKey;
  const res = await fetch(`${API_URL}${path}`, {
    method: opts.method ?? (opts.body !== undefined ? "POST" : "GET"),
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new ApiError(res.status, data.code ?? `http_${res.status}`, data.title ?? res.statusText, data.detail, data);
  }
  return data as T;
}

// ---- API types (mirror apps/api schemas)
export type Org = { id: string; name: string; slug: string; created_at: string };
export type Me = {
  id: string;
  email: string;
  display_name: string;
  memberships: { organization: Org; role_key: string; role_name: string }[];
};
export type Page<T> = { items: T[]; next_cursor: string | null };
export type Workspace = {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  created_at: string;
  archived_at: string | null;
};
export type Project = Workspace & { workspace_id: string; settings?: Record<string, unknown> };
export type Environment = { id: string; project_id: string; key: string; name: string; tier: string; created_at: string };
export type Member = { user_id: string; email: string; display_name: string; role_key: string; joined_at: string };
export type Role = { key: string; name: string; builtin: boolean; permissions: string[] };
export type Invitation = {
  id: string;
  email: string;
  role_key: string;
  expires_at: string;
  accepted_at: string | null;
  revoked_at: string | null;
  created_at: string;
  accept_token?: string;
};
export type ApiKey = {
  id: string;
  name: string;
  prefix: string;
  role_key: string;
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
  key?: string;
};
export type AuditEvent = {
  id: number;
  occurred_at: string;
  actor_type: string;
  actor_id: string;
  action: string;
  resource_type: string;
  resource_id: string | null;
  request_id: string | null;
  details: Record<string, unknown>;
  hash: string;
};

// ---- Product review
export const AREAS = [
  "requirements",
  "architecture",
  "cloud",
  "features",
  "bugs",
  "security",
  "code_quality",
  "performance",
  "cost",
] as const;
export type Area = (typeof AREAS)[number];
export const AREA_LABEL: Record<Area, string> = {
  requirements: "Requirements",
  architecture: "Architecture",
  cloud: "Cloud",
  features: "Features",
  bugs: "Bugs & reliability",
  security: "Security",
  code_quality: "Code quality",
  performance: "Performance",
  cost: "Cost",
};
export type Source = {
  id: string;
  project_id: string;
  kind: "requirements" | "archive" | "git" | "github";
  name: string;
  origin_url: string | null;
  size_bytes: number;
  stats: Record<string, number | string>;
  /** Git imports run in the background: pending -> ready | failed. Other kinds are always ready. */
  status?: "pending" | "ready" | "failed";
  created_at: string;
};
export type TargetArchitecture = {
  cloud: string;
  overview: string;
  components: { name: string; service: string; why: string }[];
  migration_steps: string[];
};
export type Review = {
  id: string;
  project_id: string;
  status: "queued" | "running" | "completed" | "failed";
  stage: string | null;
  product_stage: string;
  target_cloud: string | null;
  source_ids: string[];
  profile: Record<string, unknown> & {
    ai?: { product_understanding?: string; requirements_refined?: string[]; requirements_basis?: "requirements" | "inferred_from_code"; target_architecture?: TargetArchitecture };
    /** AI feature ideas: kept apart from findings and not counted in the score. */
    suggestions?: Suggestion[];
  };
  scores: Partial<Record<Area, number | null>>;
  overall_score: number | null;
  summary: string | null;
  coverage: {
    ai?: {
      used: boolean;
      model?: string;
      /** Model used per AI stage, so provider fallbacks are visible. */
      models?: { summary?: string; cloud_options?: string; narrative?: string };
      reason?: string;
      partial?: boolean;
      partial_reason?: string;
      cloud_retry?: CloudRetry;
      narrative_retry?: CloudRetry;
      review_retry?: CloudRetry;
    };
    excluded?: { excluded_files: number; by_reason: Record<string, number>; skipped_at_load?: number };
    dependencies?: { checked: boolean; pinned_dependencies?: number; vulnerable_packages?: number; error?: string; reason?: string };
    not_analysed?: Area[];
    files_analysed?: number;
    /** Share of review areas the overall score covers (it averages only analysed areas). */
    score_coverage?: { analysed: number; total: number; percent: number };
  };
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  finding_counts: FindingCounts;
};
/** Severity counts exclude dependency roll-up children and unverified AI claims, which are counted apart. */
export type FindingCounts = Partial<Record<"critical" | "high" | "medium" | "low" | "info", number>> & {
  /** Non-info findings that count in the score. */
  scored?: number;
  /** AI feature suggestions (not findings). */
  suggestions?: number;
  /** AI claims awaiting verification (info, not scored). */
  needs_verification?: number;
  /** Per-package dependency findings grouped under the roll-up finding. */
  dependencies_rollup?: number;
};
export type Evidence = {
  type: string;
  path?: string;
  line?: number;
  snippet?: string;
  source?: string;
  id?: string;
  url?: string;
  /** flow.* findings: CWE id and OWASP Top 10 category. */
  cwe?: string;
  owasp?: string;
  /** ai_context: an AI finding folded into this one as a duplicate. */
  title?: string;
  text?: string;
  verified?: boolean;
  /** needs_verification: the severity the AI claimed before it was downgraded. */
  claimed_severity?: string;
  reason?: string;
  /** rollup: dependency roll-up counts. */
  packages?: number;
  advisories?: number;
};
export type Suggestion = { title: string; kind: "new" | "enhance" | "build"; why: string; effort: "S" | "M" | "L" | null; origin?: "ai" | "requirements" };
export type Finding = {
  id: string;
  review_id: string;
  area: Area;
  severity: "critical" | "high" | "medium" | "low" | "info";
  title: string;
  description: string;
  recommendation: string;
  rule_id: string;
  origin: "analyzer" | "ai";
  confidence: number;
  effort: "S" | "M" | "L" | null;
  evidence: Evidence[];
  status: "open" | "accepted" | "dismissed" | "fixed";
  status_reason: string | null;
};

/** Multipart upload (the JSON client cannot send files). */
export async function uploadArchive(projectId: string, file: File): Promise<Source> {
  const form = new FormData();
  form.append("file", file);
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = session.token();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (session.org()) headers["X-Organization-Id"] = session.org()!;
  const res = await fetch(`${API_URL}/api/v1/projects/${projectId}/sources/archive`, { method: "POST", headers, body: form });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, data.code ?? `http_${res.status}`, data.title ?? res.statusText, data.detail, data);
  return data as Source;
}

// ---- Integrations
export type Connector = {
  key: string;
  name: string;
  category: "code" | "chat" | "tickets" | "cloud" | "observability" | "agent";
  setup: string;
  description: string;
  reads: string[];
  actions: string[];
  status: "available" | "needs_platform_setup" | "planned";
  extra?: Record<string, string>;
};
export type Integration = {
  id: string;
  provider: string;
  external_id: string;
  display_name: string;
  status: string;
  config: Record<string, unknown>;
  created_at: string;
  last_event_at: string | null;
};

// ---- Ticket trackers (Jira / Linear)
export const TRACKERS = ["jira", "linear"] as const;
export type Tracker = (typeof TRACKERS)[number];
export const isTracker = (p: string): p is Tracker => (TRACKERS as readonly string[]).includes(p);
export type TrackerTarget = { id: string; key: string; name: string };
export type JiraIssueType = { id: string; name: string };

/** The issue type the server picks when none is chosen: Task, else Bug, else the first one. */
export function defaultIssueType(types: JiraIssueType[]): JiraIssueType | undefined {
  const byName = (n: string) => types.find((t) => t.name.toLowerCase() === n);
  return byName("task") ?? byName("bug") ?? types[0];
}
export type FindingTicket = {
  id: string;
  finding_id: string;
  integration_id: string;
  provider: Tracker;
  target: string;
  external_key: string;
  url: string;
  created_at: string;
  created: boolean;
};

/** Request body for POST /findings/{id}/ticket: Jira takes a project key (and optional issue type), Linear a team id. */
export function ticketRequest(provider: Tracker, integrationId: string, target: string, issueType?: string) {
  return provider === "jira"
    ? { integration_id: integrationId, project_key: target, ...(issueType ? { issue_type: issueType } : {}) }
    : { integration_id: integrationId, team_id: target };
}

/** Background retry of rate-limited cloud options (coverage.ai.cloud_retry). */
export type CloudRetry = {
  pending: boolean;
  attempts: number;
  max_attempts?: number;
  last_error?: string;
  succeeded?: boolean;
  /** ISO time of the next scheduled attempt. */
  next_attempt_at?: string;
  /** Set on cloud_retry when it re-runs as part of review_retry. */
  waiting_for?: string;
};

export function cloudOptionsPending(r: { status: string; coverage?: { ai?: { cloud_retry?: CloudRetry } } } | undefined): boolean {
  return !!r && r.status === "completed" && !!r.coverage?.ai?.cloud_retry?.pending;
}

/** Background retry of a rate-limited migration plan (coverage.ai.narrative_retry). */
export function narrativePending(r: { status: string; coverage?: { ai?: { narrative_retry?: CloudRetry } } } | undefined): boolean {
  return !!r && r.status === "completed" && !!r.coverage?.ai?.narrative_retry?.pending;
}

/** A tracker site dropped from the latest consent: its old grant no longer works. */
export function needsReconnect(i: { status: string }): boolean {
  return i.status === "needs_reconnect";
}

/** Site names the OAuth callback skipped because another organization already connected them. */
export function skippedSites(params: URLSearchParams | null): string[] {
  const raw = params?.get("skipped");
  return raw ? raw.split(",").map((s) => s.trim()).filter(Boolean) : [];
}

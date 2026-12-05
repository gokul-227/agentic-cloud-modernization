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
export type Project = Workspace & { workspace_id: string };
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

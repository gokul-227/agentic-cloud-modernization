import { API_URL, ApiError, session } from "./api";

export const EXPORT_FORMATS = [
  { key: "md", label: "Markdown" },
  { key: "html", label: "HTML (print to PDF)" },
  { key: "json", label: "JSON" },
] as const;
export type ExportFormat = (typeof EXPORT_FORMATS)[number]["key"];

export type ReviewShare = {
  id: string;
  review_id: string;
  token_hint: string;
  expires_at: string;
  revoked_at: string | null;
  created_by: string | null;
  created_at: string;
  last_accessed_at: string | null;
  access_count: number;
  active: boolean;
};
export type ReviewShareCreated = ReviewShare & { token: string; path: string };

export const SHARE_DAYS = [1, 7, 14, 30] as const;

export function exportPath(reviewId: string, format: ExportFormat): string {
  return `/api/v1/reviews/${encodeURIComponent(reviewId)}/export?format=${format}`;
}

/** Absolute link to a shared report; `path` comes from the API (`/api/v1/shared/<token>`). */
export function shareUrl(path: string, base: string = API_URL): string {
  return `${base.replace(/\/+$/, "")}${path}`;
}

/** Filename from a Content-Disposition header, falling back to a safe default. */
export function filenameFrom(disposition: string | null, reviewId: string, format: ExportFormat): string {
  const m = disposition?.match(/filename="([^"]+)"/);
  return m?.[1] ?? `review-${reviewId.slice(0, 8)}.${format}`;
}

export function shareState(s: ReviewShare, now: Date = new Date()): "active" | "revoked" | "expired" {
  if (s.revoked_at) return "revoked";
  return new Date(s.expires_at) > now ? "active" : "expired";
}

/** Download an export with the user's credentials (a plain link cannot send the bearer token). */
export async function downloadExport(reviewId: string, format: ExportFormat): Promise<void> {
  const headers: Record<string, string> = {};
  const token = session.token();
  if (token) headers.Authorization = `Bearer ${token}`;
  const org = session.org();
  if (org) headers["X-Organization-Id"] = org;
  const res = await fetch(`${API_URL}${exportPath(reviewId, format)}`, { headers });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new ApiError(res.status, data.code ?? `http_${res.status}`, data.title ?? res.statusText, data.detail, data);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filenameFrom(res.headers.get("content-disposition"), reviewId, format);
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

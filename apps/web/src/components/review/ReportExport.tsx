"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Badge, Button, Card, ErrorNotice, Select, fmtDate } from "@/components/ui";
import { api } from "@/lib/api";
import {
  EXPORT_FORMATS,
  SHARE_DAYS,
  downloadExport,
  shareState,
  shareUrl,
  type ExportFormat,
  type ReviewShare,
  type ReviewShareCreated,
} from "@/lib/reportExport";

/** Export the review report (Markdown / HTML / JSON) and manage read-only share links. */
export function ReportExport({ reviewId }: { reviewId: string }) {
  const qc = useQueryClient();
  const [days, setDays] = useState<number>(7);
  const [created, setCreated] = useState<ReviewShareCreated | null>(null);
  const [copied, setCopied] = useState(false);
  const download = useMutation({ mutationFn: (f: ExportFormat) => downloadExport(reviewId, f) });
  const shares = useQuery({
    queryKey: ["review-shares", reviewId],
    queryFn: () => api<ReviewShare[]>(`/api/v1/reviews/${reviewId}/shares`),
  });
  const create = useMutation({
    mutationFn: () => api<ReviewShareCreated>(`/api/v1/reviews/${reviewId}/share`, { body: { expires_in_days: days } }),
    onSuccess: (s) => {
      setCreated(s);
      setCopied(false);
      qc.invalidateQueries({ queryKey: ["review-shares", reviewId] });
    },
  });
  const revoke = useMutation({
    mutationFn: (id: string) => api<void>(`/api/v1/reviews/${reviewId}/shares/${id}`, { method: "DELETE" }),
    onSuccess: (_, id) => {
      if (created?.id === id) setCreated(null);
      qc.invalidateQueries({ queryKey: ["review-shares", reviewId] });
    },
  });
  const link = created ? shareUrl(created.path) : "";
  return (
    <Card title="Export and share">
      <div className="space-y-4 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-slate-500">Download:</span>
          {EXPORT_FORMATS.map((f) => (
            <Button
              key={f.key}
              variant="secondary"
              loading={download.isPending && download.variables === f.key}
              onClick={() => download.mutate(f.key)}
            >
              {f.label}
            </Button>
          ))}
        </div>
        <ErrorNotice error={download.error} />
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-slate-500">Read-only link, expires in</span>
          <Select aria-label="Link expiry" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {SHARE_DAYS.map((d) => <option key={d} value={d}>{d} day{d === 1 ? "" : "s"}</option>)}
          </Select>
          <Button loading={create.isPending} onClick={() => create.mutate()}>Create share link</Button>
        </div>
        <ErrorNotice error={create.error} />
        {created && (
          <div className="flex flex-wrap items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 p-2 dark:border-emerald-900 dark:bg-emerald-950">
            <input readOnly aria-label="Share link" className="min-w-0 flex-1 bg-transparent font-mono text-xs" value={link} onFocus={(e) => e.target.select()} />
            <Button
              variant="secondary"
              onClick={() => navigator.clipboard?.writeText(link).then(() => setCopied(true))}
            >
              {copied ? "Copied" : "Copy"}
            </Button>
            <span className="w-full text-xs text-slate-500">Anyone with this link can view the report until it expires or is revoked. It is shown only once.</span>
          </div>
        )}
        {shares.data && shares.data.length > 0 && (
          <ul className="space-y-1" aria-label="Share links">
            {shares.data.map((s) => {
              const state = shareState(s);
              return (
                <li key={s.id} className="flex flex-wrap items-center gap-2 text-xs">
                  <code>…{s.token_hint}</code>
                  <Badge tone={state === "active" ? "green" : "slate"}>{state}</Badge>
                  <span className="text-slate-500">
                    created {fmtDate(s.created_at)} · expires {fmtDate(s.expires_at)} · {s.access_count} view{s.access_count === 1 ? "" : "s"}
                  </span>
                  {state === "active" && (
                    <Button variant="ghost" className="px-2 py-0.5 text-xs" loading={revoke.isPending && revoke.variables === s.id} onClick={() => revoke.mutate(s.id)}>
                      Revoke
                    </Button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        <ErrorNotice error={revoke.error} />
      </div>
    </Card>
  );
}

"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { Card, ErrorNotice, Field, Loading, Select } from "@/components/ui";
import { api, type Integration } from "@/lib/api";
import { isUnverified, selectableClouds } from "@/lib/cloud";

type ProjectCloudSetting = { cloud: { integration_id: string; provider: string } | null };

/** Choose which read-only cloud connection feeds this project's cloud, cost and security review. */
export function ProjectCloud({ projectId }: { projectId: string }) {
  const qc = useQueryClient();
  const current = useQuery({
    queryKey: ["project", projectId, "cloud"],
    queryFn: () => api<ProjectCloudSetting>(`/api/v1/projects/${projectId}/cloud`),
  });
  const integrations = useQuery({ queryKey: ["integrations"], queryFn: () => api<Integration[]>("/api/v1/integrations") });
  const save = useMutation({
    mutationFn: (integration_id: string | null) =>
      api(`/api/v1/projects/${projectId}/cloud`, { method: "PUT", body: { integration_id } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["project", projectId, "cloud"] }),
  });

  if (current.isLoading || integrations.isLoading) return <Loading />;
  const options = selectableClouds(integrations.data ?? []);
  return (
    <Card title="Cloud account">
      {!options.length ? (
        <p className="text-sm text-slate-500">
          No verified cloud connection yet.{" "}
          <Link className="text-brand-600 hover:underline" href="/app/integrations/">Connect AWS, Azure or Google Cloud</Link>{" "}
          (read-only) to include live cloud, cost and security findings in reviews.
        </p>
      ) : (
        <Field label="Include in reviews" hint="Read-only inventory and configuration checks run at the start of each review.">
          <Select
            value={current.data?.cloud?.integration_id ?? ""}
            disabled={save.isPending}
            onChange={(e) => save.mutate(e.target.value || null)}
          >
            <option value="">None</option>
            {options.map((i) => (
              <option key={i.id} value={i.id}>
                {i.display_name}
                {isUnverified(i) ? " (unverified connector)" : ""}
              </option>
            ))}
          </Select>
        </Field>
      )}
      <ErrorNotice error={current.error ?? integrations.error ?? save.error} />
    </Card>
  );
}

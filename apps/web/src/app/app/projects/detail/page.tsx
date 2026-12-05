"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Badge, Button, Card, ErrorNotice, Field, Input, Loading, PageHeader, Select, Table, Td, fmtDate } from "@/components/ui";
import { ProjectCloud } from "@/components/cloud/ProjectCloud";
import { ProductReview } from "@/components/review/ProductReview";
import { GitHubLinkCard } from "@/components/GitHubLinkCard";
import { api, type Environment, type Project } from "@/lib/api";

function Detail() {
  const id = useSearchParams().get("id") ?? "";
  const qc = useQueryClient();
  const project = useQuery({ queryKey: ["project", id], queryFn: () => api<Project>(`/api/v1/projects/${id}`), enabled: !!id });
  const envs = useQuery({
    queryKey: ["project", id, "envs"],
    queryFn: () => api<Environment[]>(`/api/v1/projects/${id}/environments`),
    enabled: !!id,
  });
  const [env, setEnv] = useState({ key: "", name: "", tier: "non_production" });
  const addEnv = useMutation({
    mutationFn: () => api<Environment>(`/api/v1/projects/${id}/environments`, { body: env }),
    onSuccess: () => {
      setEnv({ key: "", name: "", tier: "non_production" });
      qc.invalidateQueries({ queryKey: ["project", id, "envs"] });
    },
  });
  const removeEnv = useMutation({
    mutationFn: (envId: string) => api(`/api/v1/environments/${envId}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["project", id, "envs"] }),
  });
  const archive = useMutation({
    mutationFn: () => api(`/api/v1/projects/${id}`, { method: "PATCH", body: { archived: !project.data?.archived_at } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["project", id] }),
  });

  if (project.isLoading) return <Loading />;
  if (project.error || !project.data) return <ErrorNotice error={project.error ?? new Error("Project not found")} />;
  const p = project.data;

  return (
    <>
      <PageHeader
        title={p.name}
        description={p.description ?? undefined}
        actions={
          <Button variant="secondary" loading={archive.isPending} onClick={() => archive.mutate()}>
            {p.archived_at ? "Restore project" : "Archive project"}
          </Button>
        }
      />
      <ErrorNotice error={archive.error} />
      <h2 className="mb-3 text-lg font-semibold">Product review</h2>
      <div className="mb-6">
        <ProjectCloud projectId={id} />
      </div>
      <ProductReview projectId={id} />
      <h2 className="mt-10 mb-3 text-lg font-semibold">Integrations</h2>
      <div className="grid gap-6 lg:grid-cols-2">
        <GitHubLinkCard project={p} />
      </div>
      <h2 className="mt-10 mb-3 text-lg font-semibold">Environments</h2>
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Environments" className="lg:col-span-2">
          {envs.isLoading ? (
            <Loading />
          ) : (
            <Table head={["Key", "Name", "Tier", "Created", ""]}>
              {envs.data?.map((e) => (
                <tr key={e.id}>
                  <Td className="font-mono text-xs">{e.key}</Td>
                  <Td>{e.name}</Td>
                  <Td>
                    <Badge tone={e.tier === "production" ? "red" : "slate"}>{e.tier.replace("_", "-")}</Badge>
                  </Td>
                  <Td className="text-slate-500">{fmtDate(e.created_at)}</Td>
                  <Td className="text-right">
                    <Button variant="ghost" onClick={() => removeEnv.mutate(e.id)}>
                      Remove
                    </Button>
                  </Td>
                </tr>
              ))}
            </Table>
          )}
          <ErrorNotice error={envs.error ?? removeEnv.error} />
        </Card>
        <Card title="Add environment">
          <form
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              addEnv.mutate();
            }}
          >
            <Field label="Key" hint="e.g. qa, uat">
              <Input required pattern="[a-z][a-z0-9-]{1,31}" value={env.key} onChange={(e) => setEnv({ ...env, key: e.target.value })} />
            </Field>
            <Field label="Name">
              <Input required minLength={2} value={env.name} onChange={(e) => setEnv({ ...env, name: e.target.value })} />
            </Field>
            <Field label="Tier" hint="Production environments require critical approvals for changes in later phases.">
              <Select value={env.tier} onChange={(e) => setEnv({ ...env, tier: e.target.value })}>
                <option value="non_production">Non-production</option>
                <option value="production">Production</option>
              </Select>
            </Field>
            <ErrorNotice error={addEnv.error} />
            <Button type="submit" loading={addEnv.isPending}>
              Add environment
            </Button>
          </form>
        </Card>
      </div>
    </>
  );
}

export default function ProjectDetail() {
  return (
    <Suspense fallback={<Loading />}>
      <Detail />
    </Suspense>
  );
}

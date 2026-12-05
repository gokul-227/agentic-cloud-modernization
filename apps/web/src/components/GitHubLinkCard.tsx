"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, ErrorNotice, Field, Loading, Select } from "@/components/ui";
import { api, type Integration, type Project } from "@/lib/api";
import { githubLinkOf, type GitHubLink } from "@/lib/github";

type Repo = { full_name: string; private: boolean; default_branch: string | null };

/** Link a project to one repository of a connected GitHub installation and opt in to PR reviews. */
export function GitHubLinkCard({ project }: { project: Project }) {
  const qc = useQueryClient();
  const current = githubLinkOf(project.settings);
  const integrations = useQuery({
    queryKey: ["integrations"],
    queryFn: () => api<Integration[]>("/api/v1/integrations"),
  });
  const github = (integrations.data ?? []).filter((i) => i.provider === "github" && i.status === "active");
  const [integrationId, setIntegrationId] = useState<string>("");
  const chosen = integrationId || current?.integration_id || github[0]?.id || "";
  const repos = useQuery({
    queryKey: ["integration", chosen, "repositories"],
    queryFn: () => api<Repo[]>(`/api/v1/integrations/${chosen}/repositories`),
    enabled: !!chosen && github.some((i) => i.id === chosen),
  });
  const [repository, setRepository] = useState<string | null>(null);
  const [reviewPrs, setReviewPrs] = useState<boolean | null>(null);
  const repo = repository ?? current?.repository ?? "";
  const review = reviewPrs ?? current?.review_prs ?? true;
  const done = () => {
    setRepository(null);
    setReviewPrs(null);
    qc.invalidateQueries({ queryKey: ["project", project.id] });
  };
  const save = useMutation({
    mutationFn: () =>
      api<GitHubLink>(`/api/v1/projects/${project.id}/github`, {
        method: "PUT",
        body: { integration_id: chosen, repository: repo, review_prs: review },
      }),
    onSuccess: done,
  });
  const unlink = useMutation({
    mutationFn: () => api(`/api/v1/projects/${project.id}/github`, { method: "DELETE" }),
    onSuccess: done,
  });

  return (
    <Card title="GitHub">
      {current && (
        <div className="mb-4 flex flex-wrap items-center gap-2 text-sm">
          <span>Linked to</span>
          <a className="font-mono text-brand-600 hover:underline" href={`https://github.com/${current.repository}`} target="_blank" rel="noreferrer">
            {current.repository}
          </a>
          <Badge tone={current.review_prs ? "green" : "slate"}>{current.review_prs ? "PR reviews on" : "PR reviews off"}</Badge>
          <Button variant="ghost" loading={unlink.isPending} onClick={() => unlink.mutate()}>
            Unlink
          </Button>
        </div>
      )}
      {integrations.isLoading ? (
        <Loading />
      ) : !github.length ? (
        <p className="text-sm text-slate-500">
          No GitHub connection yet.{" "}
          <Link className="text-brand-600 hover:underline" href="/app/integrations/">
            Connect GitHub
          </Link>{" "}
          to link a repository.
        </p>
      ) : (
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          {github.length > 1 && (
            <Field label="GitHub connection">
              <Select value={chosen} onChange={(e) => { setIntegrationId(e.target.value); setRepository(""); }}>
                {github.map((i) => (
                  <option key={i.id} value={i.id}>{i.display_name}</option>
                ))}
              </Select>
            </Field>
          )}
          <Field label="Repository">
            {repos.isLoading ? (
              <Loading label="Loading repositories" />
            ) : (
              <Select required value={repo} onChange={(e) => setRepository(e.target.value)}>
                <option value="">Choose a repository</option>
                {repos.data?.map((r) => (
                  <option key={r.full_name} value={r.full_name}>
                    {r.full_name}{r.private ? " (private)" : ""}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={review} onChange={(e) => setReviewPrs(e.target.checked)} />
            Review pull requests automatically
          </label>
          <p className="text-xs text-slate-500">
            The bot posts one comment per pull request listing only new issues in the changed files, and updates it on new commits.
          </p>
          <ErrorNotice error={repos.error ?? save.error ?? unlink.error} />
          <Button type="submit" loading={save.isPending} disabled={!repo}>
            Save
          </Button>
        </form>
      )}
      <ErrorNotice error={integrations.error} />
    </Card>
  );
}

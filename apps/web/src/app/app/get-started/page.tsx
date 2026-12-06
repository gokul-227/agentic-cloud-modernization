"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Check } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { Button, Card, ErrorNotice, Field, Input, PageHeader, Select } from "@/components/ui";
import { api, uploadArchive, type Integration, type Page, type Project, type Review, type Source, type Workspace } from "@/lib/api";
import {
  CLOUDS,
  SOURCE_KINDS,
  STAGES,
  STEPS,
  STEP_LABEL,
  canAdvance,
  defaultStage,
  emptySource,
  reviewHref,
  slugify,
  sourceError,
  sourceRequest,
  type SourceDraft,
  type Step,
} from "@/lib/firstRun";
import { newIdempotencyKey } from "@/lib/hooks";

/** First-run wizard: workspace + project -> source -> stage/cloud -> start review -> review page. */
export default function GetStarted() {
  const router = useRouter();
  const qc = useQueryClient();
  const workspaces = useQuery({ queryKey: ["workspaces"], queryFn: () => api<Page<Workspace>>("/api/v1/workspaces?limit=200") });
  const githubs = useQuery({
    queryKey: ["integrations"],
    queryFn: () => api<Integration[]>("/api/v1/integrations"),
    select: (d) => d.filter((i) => i.provider === "github" && i.status === "active"),
  });

  const [step, setStep] = useState<Step>("project");
  const [wsChoice, setWorkspaceId] = useState<string | null>(null); // null = default to first workspace
  const [workspaceName, setWorkspaceName] = useState("");
  const [projectName, setProjectName] = useState("");
  const [source, setSource] = useState<SourceDraft>(emptySource);
  const [file, setFile] = useState<File | null>(null);
  const [opts, setOpts] = useState<{ product_stage: string; target_cloud: string }>({ product_stage: "idea", target_cloud: "undecided" });
  const [stageTouched, setStageTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [keys] = useState(() => ({ ws: newIdempotencyKey(), project: newIdempotencyKey() }));
  // Resources already created, so a retry after a failure never duplicates them.
  const created = useRef<{ workspace?: string; project?: string; source?: boolean }>({});
  const [done, setDone] = useState({ project: false, source: false });

  const workspaceId = wsChoice ?? workspaces.data?.items[0]?.id ?? "";

  const ghId = source.githubIntegration || githubs.data?.[0]?.id || "";
  const ghRepos = useQuery({
    queryKey: ["gh-repos", ghId],
    queryFn: () => api<{ full_name: string; private: boolean }[]>(`/api/v1/integrations/${ghId}/repositories`),
    enabled: source.kind === "github" && !!ghId,
  });

  const draft = { ...source, githubIntegration: ghId };
  const state = { workspaceId, workspaceName, projectName, source: draft };
  const idx = STEPS.indexOf(step);
  const headingRef = useRef<HTMLHeadingElement>(null);

  function go(to: Step) {
    setError(null);
    setStep(to);
    requestAnimationFrame(() => headingRef.current?.focus());
  }

  function next(e: React.FormEvent) {
    e.preventDefault();
    if (step === "source" && !stageTouched) setOpts((o) => ({ ...o, product_stage: defaultStage(source.kind) }));
    if (step !== "options") return go(STEPS[idx + 1]);
    void finish();
  }

  async function finish() {
    setBusy(true);
    setError(null);
    try {
      const c = created.current;
      if (!c.workspace) {
        c.workspace = workspaceId
          ? workspaceId
          : (await api<Workspace>("/api/v1/workspaces", { body: { name: workspaceName.trim(), slug: slugify(workspaceName) }, idempotencyKey: keys.ws })).id;
      }
      if (!c.project) {
        const p = await api<Project>("/api/v1/projects", {
          body: { workspace_id: c.workspace, name: projectName.trim(), slug: slugify(projectName), description: null },
          idempotencyKey: keys.project,
        });
        c.project = p.id;
        setDone((d) => ({ ...d, project: true }));
      }
      if (!c.source) {
        const req = sourceRequest(c.project, draft);
        if (req) await api<Source>(req.path, { body: req.body });
        else {
          if (!file) throw new Error("Choose a .zip file.");
          await uploadArchive(c.project, file);
        }
        c.source = true;
        setDone((d) => ({ ...d, source: true }));
      }
      const review = await api<Review>(`/api/v1/projects/${c.project}/reviews`, { body: opts });
      qc.invalidateQueries({ queryKey: ["projects"] });
      qc.invalidateQueries({ queryKey: ["workspaces"] });
      router.push(reviewHref(review.id));
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const problem = step === "source" ? sourceError(draft) : null;
  const locked = done.project;

  return (
    <div className="mx-auto max-w-2xl">
      <PageHeader title="Review your product" description="Three short steps. Your code is read, never executed." />
      <ol aria-label="Progress" className="mb-6 flex flex-wrap gap-x-6 gap-y-2 text-sm">
        {STEPS.map((s, i) => (
          <li key={s} aria-current={s === step ? "step" : undefined} className="flex items-center gap-2">
            <span
              className={clsx(
                "flex size-6 items-center justify-center rounded-full text-xs font-semibold",
                i < idx && "bg-brand-600 text-white",
                i === idx && "border-2 border-brand-600 text-brand-700 dark:text-brand-100",
                i > idx && "border border-slate-300 text-slate-500 dark:border-slate-700",
              )}
            >
              {i < idx ? <Check className="size-3.5" aria-hidden /> : i + 1}
            </span>
            <span className={i === idx ? "font-medium" : "text-slate-500"}>
              {STEP_LABEL[s]}
              {i < idx && <span className="sr-only"> (done)</span>}
            </span>
          </li>
        ))}
      </ol>

      <Card>
        <form onSubmit={next} className="space-y-4" noValidate={step === "source"}>
          <h2 ref={headingRef} tabIndex={-1} className="text-base font-semibold outline-none">
            Step {idx + 1}: {STEP_LABEL[step]}
          </h2>

          {step === "project" && (
            <>
              {workspaces.data?.items.length ? (
                <Field label="Workspace">
                  <Select disabled={locked} value={workspaceId} onChange={(e) => setWorkspaceId(e.target.value)}>
                    {workspaces.data.items.map((w) => (
                      <option key={w.id} value={w.id}>{w.name}</option>
                    ))}
                    <option value="">New workspace…</option>
                  </Select>
                </Field>
              ) : null}
              {!workspaceId && (
                <Field label="New workspace name" hint="Workspaces group projects, for example by team or client.">
                  <Input required minLength={2} disabled={locked} value={workspaceName} onChange={(e) => setWorkspaceName(e.target.value)} placeholder="Product team" />
                </Field>
              )}
              <Field label="Project name" hint="The product or system you want reviewed.">
                <Input required minLength={2} disabled={locked} value={projectName} onChange={(e) => setProjectName(e.target.value)} placeholder="Customer portal" />
              </Field>
            </>
          )}

          {step === "source" && (
            <>
              <fieldset>
                <legend className="text-sm font-medium text-slate-700 dark:text-slate-300">What can you share?</legend>
                <div className="mt-2 grid gap-2 sm:grid-cols-2">
                  {SOURCE_KINDS.map((k) => (
                    <label
                      key={k.kind}
                      className={clsx(
                        "cursor-pointer rounded-md border p-3 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-brand-500",
                        source.kind === k.kind ? "border-brand-600 bg-brand-50 dark:bg-brand-700/20" : "border-slate-300 dark:border-slate-700",
                      )}
                    >
                      <input
                        type="radio"
                        name="kind"
                        className="sr-only"
                        checked={source.kind === k.kind}
                        disabled={done.source}
                        onChange={() => setSource({ ...source, kind: k.kind })}
                      />
                      <span className="block font-medium">{k.label}</span>
                      <span className="mt-0.5 block text-xs text-slate-500">{k.hint}</span>
                    </label>
                  ))}
                </div>
              </fieldset>

              {source.kind === "requirements" && (
                <Field label="Requirements or product description" hint="Who it is for, what it does, expected scale, constraints. At least 20 characters.">
                  <textarea
                    rows={8}
                    value={source.requirements}
                    onChange={(e) => setSource({ ...source, requirements: e.target.value })}
                    className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm shadow-sm focus:border-brand-500 dark:border-slate-700 dark:bg-slate-900"
                  />
                </Field>
              )}
              {source.kind === "git" && (
                <Field label="Repository URL" hint="Public repositories only.">
                  <Input type="url" placeholder="https://github.com/owner/repo" value={source.url} onChange={(e) => setSource({ ...source, url: e.target.value })} />
                </Field>
              )}
              {source.kind === "github" &&
                (githubs.isLoading ? (
                  <p className="text-sm text-slate-500">Checking GitHub connection…</p>
                ) : !githubs.data?.length ? (
                  <p className="text-sm text-slate-600 dark:text-slate-400">
                    GitHub is not connected yet. Connect it in the{" "}
                    <Link className="text-brand-600 hover:underline" href="/app/integrations/">Integrations hub</Link>, or choose another option.
                  </p>
                ) : (
                  <>
                    {githubs.data.length > 1 && (
                      <Field label="GitHub account">
                        <Select value={ghId} onChange={(e) => setSource({ ...source, githubIntegration: e.target.value, githubRepo: "" })}>
                          {githubs.data.map((g) => <option key={g.id} value={g.id}>{g.display_name}</option>)}
                        </Select>
                      </Field>
                    )}
                    <Field label="Repository">
                      <Select value={source.githubRepo} onChange={(e) => setSource({ ...source, githubRepo: e.target.value })}>
                        <option value="">{ghRepos.isLoading ? "Loading…" : "Choose a repository"}</option>
                        {ghRepos.data?.map((r) => (
                          <option key={r.full_name} value={r.full_name}>{r.full_name}{r.private ? " (private)" : ""}</option>
                        ))}
                      </Select>
                    </Field>
                    <ErrorNotice error={ghRepos.error} />
                  </>
                ))}
              {source.kind === "archive" && (
                <Field label="Code archive" hint="A .zip up to 50 MB. node_modules, build output and .git are ignored.">
                  <input
                    type="file"
                    accept=".zip,application/zip"
                    className="text-sm"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      setFile(f ?? null);
                      setSource({ ...source, file: f ? { name: f.name, size: f.size } : null });
                    }}
                  />
                  {file && <span className="block text-xs text-slate-500">Selected: {file.name}</span>}
                </Field>
              )}
              {problem && <p className="text-xs text-slate-500" aria-live="polite">{problem}</p>}
            </>
          )}

          {step === "options" && (
            <>
              <Field label="Product stage">
                <Select
                  value={opts.product_stage}
                  onChange={(e) => {
                    setStageTouched(true);
                    setOpts({ ...opts, product_stage: e.target.value });
                  }}
                >
                  {STAGES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
                </Select>
              </Field>
              <Field label="Preferred cloud">
                <Select value={opts.target_cloud} onChange={(e) => setOpts({ ...opts, target_cloud: e.target.value })}>
                  {CLOUDS.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
                </Select>
              </Field>
              <p className="text-sm text-slate-600 dark:text-slate-400">
                Starting creates the project <strong>{projectName.trim()}</strong>, adds your source and queues the review. You will land on the
                review page while it runs.
              </p>
            </>
          )}

          <ErrorNotice error={error} />
          <div className="flex justify-between gap-3 pt-2">
            {idx > 0 ? (
              <Button type="button" variant="secondary" onClick={() => go(STEPS[idx - 1])} disabled={busy}>
                Back
              </Button>
            ) : (
              <span />
            )}
            <Button type="submit" loading={busy} disabled={!canAdvance(step, state)}>
              {step === "options" ? "Start review" : "Continue"}
            </Button>
          </div>
        </form>
      </Card>
      <p className="mt-4 text-center text-xs text-slate-500">
        Prefer to set things up yourself? <Link href="/app/projects/" className="text-brand-600 hover:underline">Go to projects</Link>
      </p>
    </div>
  );
}

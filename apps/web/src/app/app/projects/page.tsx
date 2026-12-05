"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Button, Card, Empty, ErrorNotice, Field, Input, Loading, PageHeader, Select, Table, Td, fmtDate } from "@/components/ui";
import { api, type Page, type Project, type Workspace } from "@/lib/api";
import { newIdempotencyKey } from "@/lib/hooks";

const slugify = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 63);

export default function Projects() {
  const qc = useQueryClient();
  const [filter, setFilter] = useState("");
  const [q, setQ] = useState("");
  const [form, setForm] = useState({ workspace_id: "", name: "", slug: "", description: "" });
  const [idem, setIdem] = useState(newIdempotencyKey);

  const workspaces = useQuery({ queryKey: ["workspaces"], queryFn: () => api<Page<Workspace>>("/api/v1/workspaces?limit=200") });
  const projects = useQuery({
    queryKey: ["projects", filter, q],
    queryFn: () =>
      api<Page<Project>>(`/api/v1/projects?limit=200${filter ? `&workspace_id=${filter}` : ""}${q ? `&q=${encodeURIComponent(q)}` : ""}`),
  });
  const wsName = (id: string) => workspaces.data?.items.find((w) => w.id === id)?.name ?? "—";
  const create = useMutation({
    mutationFn: () =>
      api<Project>("/api/v1/projects", {
        body: {
          workspace_id: form.workspace_id || workspaces.data?.items[0]?.id,
          name: form.name,
          slug: form.slug || slugify(form.name),
          description: form.description || null,
        },
        idempotencyKey: idem,
      }),
    onSuccess: () => {
      setForm({ workspace_id: form.workspace_id, name: "", slug: "", description: "" });
      setIdem(newIdempotencyKey());
      qc.invalidateQueries({ queryKey: ["projects"] });
    },
  });

  return (
    <>
      <PageHeader title="Projects" description="A project is one application or system you want to understand, modernize or migrate." />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card
          title="Projects"
          className="lg:col-span-2"
          actions={
            <div className="flex gap-2">
              <Input aria-label="Search projects" placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} className="w-36 py-1" />
              <Select aria-label="Filter by workspace" value={filter} onChange={(e) => setFilter(e.target.value)} className="w-40 py-1">
                <option value="">All workspaces</option>
                {workspaces.data?.items.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                  </option>
                ))}
              </Select>
            </div>
          }
        >
          {projects.isLoading ? (
            <Loading />
          ) : projects.error ? (
            <ErrorNotice error={projects.error} />
          ) : projects.data?.items.length ? (
            <Table head={["Name", "Workspace", "Created"]}>
              {projects.data.items.map((p) => (
                <tr key={p.id}>
                  <Td>
                    <Link href={`/app/projects/detail/?id=${p.id}`} className="font-medium text-brand-600 hover:underline">
                      {p.name}
                    </Link>
                    {p.description && <p className="text-xs text-slate-500">{p.description}</p>}
                  </Td>
                  <Td>{wsName(p.workspace_id)}</Td>
                  <Td className="text-slate-500">{fmtDate(p.created_at)}</Td>
                </tr>
              ))}
            </Table>
          ) : (
            <Empty title={q || filter ? "No matching projects" : "No projects yet"} />
          )}
        </Card>
        <Card title="New project">
          {workspaces.data?.items.length === 0 ? (
            <Empty title="Create a workspace first">
              <Link href="/app/workspaces/" className="text-brand-600 hover:underline">
                Go to workspaces
              </Link>
            </Empty>
          ) : (
            <form
              className="space-y-4"
              onSubmit={(e) => {
                e.preventDefault();
                create.mutate();
              }}
            >
              <Field label="Workspace">
                <Select value={form.workspace_id} onChange={(e) => setForm({ ...form, workspace_id: e.target.value })}>
                  {workspaces.data?.items.map((w) => (
                    <option key={w.id} value={w.id}>
                      {w.name}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Name">
                <Input required minLength={2} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
              </Field>
              <Field label="Slug">
                <Input value={form.slug} placeholder={slugify(form.name)} onChange={(e) => setForm({ ...form, slug: e.target.value })} />
              </Field>
              <Field label="Description">
                <Input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
              </Field>
              <p className="text-xs text-slate-500">Development, staging and production environments are created automatically.</p>
              <ErrorNotice error={create.error} />
              <Button type="submit" loading={create.isPending}>
                Create project
              </Button>
            </form>
          )}
        </Card>
      </div>
    </>
  );
}

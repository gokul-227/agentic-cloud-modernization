"use client";

import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Badge, Button, Card, Empty, ErrorNotice, Field, Input, Loading, PageHeader, Table, Td, fmtDate } from "@/components/ui";
import { api, type Page, type Workspace } from "@/lib/api";
import { newIdempotencyKey } from "@/lib/hooks";

const slugify = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 63);

export default function Workspaces() {
  const qc = useQueryClient();
  const [archived, setArchived] = useState(false);
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [idem, setIdem] = useState(newIdempotencyKey);

  const list = useInfiniteQuery({
    queryKey: ["workspaces", "list", archived],
    queryFn: ({ pageParam }) =>
      api<Page<Workspace>>(`/api/v1/workspaces?limit=50&include_archived=${archived}${pageParam ? `&cursor=${pageParam}` : ""}`),
    initialPageParam: "",
    getNextPageParam: (p) => p.next_cursor ?? undefined,
  });
  const create = useMutation({
    mutationFn: () => api<Workspace>("/api/v1/workspaces", { body: { name, slug: slug || slugify(name) }, idempotencyKey: idem }),
    onSuccess: () => {
      setName("");
      setSlug("");
      setIdem(newIdempotencyKey());
      qc.invalidateQueries({ queryKey: ["workspaces"] });
    },
  });
  const toggleArchive = useMutation({
    mutationFn: (w: Workspace) => api(`/api/v1/workspaces/${w.id}`, { method: "PATCH", body: { archived: !w.archived_at } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["workspaces"] }),
  });
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <>
      <PageHeader title="Workspaces" description="Workspaces group projects, for example by business unit, product line or client engagement." />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card
          title="All workspaces"
          className="lg:col-span-2"
          actions={
            <label className="flex items-center gap-2 text-xs text-slate-500">
              <input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> Show archived
            </label>
          }
        >
          {list.isLoading ? (
            <Loading />
          ) : list.error ? (
            <ErrorNotice error={list.error} />
          ) : items.length === 0 ? (
            <Empty title="No workspaces yet">Create one to start organizing projects.</Empty>
          ) : (
            <>
              <Table head={["Name", "Slug", "Created", ""]}>
                {items.map((w) => (
                  <tr key={w.id}>
                    <Td>
                      <span className="font-medium">{w.name}</span> {w.archived_at && <Badge tone="amber">archived</Badge>}
                    </Td>
                    <Td className="font-mono text-xs">{w.slug}</Td>
                    <Td className="text-slate-500">{fmtDate(w.created_at)}</Td>
                    <Td className="text-right">
                      <Button variant="ghost" onClick={() => toggleArchive.mutate(w)}>
                        {w.archived_at ? "Restore" : "Archive"}
                      </Button>
                    </Td>
                  </tr>
                ))}
              </Table>
              {list.hasNextPage && (
                <Button variant="secondary" className="mt-4" loading={list.isFetchingNextPage} onClick={() => list.fetchNextPage()}>
                  Load more
                </Button>
              )}
              <ErrorNotice error={toggleArchive.error} />
            </>
          )}
        </Card>
        <Card title="New workspace">
          <form
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              create.mutate();
            }}
          >
            <Field label="Name">
              <Input required minLength={2} value={name} onChange={(e) => setName(e.target.value)} />
            </Field>
            <Field label="Slug" hint="Lowercase letters, numbers and dashes.">
              <Input value={slug} placeholder={slugify(name)} onChange={(e) => setSlug(e.target.value)} />
            </Field>
            <ErrorNotice error={create.error} />
            <Button type="submit" loading={create.isPending}>
              Create workspace
            </Button>
          </form>
        </Card>
      </div>
    </>
  );
}

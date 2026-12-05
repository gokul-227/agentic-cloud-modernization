"use client";

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Badge, Button, Card, Empty, ErrorNotice, Input, Loading, PageHeader, Table, Td, fmtDate } from "@/components/ui";
import { api, type AuditEvent } from "@/lib/api";

export default function Audit() {
  const [action, setAction] = useState("");
  const list = useInfiniteQuery({
    queryKey: ["audit", action],
    queryFn: ({ pageParam }) =>
      api<{ items: AuditEvent[]; next_cursor: number | null }>(
        `/api/v1/audit-events?limit=50${action ? `&action=${encodeURIComponent(action)}` : ""}${pageParam ? `&cursor=${pageParam}` : ""}`,
      ),
    initialPageParam: 0,
    getNextPageParam: (p) => p.next_cursor ?? undefined,
    retry: false,
  });
  const verify = useQuery({
    queryKey: ["audit", "verify"],
    queryFn: () => api<{ valid: boolean; events_checked: number; first_broken_event_id: number | null }>("/api/v1/audit-events/verify"),
    enabled: false,
  });
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <>
      <PageHeader
        title="Audit log"
        description="Append-only record of every action by people, API keys and agents. Each entry is hash-chained to the previous one, so tampering is detectable."
        actions={
          <div className="flex items-center gap-3">
            {verify.data && (
              <Badge tone={verify.data.valid ? "green" : "red"}>
                {verify.data.valid ? `Chain intact · ${verify.data.events_checked} events` : `Chain broken at #${verify.data.first_broken_event_id}`}
              </Badge>
            )}
            <Button variant="secondary" loading={verify.isFetching} onClick={() => verify.refetch()}>
              Verify integrity
            </Button>
          </div>
        }
      />
      <ErrorNotice error={verify.error} />
      <Card
        title="Events"
        actions={<Input aria-label="Filter by action" placeholder="Filter: e.g. member.removed" value={action} onChange={(e) => setAction(e.target.value)} className="w-56 py-1" />}
      >
        {list.isLoading ? (
          <Loading />
        ) : list.error ? (
          <ErrorNotice error={list.error} />
        ) : items.length === 0 ? (
          <Empty title="No events" />
        ) : (
          <>
            <Table head={["#", "Time", "Actor", "Action", "Resource", "Details"]}>
              {items.map((e) => (
                <tr key={e.id}>
                  <Td className="tabular-nums text-slate-500">{e.id}</Td>
                  <Td className="whitespace-nowrap text-slate-500">{fmtDate(e.occurred_at)}</Td>
                  <Td>
                    <Badge>{e.actor_type}</Badge> <span className="font-mono text-[11px]">{e.actor_id.slice(0, 8)}</span>
                  </Td>
                  <Td className="font-mono text-xs">{e.action}</Td>
                  <Td className="text-xs">
                    {e.resource_type} <span className="font-mono text-slate-500">{e.resource_id?.slice(0, 8)}</span>
                  </Td>
                  <Td className="max-w-xs truncate font-mono text-[11px] text-slate-500">{JSON.stringify(e.details)}</Td>
                </tr>
              ))}
            </Table>
            {list.hasNextPage && (
              <Button variant="secondary" className="mt-4" loading={list.isFetchingNextPage} onClick={() => list.fetchNextPage()}>
                Load more
              </Button>
            )}
          </>
        )}
      </Card>
    </>
  );
}

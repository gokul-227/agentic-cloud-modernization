"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { statusTone } from "@/components/review/ProductReview";
import { Badge, Card, Empty, ErrorNotice, Loading, PageHeader, Table, Td, fmtDate } from "@/components/ui";
import { api, type Page, type Project, type Review } from "@/lib/api";
import { SEV_TONE, countsSummary } from "@/lib/reviewDetails";

export default function Reviews() {
  const reviews = useQuery({ queryKey: ["reviews", "all"], queryFn: () => api<Page<Review>>("/api/v1/reviews") });
  const projects = useQuery({ queryKey: ["projects", "all"], queryFn: () => api<Page<Project>>("/api/v1/projects?limit=200") });
  const name = (id: string) => projects.data?.items.find((p) => p.id === id)?.name ?? "Project";
  return (
    <>
      <PageHeader title="Product reviews" description="End-to-end reviews of requirements, architecture, cloud, code, security, performance and cost. Start one from a project." />
      <Card>
        {reviews.isLoading ? <Loading /> : !reviews.data?.items.length ? (
          <Empty title="No reviews yet">
            Open a <Link className="text-brand-600 hover:underline" href="/app/projects/">project</Link>, add requirements or code, and start a review.
          </Empty>
        ) : (
          <Table head={["Project", "Started", "Stage", "Score", "Findings", "Status"]}>
            {reviews.data.items.map((r) => (
              <tr key={r.id}>
                <Td><Link className="text-brand-600 hover:underline" href={`/app/reviews/detail/?id=${r.id}`}>{name(r.project_id)}</Link></Td>
                <Td className="text-slate-500">{fmtDate(r.created_at)}</Td>
                <Td>{r.product_stage}</Td>
                <Td className="font-semibold">{r.overall_score != null ? Math.round(r.overall_score) : "—"}</Td>
                <Td>
                  <span className="flex flex-wrap gap-1">
                    {countsSummary(r.finding_counts).severities
                      .filter((x) => x.severity !== "info")
                      .map(({ severity, count }) => <Badge key={severity} tone={SEV_TONE[severity]}>{count} {severity}</Badge>)}
                  </span>
                </Td>
                <Td><Badge tone={statusTone(r.status)}>{r.status}</Badge></Td>
              </tr>
            ))}
          </Table>
        )}
        <ErrorNotice error={reviews.error} />
      </Card>
    </>
  );
}

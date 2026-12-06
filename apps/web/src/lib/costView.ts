/** Parses profile.cost (deterministic cost & efficiency analysis) and per-cloud pricing guidance. No prices. */
import { targetClouds } from "@/lib/architecture";

export type Impact = "low" | "medium" | "high";
export type CostCloud = "aws" | "azure" | "gcp";
export const COST_CLOUDS: CostCloud[] = ["aws", "azure", "gcp"];

export type CostDriver = { driver: string; count: number; source: string; level: string };
export type CostEvidence = { path: string; line?: number; detail?: string };
export type CostOpportunity = {
  rule_id: string;
  title: string;
  impact: Impact;
  effort: string;
  description: string;
  recommendation: string;
  occurrences: number;
  evidence: CostEvidence[];
  clouds: Partial<Record<CostCloud, string>>;
};
export type PricingRow = { name: string; service: string; pricing: string };
export type CloudCostDriver = { driver: string; effect: string; detail: string };
export type CloudCost = { level: string; drivers: CloudCostDriver[] };
export type CostView = {
  source: string;
  byCloud: Partial<Record<CostCloud, CloudCost>>;
  drivers: CostDriver[];
  opportunities: CostOpportunity[];
  pricing: Record<CostCloud, PricingRow[]>;
};

const str = (v: unknown): string => (typeof v === "string" ? v : "");
const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const IMPACTS: Impact[] = ["high", "medium", "low"];

export function costView(profile: Record<string, unknown> | null | undefined): CostView | null {
  const cost = obj(profile?.cost);
  const drivers = arr(cost.drivers)
    .map(obj)
    .filter((d) => str(d.driver))
    .map((d) => ({ driver: str(d.driver), count: Number(d.count) || 0, source: str(d.source), level: str(d.level) }));
  const opportunities = arr(cost.opportunities)
    .map(obj)
    .filter((o) => str(o.title))
    .map((o) => {
      const clouds = obj(o.clouds);
      return {
        rule_id: str(o.rule_id),
        title: str(o.title),
        impact: (IMPACTS.includes(o.impact as Impact) ? o.impact : "low") as Impact,
        effort: str(o.effort),
        description: str(o.description),
        recommendation: str(o.recommendation),
        occurrences: Number(o.occurrences) || 0,
        evidence: arr(o.evidence)
          .map(obj)
          .filter((e) => str(e.path))
          .map((e) => ({ path: str(e.path), line: typeof e.line === "number" ? e.line : undefined, detail: str(e.detail) || undefined })),
        clouds: Object.fromEntries(COST_CLOUDS.filter((c) => str(clouds[c])).map((c) => [c, str(clouds[c])])),
      };
    })
    .sort((a, b) => IMPACTS.indexOf(a.impact) - IMPACTS.indexOf(b.impact));
  const clouds = targetClouds(profile?.target_architectures);
  const pricing = Object.fromEntries(
    COST_CLOUDS.map((c) => [
      c,
      arr(obj(clouds[c]).rows)
        .map(obj)
        .filter((r) => str(r.pricing))
        .map((r) => ({ name: str(r.name), service: str(r.service), pricing: str(r.pricing) })),
    ]),
  ) as Record<CostCloud, PricingRow[]>;
  const rawByCloud = obj(cost.by_cloud);
  const byCloud = Object.fromEntries(
    COST_CLOUDS.filter((c) => str(obj(rawByCloud[c]).level)).map((c) => {
      const b = obj(rawByCloud[c]);
      return [
        c,
        {
          level: str(b.level),
          drivers: arr(b.drivers)
            .map(obj)
            .filter((d) => str(d.driver))
            .map((d) => ({ driver: str(d.driver), effect: str(d.effect), detail: str(d.detail) })),
        },
      ];
    }),
  ) as Partial<Record<CostCloud, CloudCost>>;
  const hasByCloud = Object.keys(byCloud).length > 0;
  if (!drivers.length && !opportunities.length && !hasByCloud && !COST_CLOUDS.some((c) => pricing[c].length)) return null;
  return { source: str(cost.source), byCloud, drivers, opportunities, pricing };
}

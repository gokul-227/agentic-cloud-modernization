/** Current vs target architecture on a review report. Graph and diagrams are computed by rules in the
 * API (no AI); only the migration narrative is AI-generated and labelled so. */

import { CLOUD_KEYS, type CloudKey } from "@/lib/cloudOptions";

export type ArchEvidence = { path: string; env?: string };
export type ArchNode = {
  id: string;
  name: string;
  kind: string;
  tech: string;
  ports: number[];
  origin: string;
  evidence: ArchEvidence[];
};
export type ArchEdge = { source: string; target: string; kind: string; basis: "declared" | "inferred" };
export type TargetRow = {
  component: string;
  name: string;
  kind: string;
  current: string;
  service: string;
  strategy: string;
  evidence: string[];
};
export type NarrativePhase = { name: string; components: { id: string; strategy: string; why: string }[] };
export type ArchitectureView = {
  nodes: ArchNode[];
  edges: ArchEdge[];
  auth: { approach: string; evidence: ArchEvidence[] }[];
  currentMermaid: string;
  targets: Partial<Record<CloudKey, { rows: TargetRow[]; mermaid: string }>>;
  narrative: { phases: NarrativePhase[]; risks: string[]; rationale: string; model?: string } | null;
  /** AI-suggested strategy per graph component id (from the migration phases). */
  aiStrategies: Record<string, string>;
  narrativeUnavailable: string | null;
  /** Set when the API capped the graph; total is the number of components it detected. */
  truncated: { shown: number; total: number } | null;
};

const arr = <T,>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : []);
const str = (v: unknown): string => (typeof v === "string" ? v : "");

/** Normalise review.profile into a view model, or null when the review has no architecture graph. */
export function architectureView(profile: Record<string, unknown>): ArchitectureView | null {
  const graph = (profile.current_architecture ?? null) as Record<string, unknown> | null;
  const nodes = arr<ArchNode>(graph?.nodes);
  if (!nodes.length) return null;
  const t = (profile.target_architectures ?? {}) as Record<string, unknown>;
  const targets: ArchitectureView["targets"] = {};
  for (const k of CLOUD_KEYS) {
    const v = t[k] as Record<string, unknown> | undefined;
    if (v && str(v.mermaid)) targets[k] = { rows: arr<TargetRow>(v.rows), mermaid: str(v.mermaid) };
  }
  const n = (profile.architecture_narrative ?? null) as Record<string, unknown> | null;
  const known = new Set(nodes.map((x) => x.id));
  const phases = arr<NarrativePhase>(n?.phases)
    .map((p) => ({ ...p, components: arr<NarrativePhase["components"][number]>(p.components).filter((c) => known.has(c.id)) }))
    .filter((p) => p.components.length);
  const aiStrategies: Record<string, string> = {};
  const rawMap = (n?.strategies ?? {}) as Record<string, unknown>;
  for (const [id, v] of Object.entries(rawMap)) if (known.has(id) && typeof v === "string") aiStrategies[id] = v;
  for (const p of phases) for (const c of p.components) aiStrategies[c.id] ??= c.strategy;
  return {
    nodes,
    aiStrategies,
    edges: arr<ArchEdge>(graph?.edges),
    auth: arr(graph?.auth),
    currentMermaid: str(t.current_mermaid),
    targets,
    narrative: phases.length ? { phases, risks: arr<string>(n?.risks), rationale: str(n?.rationale), model: str(n?.model) || undefined } : null,
    truncated: graph?.truncated === true ? { shown: nodes.length, total: Math.max(nodes.length, Number(graph.total_nodes) || 0) } : null,
    narrativeUnavailable: n && !phases.length ? str(n.unavailable) || "no usable migration plan" : null,
  };
}

/** Visible notice for a capped graph, e.g. "Large repository: showing 40 of 63 detected components." */
export function truncationNotice(view: ArchitectureView): string | null {
  const t = view.truncated;
  if (!t) return null;
  return t.total > t.shown
    ? `Large repository: showing ${t.shown} of ${t.total} detected components.`
    : `Large repository: showing the first ${t.shown} detected components.`;
}

export const STRATEGY_LABEL: Record<string, string> = {
  rehost: "Rehost",
  replatform: "Replatform",
  refactor: "Refactor",
  retain: "Retain",
  retire: "Retire",
};

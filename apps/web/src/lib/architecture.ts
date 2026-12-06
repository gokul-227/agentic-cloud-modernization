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
  language?: string;
  framework?: string;
  protocol?: string;
};
export type ArchEdge = { source: string; target: string; kind: string; basis: "declared" | "inferred"; protocol?: string };
export type ArchJob = { name: string; kind: string; evidence: ArchEvidence[] };
export type ArchTooling = { name: string; kind?: string; reason?: string; evidence: ArchEvidence[] };
export type TargetView = { rows: TargetRow[]; mermaid: string; platform: string | null };
export type TargetRow = {
  component: string;
  name: string;
  kind: string;
  current: string;
  service: string;
  strategy: string;
  evidence: string[];
  /** The component already runs on this cloud (service is its current name). */
  existing?: boolean;
  /** e.g. why a Next.js app is server-rendered. */
  note?: string;
};
export type NarrativePhase = { name: string; components: { id: string; strategy: string; why: string }[] };
export type ArchitectureView = {
  nodes: ArchNode[];
  /** Requirements-only review: components are proposed from the requirement text, not detected in code. */
  proposed: boolean;
  edges: ArchEdge[];
  auth: { approach: string; evidence: ArchEvidence[] }[];
  currentMermaid: string;
  targets: Partial<Record<CloudKey, TargetView>>;
  /** Why one compute platform was chosen for all long-running containers (same for every cloud). */
  platformReason: string | null;
  jobs: ArchJob[];
  /** Load generators / test harnesses: listed separately, never migrated. */
  tooling: ArchTooling[];
  narrative: { phases: NarrativePhase[]; risks: string[]; rationale: string; model?: string } | null;
  /** AI-suggested strategy per graph component id (from the migration phases). */
  aiStrategies: Record<string, string>;
  narrativeUnavailable: string | null;
  /** Example/demo manifests kept out of the graph, e.g. "11 demo manifests hidden". */
  demoHidden?: string | null;
  /** Set when the API capped the graph; total is the number of components it detected. */
  truncated: { shown: number; total: number; label?: string } | null;
};

const arr = <T,>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : []);
const str = (v: unknown): string => (typeof v === "string" ? v : "");

/** Normalise review.profile into a view model, or null when the review has no architecture graph. */
/** Per-cloud target blocks: new shape `{clouds: {aws, azure, gcp}, ...meta}` or older reviews with the
 * cloud keys mixed into the top level next to metadata strings. */
export function targetClouds(targets: unknown): Partial<Record<CloudKey, Record<string, unknown>>> {
  const t = targets && typeof targets === "object" && !Array.isArray(targets) ? (targets as Record<string, unknown>) : {};
  const src = (t.clouds && typeof t.clouds === "object" ? t.clouds : t) as Record<string, unknown>;
  const out: Partial<Record<CloudKey, Record<string, unknown>>> = {};
  for (const k of CLOUD_KEYS) {
    const v = src[k];
    if (v && typeof v === "object" && !Array.isArray(v)) out[k] = v as Record<string, unknown>;
  }
  return out;
}

export function architectureView(profile: Record<string, unknown>): ArchitectureView | null {
  const t = (profile.target_architectures ?? {}) as Record<string, unknown>;
  const proposedRaw = t.basis === "requirements" ? ((t.proposed ?? null) as Record<string, unknown> | null) : null;
  const graph = (profile.current_architecture ?? proposedRaw) as Record<string, unknown> | null;
  const nodes = arr<ArchNode>(graph?.nodes).map((n) => ({ ...n, evidence: arr<ArchEvidence>(n.evidence), ports: arr<number>(n.ports) }));
  if (!nodes.length) return null;
  const proposed = !profile.current_architecture && !!proposedRaw;
  const targets: ArchitectureView["targets"] = {};
  for (const [k, v] of Object.entries(targetClouds(t)) as [CloudKey, Record<string, unknown>][]) {
    if (str(v.mermaid)) targets[k] = { rows: arr<TargetRow>(v.rows), mermaid: str(v.mermaid), platform: str(v.platform) || null };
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
    proposed,
    aiStrategies,
    edges: arr<ArchEdge>(graph?.edges),
    auth: arr(graph?.auth),
    currentMermaid: proposed ? str(proposedRaw?.mermaid) : str(t.current_mermaid),
    platformReason: str((t.platform as Record<string, unknown> | undefined)?.reason) || null,
    jobs: arr<ArchJob>(graph?.jobs).map((j) => ({ ...j, evidence: arr<ArchEvidence>(j.evidence) })),
    tooling: arr<ArchTooling>(graph?.tooling).map((x) => ({ ...x, evidence: arr<ArchEvidence>(x.evidence) })),
    targets,
    narrative: phases.length ? { phases, risks: arr<string>(n?.risks), rationale: str(n?.rationale), model: str(n?.model) || undefined } : null,
    truncated:
      graph?.truncated === true
        ? {
            shown: nodes.length,
            total: Math.max(nodes.length, Number(graph.total_nodes) || 0),
            label: str((graph.truncation as Record<string, unknown> | undefined)?.label) || undefined,
          }
        : null,
    demoHidden: demoNotice(graph?.demo),
    narrativeUnavailable: n && !phases.length ? str(n.unavailable) || "no usable migration plan" : null,
  };
}

/** "N demo manifests hidden" for example/demo/sample manifests kept out of the graph, else null. */
export function demoNotice(demo: unknown): string | null {
  if (!demo || typeof demo !== "object") return null;
  const d = demo as Record<string, unknown>;
  const n = Number(d.manifests) || 0;
  if (!n) return null;
  return str(d.label) || `${n} demo manifest${n === 1 ? "" : "s"} hidden`;
}

/** Visible notice for a capped graph, e.g. "Large repository: showing 40 of 63 detected components." */
export function truncationNotice(view: ArchitectureView): string | null {
  const t = view.truncated;
  if (!t) return null;
  if (t.label) return `Large repository: ${t.label.charAt(0).toLowerCase()}${t.label.slice(1)}.`;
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
  new: "New (proposed)",
  build: "Build",
};

/** Visual style per component kind; colours are shared by the table badges and the Mermaid classes. */
export type KindStyle = { label: string; fill: string; stroke: string; badge: string };
const STYLE = (label: string, fill: string, stroke: string, badge: string): KindStyle => ({ label, fill, stroke, badge });
export const KIND_STYLE: Record<string, KindStyle> = {
  service: STYLE("Service", "#e0f2fe", "#0284c7", "bg-sky-50 text-sky-800 dark:bg-sky-950 dark:text-sky-200"),
  frontend: STYLE("Frontend", "#e0e7ff", "#4f46e5", "bg-indigo-50 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200"),
  worker: STYLE("Worker", "#e0f2fe", "#0369a1", "bg-sky-50 text-sky-800 dark:bg-sky-950 dark:text-sky-200"),
  function: STYLE("Function", "#e0f2fe", "#0369a1", "bg-sky-50 text-sky-800 dark:bg-sky-950 dark:text-sky-200"),
  cron: STYLE("Scheduled", "#e0f2fe", "#0369a1", "bg-sky-50 text-sky-800 dark:bg-sky-950 dark:text-sky-200"),
  database: STYLE("Database", "#dcfce7", "#16a34a", "bg-emerald-50 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200"),
  cache: STYLE("Cache", "#dcfce7", "#15803d", "bg-emerald-50 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200"),
  storage: STYLE("Storage", "#dcfce7", "#15803d", "bg-emerald-50 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200"),
  search: STYLE("Search", "#dcfce7", "#15803d", "bg-emerald-50 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200"),
  queue: STYLE("Queue", "#ffedd5", "#ea580c", "bg-orange-50 text-orange-800 dark:bg-orange-950 dark:text-orange-200"),
  ai: STYLE("AI model", "#f3e8ff", "#9333ea", "bg-purple-50 text-purple-800 dark:bg-purple-950 dark:text-purple-200"),
  identity: STYLE("Identity", "#fce7f3", "#db2777", "bg-pink-50 text-pink-800 dark:bg-pink-950 dark:text-pink-200"),
  config: STYLE("Config", "#f1f5f9", "#64748b", "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"),
  network: STYLE("Network", "#ccfbf1", "#0d9488", "bg-teal-50 text-teal-800 dark:bg-teal-950 dark:text-teal-200"),
  external: STYLE("External", "#fef9c3", "#ca8a04", "bg-yellow-50 text-yellow-800 dark:bg-yellow-950 dark:text-yellow-200"),
};
const DEFAULT_STYLE = STYLE("Other", "#f8fafc", "#94a3b8", "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300");
export function kindStyle(kind: string): KindStyle {
  return KIND_STYLE[kind] ?? { ...DEFAULT_STYLE, label: kind ? kind.charAt(0).toUpperCase() + kind.slice(1) : "Other" };
}

/** Mermaid node id the API generator uses for a component id (cloud_map._mid). */
export const mermaidId = (id: string) => "n_" + id.replace(/[^A-Za-z0-9_]/g, "_");
const cssClass = (kind: string) => "k_" + kind.replace(/[^A-Za-z0-9_]/g, "_");

/** Adds per-kind classDefs and protocol labels (e.g. "calls gRPC") to an API-generated Mermaid chart. */
export function styleMermaid(chart: string, nodes: Pick<ArchNode, "id" | "kind">[], edges: Pick<ArchEdge, "source" | "target" | "protocol">[] = []): string {
  if (!chart.trim()) return chart;
  const proto = new Map(edges.filter((e) => e.protocol).map((e) => [`${mermaidId(e.source)} ${mermaidId(e.target)}`, e.protocol!.replace(/[^A-Za-z0-9 ._/-]/g, "")]));
  const lines = chart.split("\n").map((line) => {
    const m = /^(\s*)(\S+) (-->|-\.->)\|([^|]*)\| (\S+)\s*$/.exec(line);
    const p = m && proto.get(`${m[2]} ${m[5]}`);
    return m && p && !m[4].includes(p) ? `${m[1]}${m[2]} ${m[3]}|${m[4]} ${p}| ${m[5]}` : line;
  });
  const byKind = new Map<string, string[]>();
  for (const n of nodes) byKind.set(n.kind, [...(byKind.get(n.kind) ?? []), mermaidId(n.id)]);
  for (const [kind, ids] of byKind) {
    const s = kindStyle(kind);
    lines.push(`  classDef ${cssClass(kind)} fill:${s.fill},stroke:${s.stroke},color:#0f172a`);
    lines.push(`  class ${ids.join(",")} ${cssClass(kind)}`);
  }
  return lines.join("\n");
}

/** Target rows whose service is "current: <service>" are resources that already exist on that cloud. */
export function existingResource(service: string, existing?: boolean): { existing: boolean; service: string } {
  const m = /^current:\s*(.*)$/i.exec(service ?? "");
  return m ? { existing: true, service: m[1] } : { existing: !!existing, service: service ?? "" };
}

import { describe, expect, it } from "vitest";
import { architectureView, truncationNotice } from "./architecture";

const graph = {
  nodes: [
    { id: "api", name: "api", kind: "service", tech: "Express", ports: [3000], origin: "compose", evidence: [{ path: "docker-compose.yml" }] },
    { id: "db", name: "db", kind: "database", tech: "PostgreSQL", ports: [], origin: "compose", evidence: [{ path: "docker-compose.yml" }] },
  ],
  edges: [{ source: "api", target: "db", kind: "depends_on", basis: "declared" }],
  auth: [{ approach: "JWT bearer tokens", evidence: [{ path: "api/package.json" }] }],
};
const target = (svc: string) => ({ rows: [{ component: "db", name: "db", kind: "database", current: "PostgreSQL", service: svc, strategy: "replatform", evidence: [] }], mermaid: "flowchart LR" });

describe("architectureView", () => {
  it("returns null without a graph (requirements-only or older reviews)", () => {
    expect(architectureView({})).toBeNull();
    expect(architectureView({ current_architecture: { nodes: [] } })).toBeNull();
  });

  it("keeps targets per cloud and filters AI phases to known components", () => {
    const v = architectureView({
      current_architecture: graph,
      target_architectures: { current_mermaid: "flowchart LR\n n_api", aws: target("RDS"), gcp: target("Cloud SQL") },
      architecture_narrative: {
        origin: "ai",
        phases: [
          { name: "Data", components: [{ id: "db", strategy: "replatform", why: "managed" }, { id: "ghost", strategy: "refactor", why: "" }] },
          { name: "Empty", components: [{ id: "nope", strategy: "rehost", why: "" }] },
        ],
        risks: ["cutover"],
        rationale: "data first",
      },
    })!;
    expect(Object.keys(v.targets)).toEqual(["aws", "gcp"]);
    expect(v.currentMermaid.startsWith("flowchart")).toBe(true);
    expect(v.narrative?.phases).toHaveLength(1);
    expect(v.narrative?.phases[0].components.map((c) => c.id)).toEqual(["db"]);
    expect(v.narrativeUnavailable).toBeNull();
    expect(v.aiStrategies).toEqual({ db: "replatform" });
  });

  it("uses the API's per-component strategy map, ignoring unknown ids", () => {
    const v = architectureView({
      current_architecture: graph,
      architecture_narrative: {
        origin: "ai",
        phases: [{ name: "P", components: [{ id: "api", strategy: "rehost", why: "" }] }],
        strategies: { api: "refactor", ghost: "retire" },
      },
    })!;
    expect(v.aiStrategies).toEqual({ api: "refactor" });
  });

  it("reports why the AI plan is missing", () => {
    const v = architectureView({ current_architecture: graph, architecture_narrative: { origin: "ai", unavailable: "rate limited" } })!;
    expect(v.narrative).toBeNull();
    expect(v.narrativeUnavailable).toBe("rate limited");
  });

  it("exposes a truncation notice with the detected total", () => {
    const big = architectureView({ current_architecture: { ...graph, truncated: true, total_nodes: 63 } })!;
    expect(big.truncated).toEqual({ shown: 2, total: 63 });
    expect(truncationNotice(big)).toBe("Large repository: showing 2 of 63 detected components.");
    const old = architectureView({ current_architecture: { ...graph, truncated: true } })!;
    expect(truncationNotice(old)).toBe("Large repository: showing the first 2 detected components.");
    expect(truncationNotice(architectureView({ current_architecture: graph })!)).toBeNull();
  });
});

import { describe, expect, it } from "vitest";
import { architectureView, demoNotice, existingResource, kindStyle, mermaidId, styleMermaid, truncationNotice } from "./architecture";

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

describe("architecture extras", () => {
  it("reads jobs, tooling, platform reason, per-cloud platform and the API truncation label", () => {
    const v = architectureView({
      current_architecture: {
        ...graph,
        jobs: [{ name: "migrate", kind: "Kubernetes Job", evidence: [{ path: "k8s/job.yaml" }] }],
        tooling: [{ name: "locust", kind: "tooling", reason: "load generator", evidence: [{ path: "load/Dockerfile" }] }],
        truncated: true,
        total_nodes: 90,
        truncation: { rule: "most_connected", label: "Showing the 2 most connected of 90 components and 1 of 5 connections" },
      },
      target_architectures: { platform: { key: "containers", reason: "Compose only." }, aws: { ...target("RDS"), platform: "Amazon ECS on AWS Fargate" } },
    })!;
    expect(v.jobs[0].name).toBe("migrate");
    expect(v.tooling[0].reason).toBe("load generator");
    expect(v.platformReason).toBe("Compose only.");
    expect(v.targets.aws?.platform).toBe("Amazon ECS on AWS Fargate");
    expect(truncationNotice(v)).toBe("Large repository: showing the 2 most connected of 90 components and 1 of 5 connections.");
  });

  it("styles kinds and falls back for unknown ones", () => {
    expect(kindStyle("ai").label).toBe("AI model");
    expect(kindStyle("identity").stroke).not.toBe(kindStyle("network").stroke);
    expect(kindStyle("mystery").label).toBe("Mystery");
  });

  it("adds classDefs and protocol labels to Mermaid", () => {
    const chart = ["flowchart LR", '  n_web["web"]', '  n_api["api"]', "  n_web -.->|calls| n_api"].join("\n");
    const out = styleMermaid(chart, [{ id: "web", kind: "frontend" }, { id: "api", kind: "service" }], [{ source: "web", target: "api", protocol: "gRPC" }]);
    expect(out).toContain("n_web -.->|calls gRPC| n_api");
    expect(out).toContain("class n_api k_service");
    expect(out).toMatch(/classDef k_frontend fill:#[0-9a-f]{6}/);
    expect(styleMermaid("", [])).toBe("");
    expect(mermaidId("my-svc.v2")).toBe("n_my_svc_v2");
  });

  it("detects existing resources", () => {
    expect(existingResource("current: Amazon RDS")).toEqual({ existing: true, service: "Amazon RDS" });
    expect(existingResource("Cloud SQL")).toEqual({ existing: false, service: "Cloud SQL" });
  });
});

describe("demoNotice", () => {
  it("reports hidden demo manifests and nothing otherwise", () => {
    expect(demoNotice({ manifests: 9, hidden: 9, label: "9 demo manifests hidden" })).toBe("9 demo manifests hidden");
    expect(demoNotice({ manifests: 1 })).toBe("1 demo manifest hidden");
    expect(demoNotice(undefined)).toBeNull();
    expect(demoNotice({ manifests: 0 })).toBeNull();
  });
});

import { describe, expect, it } from "vitest";
import { architectureView, existingResource, targetClouds } from "./architecture";
import { cloudView, recommendationCopy } from "./cloudOptions";
import { costView } from "./costView";

const graph = {
  nodes: [{ id: "db", name: "db", kind: "database", tech: "PostgreSQL", ports: [], origin: "compose", evidence: [{ path: "docker-compose.yml" }] }],
  edges: [],
};
const target = (svc: string) => ({ rows: [{ component: "db", name: "db", kind: "database", current: "PostgreSQL", service: svc, strategy: "replatform", evidence: [] }], mermaid: "flowchart LR" });

describe("target_architectures shapes", () => {
  it("reads the new {clouds} shape and old top-level cloud keys", () => {
    const now = architectureView({ current_architecture: graph, target_architectures: { current_mermaid: "flowchart LR", source: "deterministic", clouds: { azure: target("Azure SQL") } } });
    expect(Object.keys(now!.targets)).toEqual(["azure"]);
    const old = architectureView({ current_architecture: graph, target_architectures: { current_mermaid: "flowchart LR", source: "deterministic", aws: target("RDS") } });
    expect(old!.targets.aws?.rows[0].service).toBe("RDS");
    expect(targetClouds({ source: "x", current_mermaid: "y", aws: { rows: [] } })).toEqual({ aws: { rows: [] } });
    expect(targetClouds(null)).toEqual({});
  });

  it("shows a proposed architecture for requirements-only reviews", () => {
    const v = architectureView({
      target_architectures: {
        basis: "requirements",
        proposed: { nodes: [{ id: "queue", name: "Queue", kind: "queue", tech: "Queue", origin: "requirements", evidence: [{ path: "reqs.md" }] }], edges: [], mermaid: "flowchart LR\n n_queue" },
        clouds: { gcp: { rows: [{ component: "queue", name: "Queue", kind: "queue", current: null, service: "Pub/Sub", strategy: "new", evidence: [] }], mermaid: "flowchart LR" } },
      },
    });
    expect(v?.proposed).toBe(true);
    expect(v?.currentMermaid).toContain("n_queue");
    expect(v?.targets.gcp?.rows[0].service).toBe("Pub/Sub");
  });

  it("uses the existing flag as well as the legacy current: prefix", () => {
    expect(existingResource("Azure Key Vault", true)).toEqual({ existing: true, service: "Azure Key Vault" });
    expect(existingResource("current: Azure Key Vault")).toEqual({ existing: true, service: "Azure Key Vault" });
    expect(existingResource("Amazon RDS for SQL Server")).toEqual({ existing: false, service: "Amazon RDS for SQL Server" });
  });

  it("costView reads pricing from the new {clouds} shape", () => {
    const v = costView({ target_architectures: { source: "deterministic", clouds: { gcp: { rows: [{ name: "api", service: "Cloud Run", pricing: "per request" }] } } } });
    expect(v?.pricing.gcp).toEqual([{ name: "api", service: "Cloud Run", pricing: "per request" }]);
  });
});

describe("deterministic ranking", () => {
  const reco = {
    recommended: "azure",
    confidence: "strong",
    invested: ["azure"],
    reason: "Azure ranks first on the evidence.",
    ranked: [
      { cloud: "azure", score: 12, signals: [{ id: "stack.dotnet", cloud: "azure", category: "stack", weight: 3, detail: ".NET" }] },
      { cloud: "aws", score: 0, signals: [] },
    ],
    notes: [{ id: "req.regions", detail: "Regions mentioned: uk" }],
    relative_cost: { azure: { level: "lower", reasoning: "SQL Server licensing" }, aws: { level: "bogus" } },
  };
  it("falls back to the rule-based recommendation without AI options", () => {
    const v = cloudView({ cloud_recommendation: reco }, null);
    expect(v.recommended).toBe("azure");
    expect(v.reason).toBe("Azure ranks first on the evidence.");
    expect(v.source).toBe("deterministic");
    expect(v.ranking?.costs).toEqual({ azure: { level: "lower", reasoning: "SQL Server licensing" } });
    expect(v.ranking?.notes).toEqual(["Regions mentioned: uk"]);
  });
  it("prefers the AI pick when present and ignores malformed rankings", () => {
    const v = cloudView({ ai: { recommended_cloud: "gcp", recommendation_source: "ai_override" }, cloud_recommendation: reco }, null);
    expect(v.recommended).toBe("gcp");
    expect(v.source).toBe("ai_override");
    expect(cloudView({ cloud_recommendation: { recommended: "oracle" } }, null).ranking).toBeNull();
  });
});

describe("low-confidence cloud recommendation", () => {
  const ranked = (["aws", "azure", "gcp"] as const).map((c) => ({ cloud: c, score: 1, signals: [] }));
  it("shows no single pick when the ranking is undecided", () => {
    const v = cloudView(
      {
        ai: { cloud_options: {}, recommended_cloud: null, undecided: true, confidence: "low", recommendation_reason: "No strong preference: any of the three clouds fits this workload." },
        cloud_recommendation: { recommended: null, undecided: true, leading: "aws", confidence: "low", invested: [], ranked, notes: [], reason: "No strong preference" },
      },
      null,
    );
    expect(v.recommended).toBeNull();
    expect(v.undecided).toBe(true);
    expect(v.lowConfidence).toBe(true);
    expect(v.ranking?.undecided).toBe(true);
    expect(recommendationCopy(v)?.heading).toContain("No strong preference");
  });
  it("marks a preference-driven pick as low confidence", () => {
    const v = cloudView({ cloud_recommendation: { recommended: "azure", undecided: false, confidence: "low", invested: [], ranked, notes: [], reason: "Low confidence" } }, "azure");
    expect(v.recommended).toBe("azure");
    expect(recommendationCopy(v)?.heading).toBe("Our recommendation: Azure (low confidence).");
  });
});

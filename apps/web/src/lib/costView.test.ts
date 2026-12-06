import { describe, expect, it } from "vitest";
import { costView } from "./costView";

describe("costView", () => {
  it("returns null without cost data", () => {
    expect(costView({})).toBeNull();
    expect(costView(null)).toBeNull();
  });

  it("parses drivers, sorts opportunities by impact and collects pricing rows", () => {
    const v = costView({
      cost: {
        drivers: [{ driver: "NAT gateways", count: 3, source: "terraform", level: "fixed" }, { bad: 1 }],
        opportunities: [
          { title: "Low one", impact: "low", evidence: [{ path: "a.tf", line: 2 }], clouds: { aws: "x" } },
          { title: "Medium one", impact: "medium", evidence: [{ nope: 1 }], clouds: { gcp: "y", other: "z" } },
          { impact: "high" },
        ],
      },
      target_architectures: { aws: { rows: [{ name: "api", service: "Fargate", pricing: "On-demand" }, { name: "ext" }] } },
    });
    expect(v?.drivers).toHaveLength(1);
    expect(v?.opportunities.map((o) => o.title)).toEqual(["Medium one", "Low one"]);
    expect(v?.opportunities[1].evidence).toEqual([{ path: "a.tf", line: 2, detail: undefined }]);
    expect(v?.opportunities[0].clouds).toEqual({ gcp: "y" });
    expect(v?.pricing.aws).toEqual([{ name: "api", service: "Fargate", pricing: "On-demand" }]);
    expect(v?.pricing.gcp).toEqual([]);
  });

  it("reads the requirements-only cost section with per-cloud relative levels", () => {
    const v = costView({
      cost: {
        source: "requirements",
        drivers: [{ driver: "Always-on components", count: 3, source: "proposed architecture", level: "fixed" }],
        opportunities: [],
        by_cloud: {
          aws: { level: "higher", drivers: [{ driver: "Bursty / low-traffic containers", effect: "higher", detail: "no scale to zero" }] },
          gcp: { level: "lower", drivers: [] },
        },
      },
    });
    expect(v?.source).toBe("requirements");
    expect(v?.byCloud.aws?.level).toBe("higher");
    expect(v?.byCloud.aws?.drivers[0].effect).toBe("higher");
    expect(v?.byCloud.azure).toBeUndefined();
    expect(v?.drivers[0].count).toBe(3);
  });
});

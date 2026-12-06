import { describe, expect, it } from "vitest";
import { cloudView, recommendationCopy } from "./cloudOptions";

const opt = (cloud: string) => ({ cloud, overview: `${cloud} plan`, components: [], migration_steps: [] });
const row = { key: "PostgreSQL", capability: "PostgreSQL database", basis: "detected", detected_from: "pg", aws: "RDS", azure: "Flex", gcp: "Cloud SQL" };

describe("cloudView", () => {
  it("shows the preferred cloud first and keeps the recommendation", () => {
    const v = cloudView(
      { ai: { cloud_options: { aws: opt("AWS"), azure: opt("Azure"), gcp: opt("Google Cloud") }, recommended_cloud: "gcp", recommendation_reason: "fits" }, cloud_mapping: { rows: [row] } },
      "azure",
    );
    expect(v.initial).toBe("azure");
    expect(v.recommended).toBe("gcp");
    expect(v.reason).toBe("fits");
    expect(Object.keys(v.options)).toEqual(["aws", "azure", "gcp"]);
    expect(v.mapping).toHaveLength(1);
    expect(v.legacy).toBeNull();
  });

  it("opens the recommended cloud when undecided", () => {
    const v = cloudView({ ai: { cloud_options: { aws: opt("AWS"), azure: opt("Azure"), gcp: opt("Google Cloud") }, recommended_cloud: "aws" } }, "undecided");
    expect(v.preferred).toBeNull();
    expect(v.initial).toBe("aws");
  });

  it("renders old reviews with only target_architecture", () => {
    const v = cloudView({ ai: { target_architecture: opt("AWS") } }, "aws");
    expect(v.legacy?.cloud).toBe("AWS");
    expect(v.options).toEqual({});
    expect(v.mapping).toEqual([]);
  });

  it("keeps the deterministic mapping without AI", () => {
    const v = cloudView({ cloud_mapping: { source: "deterministic", rows: [row] } }, null);
    expect(v.legacy).toBeNull();
    expect(v.recommended).toBeNull();
    expect(v.mapping[0].gcp).toBe("Cloud SQL");
  });
});

describe("recommendationCopy", () => {
  const all = { aws: opt("AWS"), azure: opt("Azure"), gcp: opt("Google Cloud") };

  it("explains a recommendation that differs from the preference", () => {
    const c = recommendationCopy(cloudView({ ai: { cloud_options: all, recommended_cloud: "gcp", recommendation_reason: "Cloud Run fits." } }, "azure"));
    expect(c?.heading).toBe("Our recommendation: Google Cloud.");
    expect(c?.heading).not.toContain("three clouds");
    expect(c?.note).toBe("You prefer Azure; here is why we suggest Google Cloud: Cloud Run fits.");
    expect(c?.reason).toBeNull();
  });

  it("shows the rationale inline when it matches the preference or there is none", () => {
    const same = recommendationCopy(cloudView({ ai: { cloud_options: all, recommended_cloud: "aws", recommendation_reason: "fits" } }, "aws"));
    expect(same).toEqual({ heading: "Our recommendation: AWS.", reason: "fits", note: null });
    const undecided = recommendationCopy(cloudView({ ai: { cloud_options: all, recommended_cloud: "aws" } }, null));
    expect(undecided?.note).toBeNull();
    expect(recommendationCopy(cloudView({ ai: { cloud_options: all } }, "aws"))).toBeNull();
  });
});

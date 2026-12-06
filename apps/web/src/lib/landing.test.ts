import { describe, expect, it } from "vitest";
import { LANDING_INTEGRATIONS, groupByStatus, statusLabel } from "./landing";

describe("landing integrations", () => {
  it("has unique keys", () => {
    const keys = LANDING_INTEGRATIONS.map((i) => i.key);
    expect(new Set(keys).size).toBe(keys.length);
  });
  it("groups available first and drops empty groups", () => {
    expect(groupByStatus(LANDING_INTEGRATIONS).map(([s]) => s)).toEqual(["available", "needs_platform_setup", "planned"]);
    expect(groupByStatus(LANDING_INTEGRATIONS.filter((i) => i.status === "planned")).length).toBe(1);
  });
  it("labels statuses honestly", () => {
    expect(statusLabel("available").label).toBe("Available");
    expect(statusLabel("planned").label).toMatch(/Coming/);
  });
});

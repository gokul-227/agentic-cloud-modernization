import { describe, expect, it } from "vitest";
import { cloudOptionsPending, narrativePending, defaultIssueType, isTracker, needsReconnect, skippedSites, ticketRequest } from "./api";

describe("ticket trackers", () => {
  it("recognises only Jira and Linear as trackers", () => {
    expect(isTracker("jira")).toBe(true);
    expect(isTracker("linear")).toBe(true);
    expect(isTracker("github")).toBe(false);
  });

  it("sends a project key to Jira and a team id to Linear", () => {
    expect(ticketRequest("jira", "i1", "SHOP")).toEqual({ integration_id: "i1", project_key: "SHOP" });
    expect(ticketRequest("linear", "i2", "team-1")).toEqual({ integration_id: "i2", team_id: "team-1" });
  });

  it("adds the Jira issue type only when chosen", () => {
    expect(ticketRequest("jira", "i1", "SHOP", "Bug")).toEqual({ integration_id: "i1", project_key: "SHOP", issue_type: "Bug" });
    expect(ticketRequest("linear", "i2", "team-1", "Bug")).toEqual({ integration_id: "i2", team_id: "team-1" });
  });

  it("defaults the issue type to Task, then Bug, then the first", () => {
    const t = (name: string) => ({ id: name, name });
    expect(defaultIssueType([t("Story"), t("Bug"), t("Task")])?.name).toBe("Task");
    expect(defaultIssueType([t("Story"), t("bug")])?.name).toBe("bug");
    expect(defaultIssueType([t("Story")])?.name).toBe("Story");
    expect(defaultIssueType([])).toBeUndefined();
  });
});

describe("tracker reconnect and skipped sites", () => {
  it("flags integrations that need a reconnect", () => {
    expect(needsReconnect({ status: "needs_reconnect" })).toBe(true);
    expect(needsReconnect({ status: "active" })).toBe(false);
  });

  it("reads skipped site names from the callback query", () => {
    expect(skippedSites(new URLSearchParams("connected=jira&skipped=acme%2Cacme-eu"))).toEqual(["acme", "acme-eu"]);
    expect(skippedSites(new URLSearchParams("connected=jira"))).toEqual([]);
    expect(skippedSites(null)).toEqual([]);
  });
});

describe("cloud options retry", () => {
  it("is pending only for a completed review with a pending retry", () => {
    const cov = (pending: boolean) => ({ ai: { cloud_retry: { pending, attempts: 1 } } });
    expect(cloudOptionsPending({ status: "completed", coverage: cov(true) })).toBe(true);
    expect(cloudOptionsPending({ status: "completed", coverage: cov(false) })).toBe(false);
    expect(cloudOptionsPending({ status: "running", coverage: cov(true) })).toBe(false);
    expect(cloudOptionsPending(undefined)).toBe(false);
    const ncov = (pending: boolean) => ({ ai: { narrative_retry: { pending, attempts: 0 } } });
    expect(narrativePending({ status: "completed", coverage: ncov(true) })).toBe(true);
    expect(narrativePending({ status: "completed", coverage: ncov(false) })).toBe(false);
  });
});

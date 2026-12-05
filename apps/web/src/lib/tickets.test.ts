import { describe, expect, it } from "vitest";
import { defaultIssueType, isTracker, ticketRequest } from "./api";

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

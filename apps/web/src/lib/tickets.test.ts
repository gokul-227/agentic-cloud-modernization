import { describe, expect, it } from "vitest";
import { isTracker, ticketRequest } from "./api";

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
});

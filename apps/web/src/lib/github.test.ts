import { describe, expect, it } from "vitest";
import { AREAS } from "./api";
import { githubLinkOf, pullRequestOf, visibleAreas } from "./github";

describe("pullRequestOf", () => {
  it("builds the pull request link", () => {
    expect(pullRequestOf({ pull_request: { repository: "acme/shop", number: 7, title: "Fix" } })).toEqual({
      repository: "acme/shop",
      number: 7,
      title: "Fix",
      url: "https://github.com/acme/shop/pull/7",
    });
  });
  it("ignores missing or malformed values", () => {
    expect(pullRequestOf({})).toBeNull();
    expect(pullRequestOf(undefined)).toBeNull();
    expect(pullRequestOf({ pull_request: { repository: "javascript:alert(1)//x", number: 1 } })).toBeNull();
    expect(pullRequestOf({ pull_request: { repository: "a/b", number: "7" } })).toBeNull();
    expect(pullRequestOf({ pull_request: { repository: "a/b", number: 0 } })).toBeNull();
  });
});

describe("visibleAreas", () => {
  it("keeps every area for a full review", () => {
    expect(visibleAreas(AREAS, { profile: {}, scores: {} })).toEqual([...AREAS]);
  });
  it("hides areas not analysed for a pull request", () => {
    const shown = visibleAreas(AREAS, {
      profile: { pull_request: { repository: "a/b", number: 1 } },
      scores: { security: 90, bugs: 100, requirements: null },
    });
    expect(shown).toEqual(AREAS.filter((a) => a === "security" || a === "bugs"));
  });
});

describe("githubLinkOf", () => {
  it("reads the link", () => {
    expect(githubLinkOf({ github: { integration_id: "i", repository: "a/b", review_prs: true } })).toEqual({
      integration_id: "i",
      repository: "a/b",
      review_prs: true,
    });
    expect(githubLinkOf({ github: { integration_id: "i", repository: "a/b" } })?.review_prs).toBe(false);
    expect(githubLinkOf({})).toBeNull();
    expect(githubLinkOf(undefined)).toBeNull();
  });
});

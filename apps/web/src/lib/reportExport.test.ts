import { describe, expect, it } from "vitest";
import { exportPath, filenameFrom, shareState, shareUrl, type ReviewShare } from "./reportExport";

const base: ReviewShare = {
  id: "s1",
  review_id: "r1",
  token_hint: "abc123",
  expires_at: "2026-12-10T00:00:00Z",
  revoked_at: null,
  created_by: null,
  created_at: "2026-12-01T00:00:00Z",
  last_accessed_at: null,
  access_count: 0,
  active: true,
};

describe("report export helpers", () => {
  it("builds export paths per format", () => {
    expect(exportPath("r1", "md")).toBe("/api/v1/reviews/r1/export?format=md");
    expect(exportPath("r/1", "json")).toBe("/api/v1/reviews/r%2F1/export?format=json");
  });

  it("joins the API base and share path without double slashes", () => {
    expect(shareUrl("/api/v1/shared/rsh_x", "https://api.example.com/")).toBe("https://api.example.com/api/v1/shared/rsh_x");
  });

  it("takes the filename from Content-Disposition, else a default", () => {
    expect(filenameFrom('attachment; filename="shop-review-20261206.md"', "r1", "md")).toBe("shop-review-20261206.md");
    expect(filenameFrom(null, "abcdef123456", "html")).toBe("review-abcdef12.html");
  });

  it("classifies share links as active, expired or revoked", () => {
    const now = new Date("2026-12-06T00:00:00Z");
    expect(shareState(base, now)).toBe("active");
    expect(shareState({ ...base, expires_at: "2026-12-05T00:00:00Z" }, now)).toBe("expired");
    expect(shareState({ ...base, revoked_at: "2026-12-02T00:00:00Z" }, now)).toBe("revoked");
  });
});

import { describe, expect, it } from "vitest";
import { NAV } from "./nav";

describe("navigation model", () => {
  const items = NAV.flatMap((g) => g.items);
  it("covers the 30 in-app pages of the spec (35 minus landing, login, registration, onboarding, workspace selection)", () => {
    expect(items.length).toBe(30);
  });
  it("every item is either a working link or labelled with its delivery phase", () => {
    for (const it of items) expect(Boolean(it.href) !== Boolean(it.phase)).toBe(true);
  });
});

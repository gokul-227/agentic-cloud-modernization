import { describe, expect, it } from "vitest";
import { linkTokenOrg } from "./slack";

const b64url = (o: unknown) => btoa(JSON.stringify(o)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const ORG = "0b9a3c1e-5d2f-4a6b-8c7d-9e0f1a2b3c4d";

describe("linkTokenOrg", () => {
  it("reads the organization from a link token", () => {
    expect(linkTokenOrg(`h.${b64url({ org: ORG, suid: "U1" })}.sig`)).toBe(ORG);
  });
  it("rejects malformed tokens and values", () => {
    expect(linkTokenOrg(null)).toBeNull();
    expect(linkTokenOrg("")).toBeNull();
    expect(linkTokenOrg("nodots")).toBeNull();
    expect(linkTokenOrg("h.!!!.s")).toBeNull();
    expect(linkTokenOrg(`h.${b64url({ org: "../../etc" })}.s`)).toBeNull();
    expect(linkTokenOrg(`h.${b64url({ org: 5 })}.s`)).toBeNull();
  });
});

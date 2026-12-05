import { describe, expect, it } from "vitest";
import type { Integration } from "./api";
import { isAwsAccountId, isUnverified, roleArnAccount, selectableClouds } from "./cloud";

const integ = (provider: string, status: string, config: Record<string, unknown> = {}): Integration => ({
  id: `${provider}-${status}`,
  provider,
  external_id: "x",
  display_name: provider,
  status,
  config,
  created_at: "2026-12-05T00:00:00Z",
  last_event_at: null,
});

describe("cloud helpers", () => {
  it("validates AWS account ids", () => {
    expect(isAwsAccountId("123456789012")).toBe(true);
    expect(isAwsAccountId("12345")).toBe(false);
    expect(isAwsAccountId("12345678901a")).toBe(false);
  });

  it("extracts the account from a role ARN", () => {
    expect(roleArnAccount("arn:aws:iam::123456789012:role/AcfReadOnly")).toBe("123456789012");
    expect(roleArnAccount("arn:aws:iam::123456789012:user/alice")).toBeNull();
    expect(roleArnAccount("not an arn")).toBeNull();
  });

  it("offers only active cloud connections to projects", () => {
    const all = [integ("aws", "active"), integ("aws", "pending"), integ("github", "active"), integ("gcp", "active", { unverified: true })];
    expect(selectableClouds(all).map((i) => i.id)).toEqual(["aws-active", "gcp-active"]);
  });

  it("labels Azure/GCP as unverified, AWS not", () => {
    expect(isUnverified(integ("aws", "active"))).toBe(false);
    expect(isUnverified(integ("azure", "active", { unverified: true }))).toBe(true);
  });
});

import type { Integration } from "@/lib/api";

export const CLOUD_PROVIDERS = ["aws", "azure", "gcp"] as const;
export type CloudProvider = (typeof CLOUD_PROVIDERS)[number];

export type CloudConnectResult = {
  integration: Integration;
  instructions: string[];
  quick_create_url: string | null;
  template: string | null;
  unverified: boolean;
};

export const isAwsAccountId = (v: string) => /^\d{12}$/.test(v.trim());

/** Returns the account id in a role ARN, or null if it is not an IAM role ARN. */
export function roleArnAccount(arn: string): string | null {
  const m = /^arn:aws(?:-[a-z]+)*:iam::(\d{12}):role\/[\w+=,.@/-]{1,512}$/.exec(arn.trim());
  return m ? m[1] : null;
}

export const isCloud = (i: Integration) => (CLOUD_PROVIDERS as readonly string[]).includes(i.provider);

/** Cloud connections a project can use: active ones only. */
export const selectableClouds = (items: Integration[]) => items.filter((i) => isCloud(i) && i.status === "active");

export const isUnverified = (i: Integration) => i.provider !== "aws" || i.config?.unverified === true;

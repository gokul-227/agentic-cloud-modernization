import { api, ApiError, session } from "./api";

export const LAST_OWNER_MESSAGE =
  "You are the last owner of this organization. Make another member an owner first, or delete the organization instead.";

/** Leave the current organization (DELETE /api/v1/members/me) and forget it as the current org. */
export async function leaveOrganization(): Promise<void> {
  await api<void>("/api/v1/members/me", { method: "DELETE" });
  session.setOrg(null);
}

/** A user-facing message for a failed leave; the last-owner conflict gets a clear explanation. */
export function leaveErrorMessage(err: unknown): string {
  if (err instanceof ApiError && err.status === 409) return LAST_OWNER_MESSAGE;
  if (err instanceof Error) return err.message;
  return "Could not leave the organization.";
}

export type SlackUserLink = {
  id: string;
  integration_id: string;
  slack_user_id: string;
  user_id: string;
  workspace: string | null;
  created_at: string;
};

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * The organization a Slack link token was issued for. Read without verifying the signature: it
 * only picks which organization to send the request to; the API verifies the token.
 */
export function linkTokenOrg(token: string | null | undefined): string | null {
  const part = token?.split(".")[1];
  if (!part) return null;
  try {
    const json = atob(part.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(part.length / 4) * 4, "="));
    const org = (JSON.parse(json) as { org?: unknown }).org;
    return typeof org === "string" && UUID.test(org) ? org : null;
  } catch {
    return null;
  }
}

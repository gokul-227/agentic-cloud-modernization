/** Static content for the public landing page. Integration statuses mirror the API catalogue
 * (apps/api/src/acf/domains/integrations/registry.py); keep them in sync. */

export type CatalogueStatus = "available" | "needs_platform_setup" | "planned";
export type LandingIntegration = { key: string; name: string; category: string; status: CatalogueStatus; text: string };

export const LANDING_INTEGRATIONS: LandingIntegration[] = [
  { key: "upload", name: "Code upload (.zip)", category: "Code", status: "available", text: "Upload a snapshot of any codebase." },
  { key: "public_git", name: "Public Git URL", category: "Code", status: "available", text: "Import a public repository by URL." },
  { key: "mcp", name: "MCP clients", category: "Agents", status: "available", text: "Use reviews from Claude, Cursor, VS Code or any MCP client." },
  { key: "github", name: "GitHub", category: "Code", status: "needs_platform_setup", text: "Private repositories through a GitHub App." },
  { key: "slack", name: "Slack", category: "Chat", status: "needs_platform_setup", text: "Ask the bot for status and start reviews from Slack." },
  { key: "jira", name: "Jira", category: "Tickets", status: "needs_platform_setup", text: "Turn findings into Jira issues." },
  { key: "linear", name: "Linear", category: "Tickets", status: "needs_platform_setup", text: "Turn findings into Linear issues." },
  { key: "aws", name: "AWS", category: "Cloud", status: "needs_platform_setup", text: "Optional read-only account inventory." },
  { key: "azure", name: "Azure", category: "Cloud", status: "needs_platform_setup", text: "Optional read-only subscription inventory." },
  { key: "gcp", name: "Google Cloud", category: "Cloud", status: "needs_platform_setup", text: "Optional read-only project inventory." },
  { key: "gitlab", name: "GitLab", category: "Code", status: "planned", text: "Repositories and merge requests." },
  { key: "bitbucket", name: "Bitbucket", category: "Code", status: "planned", text: "Repositories and pull requests." },
  { key: "teams", name: "Microsoft Teams", category: "Chat", status: "planned", text: "Talk to the bot in Teams." },
  { key: "sentry", name: "Sentry", category: "Observability", status: "planned", text: "Production errors feed bug findings." },
  { key: "datadog", name: "Datadog", category: "Observability", status: "planned", text: "Metrics feed performance and cost findings." },
];

export const STATUS_HEADING: Record<CatalogueStatus, string> = {
  available: "Available now",
  needs_platform_setup: "Built — switched on when the operator configures it",
  planned: "Coming later",
};

export function statusLabel(s: CatalogueStatus): { label: string; tone: "green" | "amber" | "slate" } {
  if (s === "available") return { label: "Available", tone: "green" };
  if (s === "needs_platform_setup") return { label: "Needs setup", tone: "amber" };
  return { label: "Coming later", tone: "slate" };
}

/** Group integrations by status in display order (available first), dropping empty groups. */
export function groupByStatus(items: LandingIntegration[]): [CatalogueStatus, LandingIntegration[]][] {
  const order: CatalogueStatus[] = ["available", "needs_platform_setup", "planned"];
  return order
    .map((s) => [s, items.filter((i) => i.status === s)] as [CatalogueStatus, LandingIntegration[]])
    .filter(([, l]) => l.length > 0);
}

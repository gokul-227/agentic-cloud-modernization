// Every page in MASTER_SPEC §6. `href` is set only for pages backed by working APIs; the rest
// are shown disabled with the phase that delivers them (no placeholder screens).
export type NavItem = { label: string; href?: string; phase?: number };
export type NavGroup = { label: string; items: NavItem[] };

export const NAV: NavGroup[] = [
  {
    label: "Overview",
    items: [
      { label: "Dashboard", href: "/app/dashboard/" },
      { label: "Workspaces", href: "/app/workspaces/" },
      { label: "Projects", href: "/app/projects/" },
      { label: "Reports", phase: 4 },
      { label: "Notifications", phase: 13 },
    ],
  },
  {
    label: "Intelligence",
    items: [
      { label: "Integrations hub", href: "/app/integrations/" },
      { label: "Repository explorer", phase: 3 },
      { label: "Repository intelligence", phase: 3 },
      { label: "Architecture explorer", phase: 4 },
      { label: "Product reviews", href: "/app/reviews/" }, // spec: modernization assessment
      { label: "Cloud inventory", phase: 4 },
      { label: "Architecture comparison", phase: 5 },
      { label: "Cost intelligence", phase: 5 },
      { label: "Data engineering", phase: 10 },
      { label: "Customer feedback", phase: 11 },
    ],
  },
  {
    label: "Engineering",
    items: [
      { label: "Agent management", phase: 6 },
      { label: "Agent run history", phase: 6 },
      { label: "Software factory", phase: 8 },
      { label: "Coding sessions", phase: 8 },
      { label: "Pull requests", phase: 8 },
      { label: "Code review", phase: 8 },
      { label: "Migration projects", phase: 9 },
      { label: "Migration execution", phase: 9 },
      { label: "DevOps operations", phase: 12 },
    ],
  },
  {
    label: "Organization",
    items: [
      { label: "Members & roles", href: "/app/members/" },
      { label: "API keys", href: "/app/api-keys/" },
      { label: "Audit log", href: "/app/audit/" },
      { label: "Settings", href: "/app/settings/" },
      { label: "Security & governance", phase: 13 },
      { label: "Billing", phase: 13 },
    ],
  },
];

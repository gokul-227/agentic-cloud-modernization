/** Pure helpers for the first-run wizard (workspace + project -> source -> options -> review). */

export const STEPS = ["project", "source", "options"] as const;
export type Step = (typeof STEPS)[number];
export const STEP_LABEL: Record<Step, string> = {
  project: "Workspace and project",
  source: "Add a source",
  options: "Stage, cloud and start",
};

export type SourceKind = "requirements" | "git" | "github" | "archive";
export const SOURCE_KINDS: { kind: SourceKind; label: string; hint: string }[] = [
  { kind: "requirements", label: "Requirements or idea", hint: "Paste a description, PRD or notes. Ideal for idea-stage products." },
  { kind: "git", label: "Public Git URL", hint: "A public repository URL. A snapshot is imported; nothing is executed." },
  { kind: "github", label: "Your GitHub repos", hint: "Needs the GitHub integration to be connected first." },
  { kind: "archive", label: "Upload code (.zip)", hint: "A .zip of your repository, up to 50 MB." },
];

export const STAGES = [
  { value: "idea", label: "Idea / planning" },
  { value: "early", label: "Early build / MVP" },
  { value: "growth", label: "Live and growing" },
  { value: "mature", label: "Mature / finishing" },
] as const;

export const CLOUDS = [
  { value: "undecided", label: "Not decided — recommend one" },
  { value: "aws", label: "AWS" },
  { value: "azure", label: "Azure" },
  { value: "gcp", label: "Google Cloud" },
] as const;

export const MAX_ARCHIVE_BYTES = 50 * 1024 * 1024;

export const slugify = (s: string) =>
  s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").padEnd(3, "0").slice(0, 63);

export type SourceDraft = {
  kind: SourceKind;
  requirements: string;
  url: string;
  githubIntegration: string;
  githubRepo: string;
  file: { name: string; size: number } | null;
};

export const emptySource = (): SourceDraft => ({
  kind: "requirements",
  requirements: "",
  url: "",
  githubIntegration: "",
  githubRepo: "",
  file: null,
});

export function isPublicGitUrl(url: string): boolean {
  try {
    const u = new URL(url.trim());
    return u.protocol === "https:" && u.hostname.includes(".") && u.pathname.split("/").filter(Boolean).length >= 2;
  } catch {
    return false;
  }
}

/** Returns a human-readable problem with the draft, or null when it can be submitted. */
export function sourceError(d: SourceDraft): string | null {
  switch (d.kind) {
    case "requirements":
      return d.requirements.trim().length < 20 ? "Describe the product in at least 20 characters." : null;
    case "git":
      return isPublicGitUrl(d.url) ? null : "Enter an https URL such as https://github.com/owner/repo.";
    case "github":
      return d.githubIntegration && d.githubRepo ? null : "Choose a repository.";
    case "archive":
      if (!d.file) return "Choose a .zip file.";
      if (!d.file.name.toLowerCase().endsWith(".zip")) return "The file must be a .zip archive.";
      return d.file.size > MAX_ARCHIVE_BYTES ? "The archive is larger than 50 MB." : null;
  }
}

/** JSON request for the non-upload source kinds (archives use the multipart helper). */
export function sourceRequest(projectId: string, d: SourceDraft): { path: string; body: Record<string, string> } | null {
  const base = `/api/v1/projects/${projectId}/sources`;
  switch (d.kind) {
    case "requirements":
      return { path: `${base}/requirements`, body: { name: "Product requirements", content: d.requirements.trim() } };
    case "git":
      return { path: `${base}/git`, body: { url: d.url.trim() } };
    case "github":
      return { path: `${base}/github`, body: { integration_id: d.githubIntegration, repository: d.githubRepo } };
    case "archive":
      return null;
  }
}

/** Suggested default stage: no code usually means the product is still an idea. */
export const defaultStage = (kind: SourceKind) => (kind === "requirements" ? "idea" : "early");

export const reviewHref = (id: string) => `/app/reviews/detail/?id=${encodeURIComponent(id)}`;

export function canAdvance(
  step: Step,
  s: { workspaceName: string; workspaceId: string; projectName: string; source: SourceDraft },
): boolean {
  if (step === "project") return (s.workspaceId !== "" || s.workspaceName.trim().length >= 2) && s.projectName.trim().length >= 2;
  if (step === "source") return sourceError(s.source) === null;
  return true;
}

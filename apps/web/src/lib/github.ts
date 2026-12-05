import type { Area, Review } from "./api";

export type GitHubLink = { integration_id: string; repository: string; review_prs: boolean };
export type PullRequestRef = { repository: string; number: number; url: string; title?: string };

const REPO = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;

/** The pull request a review was run for, if any. Values are validated before building a link. */
export function pullRequestOf(profile: Review["profile"] | null | undefined): PullRequestRef | null {
  const pr = profile?.pull_request as Record<string, unknown> | undefined;
  if (!pr || typeof pr !== "object") return null;
  const { repository, number, title } = pr;
  if (typeof repository !== "string" || !REPO.test(repository)) return null;
  if (typeof number !== "number" || !Number.isInteger(number) || number < 1) return null;
  return {
    repository,
    number,
    url: `https://github.com/${repository}/pull/${number}`,
    ...(typeof title === "string" ? { title } : {}),
  };
}

/** Areas to show on a report: pull-request reviews hide areas that were not analysed. */
export function visibleAreas(areas: readonly Area[], review: Pick<Review, "scores" | "profile">): Area[] {
  if (!pullRequestOf(review.profile)) return [...areas];
  return areas.filter((a) => review.scores[a] != null);
}

/** The project's GitHub link from its (filtered) settings, if well-formed. */
export function githubLinkOf(settings: Record<string, unknown> | null | undefined): GitHubLink | null {
  const g = settings?.github as Record<string, unknown> | undefined;
  if (!g || typeof g.integration_id !== "string" || typeof g.repository !== "string") return null;
  return { integration_id: g.integration_id, repository: g.repository, review_prs: g.review_prs === true };
}

/** Multi-cloud architecture options on a review report (AWS, Azure, Google Cloud side by side). */

export const CLOUD_KEYS = ["aws", "azure", "gcp"] as const;
export type CloudKey = (typeof CLOUD_KEYS)[number];
export const CLOUD_NAME: Record<CloudKey, string> = { aws: "AWS", azure: "Azure", gcp: "Google Cloud" };

export type CloudOption = {
  cloud: string;
  overview: string;
  components: { name: string; service: string; why: string }[];
  migration_steps: string[];
  strengths?: string[];
  trade_offs?: string[];
  relative_cost?: { level: "lower" | "similar" | "higher" | null; reasoning: string };
};
export type MappingRow = {
  key: string;
  capability: string;
  basis: "detected" | "baseline";
  detected_from: string;
  aws: string;
  azure: string;
  gcp: string;
};
export type CloudView = {
  options: Partial<Record<CloudKey, CloudOption>>;
  recommended: CloudKey | null;
  reason: string | null;
  preferred: CloudKey | null;
  initial: CloudKey;
  mapping: MappingRow[];
  /** Older reviews: a single AI architecture for one cloud, no side-by-side options. */
  legacy: (CloudOption & { cloud: string }) | null;
};

const isKey = (v: unknown): v is CloudKey => typeof v === "string" && (CLOUD_KEYS as readonly string[]).includes(v);

/** Normalise whatever the review profile holds into a view model; tolerant of old reviews. */
export function cloudView(profile: Record<string, unknown>, targetCloud: string | null): CloudView {
  const ai = (profile.ai ?? {}) as Record<string, unknown>;
  const raw = (ai.cloud_options ?? {}) as Record<string, unknown>;
  const options: Partial<Record<CloudKey, CloudOption>> = {};
  for (const k of CLOUD_KEYS) {
    const o = raw[k] as CloudOption | undefined;
    if (o && typeof o.overview === "string") options[k] = { ...o, components: o.components ?? [], migration_steps: o.migration_steps ?? [] };
  }
  const recommended = isKey(ai.recommended_cloud) ? ai.recommended_cloud : null;
  const preferred = isKey(targetCloud) ? targetCloud : null;
  const mappingRaw = (profile.cloud_mapping as { rows?: MappingRow[] } | undefined)?.rows;
  const hasOptions = Object.keys(options).length > 0;
  const legacy = !hasOptions && ai.target_architecture ? (ai.target_architecture as CloudOption) : null;
  const initial = (preferred && options[preferred] ? preferred : recommended) ?? preferred ?? "aws";
  return {
    options,
    recommended,
    reason: typeof ai.recommendation_reason === "string" && ai.recommendation_reason ? ai.recommendation_reason : null,
    preferred,
    initial,
    mapping: Array.isArray(mappingRaw) ? mappingRaw : [],
    legacy,
  };
}

export const RECOMMENDATION_HEADING = "Our recommendation";

/** Copy for the recommendation line. When it differs from the customer's preference, the note
 * explains why, using the rationale from the review data. */
export function recommendationCopy(view: CloudView): { heading: string; reason: string | null; note: string | null } | null {
  if (!view.recommended) return null;
  const heading = `${RECOMMENDATION_HEADING}: ${CLOUD_NAME[view.recommended]}.`;
  if (view.preferred && view.preferred !== view.recommended) {
    const why = `You prefer ${CLOUD_NAME[view.preferred]}; here is why we suggest ${CLOUD_NAME[view.recommended]}`;
    return { heading, reason: null, note: view.reason ? `${why}: ${view.reason}` : `${why}.` };
  }
  return { heading, reason: view.reason, note: null };
}

export const COST_LABEL = { lower: "Lower relative cost", similar: "Similar relative cost", higher: "Higher relative cost" } as const;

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
  /** Rule-based ranking computed before AI (profile.cloud_recommendation); null on older reviews. */
  ranking: Ranking | null;
  /** "deterministic" | "deterministic+ai" | "ai_override" when known. */
  source: string | null;
  /** Rule-based confidence is low: the evidence does not clearly favour one cloud. */
  lowConfidence: boolean;
  /** Low confidence and no preference: no single cloud is recommended; all three are presented equally. */
  undecided: boolean;
};
export type RankSignal = { id: string; cloud: CloudKey; category: string; weight: number; detail: string };
export type CostLevel = { level: "lower" | "similar" | "higher"; reasoning: string };
export type Ranking = {
  recommended: CloudKey | null;
  undecided: boolean;
  confidence: string;
  invested: CloudKey[];
  ranked: { cloud: CloudKey; score: number; signals: RankSignal[] }[];
  notes: string[];
  reason: string;
  costs: Partial<Record<CloudKey, CostLevel>>;
};

const LEVELS = ["lower", "similar", "higher"];
function rankingOf(raw: unknown): Ranking | null {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const undecided = r.undecided === true;
  if (!isKey(r.recommended) && !undecided) return null;
  const arr = <T,>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : []);
  const costsRaw = (r.relative_cost ?? {}) as Record<string, { level?: string; reasoning?: string }>;
  const costs: Ranking["costs"] = {};
  for (const k of CLOUD_KEYS) {
    const c = costsRaw[k];
    if (c && LEVELS.includes(String(c.level))) costs[k] = { level: c.level as CostLevel["level"], reasoning: String(c.reasoning ?? "") };
  }
  return {
    recommended: isKey(r.recommended) ? r.recommended : null,
    undecided,
    confidence: String(r.confidence ?? ""),
    invested: arr<string>(r.invested).filter(isKey),
    ranked: arr<{ cloud: unknown; score: unknown; signals: unknown }>(r.ranked)
      .filter((x) => isKey(x.cloud))
      .map((x) => ({ cloud: x.cloud as CloudKey, score: Number(x.score) || 0, signals: arr<RankSignal>(x.signals) })),
    notes: arr<{ detail?: string }>(r.notes).map((n) => String(n.detail ?? "")).filter(Boolean),
    reason: String(r.reason ?? ""),
    costs,
  };
}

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
  const ranking = rankingOf(profile.cloud_recommendation);
  const undecided = ai.undecided === true || (!!ranking?.undecided && !isKey(ai.recommended_cloud));
  const recommended = undecided ? null : isKey(ai.recommended_cloud) ? ai.recommended_cloud : (ranking?.recommended ?? null);
  const confidence = typeof ai.confidence === "string" ? ai.confidence : (ranking?.confidence ?? "");
  const preferred = isKey(targetCloud) ? targetCloud : null;
  const mappingRaw = (profile.cloud_mapping as { rows?: MappingRow[] } | undefined)?.rows;
  const hasOptions = Object.keys(options).length > 0;
  const legacy = !hasOptions && ai.target_architecture ? (ai.target_architecture as CloudOption) : null;
  const initial = (preferred && options[preferred] ? preferred : recommended) ?? preferred ?? "aws";
  return {
    options,
    recommended,
    reason:
      typeof ai.recommendation_reason === "string" && ai.recommendation_reason
        ? ai.recommendation_reason
        : !isKey(ai.recommended_cloud) && ranking?.reason
          ? ranking.reason
          : null,
    preferred,
    initial,
    mapping: Array.isArray(mappingRaw) ? mappingRaw : [],
    legacy,
    ranking,
    source: typeof ai.recommendation_source === "string" ? ai.recommendation_source : ranking && !isKey(ai.recommended_cloud) ? "deterministic" : null,
    lowConfidence: undecided || confidence === "low" || confidence === "weak",
    undecided,
  };
}

export const RECOMMENDATION_HEADING = "Our recommendation";
export const NO_PREFERENCE_HEADING = "No strong preference: any of the three clouds fits.";

/** Copy for the recommendation line. When it differs from the customer's preference, the note
 * explains why, using the rationale from the review data. */
export function recommendationCopy(view: CloudView): { heading: string; reason: string | null; note: string | null } | null {
  if (view.undecided) return { heading: `${RECOMMENDATION_HEADING}: ${NO_PREFERENCE_HEADING}`, reason: view.reason, note: null };
  if (!view.recommended) return null;
  const heading = `${RECOMMENDATION_HEADING}: ${CLOUD_NAME[view.recommended]}${view.lowConfidence ? " (low confidence)" : ""}.`;
  if (view.preferred && view.preferred !== view.recommended) {
    const why = `You prefer ${CLOUD_NAME[view.preferred]}; here is why we suggest ${CLOUD_NAME[view.recommended]}`;
    return { heading, reason: null, note: view.reason ? `${why}: ${view.reason}` : `${why}.` };
  }
  return { heading, reason: view.reason, note: null };
}

export const COST_LABEL = { lower: "Lower relative cost", similar: "Similar relative cost", higher: "Higher relative cost" } as const;

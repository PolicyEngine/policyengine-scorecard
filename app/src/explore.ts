/**
 * The Explore baseline feed (data/explore.json, scorecard_db.export_explore):
 * each measure on the app's Explore page (/us/explore) with the outside
 * figures it is compared with, by geography. Pure helpers only.
 */

export type ExploreLevel = "nation" | "state" | "district";
export type ExploreStatus = "comparable" | "constructed" | "concept_mismatch";
export type ExploreFormat = "percent" | "dollars" | "index" | "count";

export interface ExploreLink {
  label: string;
  href: string;
}

export interface ExploreGap {
  text: string;
  links: ExploreLink[];
}

export interface ExploreRow {
  geography: string;
  level: ExploreLevel;
  outside: number | null;
  model: number | null;
  difference: number | null;
  ratio: number | null;
  period: string;
  claim_ids: string[];
  in_sample: boolean;
  other_result?: { value: number | null; bundle: string };
}

export interface ExploreComparison {
  name: string;
  kind: string | null;
  status: ExploreStatus;
  status_note: string;
  attached: boolean;
  source: { title: string | null; url: string | null; derived?: string };
  rows: ExploreRow[];
}

export interface ExploreMeasure {
  id: string;
  label: string;
  theme: string;
  format: ExploreFormat;
  explore_value: number | null;
  comparisons: ExploreComparison[];
  gaps: ExploreGap[];
  none_because?: string;
  related?: ExploreLink[];
  unattached_claims?: string;
}

export interface ExploreFeed {
  updated: string;
  issue: string;
  receipt: {
    bundle: string;
    model: string;
    data: string;
    year: number;
    app_pull_request: string;
    app_commit: string;
    file_sha256: string;
  };
  measures: ExploreMeasure[];
}

export const EXPLORE_STATUS_LABELS: Record<ExploreStatus, string> = {
  comparable: "Comparable",
  constructed: "Constructed",
  concept_mismatch: "Concept mismatch",
};

/** Measure ids are Explore's own metric keys. */
export const MEASURE_ID = /^[a-z0-9_]{1,64}$/;

/** The money figures among the count-format measures: totals and per-unit
 *  amounts are dollars; recipients are counts. */
function isMoney(format: ExploreFormat, kind: string | null): boolean {
  return format === "dollars" || kind === "total" || kind === "per_recipient";
}

export function fmtExplore(
  v: number | null,
  format: ExploreFormat,
  kind: string | null = null,
): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  if (format === "percent") return `${(v * 100).toFixed(1)}%`;
  if (format === "index") return v.toFixed(3);
  const money = isMoney(format, kind);
  const a = Math.abs(v);
  const sign = v < 0 ? "−" : "";
  const pre = money ? "$" : "";
  if (a >= 1e9) return `${sign}${pre}${(a / 1e9).toFixed(1)}B`;
  if (a >= 1e6) return `${sign}${pre}${(a / 1e6).toFixed(2)}M`;
  if (money && a < 1e4) return `${sign}${pre}${a.toFixed(0)}`;
  if (a >= 1e3) return `${sign}${pre}${(a / 1e3).toFixed(1)}k`;
  return `${sign}${pre}${a.toFixed(0)}`;
}

/** Model minus outside: points for rates, per cent for everything else. */
export function fmtDifference(row: ExploreRow, format: ExploreFormat): string {
  if (row.model === null || row.outside === null) return "—";
  if (format === "percent") {
    const pp = (row.model - row.outside) * 100;
    return `${pp >= 0 ? "+" : "−"}${Math.abs(pp).toFixed(1)} pp`;
  }
  if (!row.outside) return "—";
  const pct = (row.model / row.outside - 1) * 100;
  return `${pct >= 0 ? "+" : "−"}${Math.abs(pct).toFixed(0)}%`;
}

/** The nation's row of a comparison, if the source publishes one. */
export function nationRow(c: ExploreComparison): ExploreRow | null {
  return c.rows.find((r) => r.level === "nation") ?? null;
}

/** Median model/outside ratio over a level's rows (null when none). */
export function medianRatio(
  rows: ExploreRow[],
  level: ExploreLevel,
): number | null {
  const ratios = rows
    .filter((r) => r.level === level && r.ratio !== null)
    .map((r) => r.ratio as number)
    .sort((a, b) => a - b);
  if (ratios.length === 0) return null;
  const mid = Math.floor(ratios.length / 2);
  return ratios.length % 2 ? ratios[mid] : (ratios[mid - 1] + ratios[mid]) / 2;
}

/** The share of a level's rows within ±10% of the outside figure. */
export function shareWithin(
  rows: ExploreRow[],
  level: ExploreLevel,
  band = 0.1,
): number | null {
  const scored = rows.filter((r) => r.level === level && r.ratio !== null);
  if (scored.length === 0) return null;
  const close = scored.filter((r) => Math.abs((r.ratio as number) - 1) <= band);
  return close.length / scored.length;
}

/** The scorecard's stable link to one measure. */
export function measureHref(origin: string, id: string): string {
  return `${origin}/scorecard?view=explore&measure=${id}`;
}

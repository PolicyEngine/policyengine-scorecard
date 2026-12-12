import type { PopulationRow } from "./types";

export interface PublicationFilter {
  publication?: string;
  period?: string;
}

// Producers can supply a short stable key. Older feeds identify documents
// by publisher and complete title, without lossy slugification.
export function publicationKey(row: PopulationRow): string {
  return row.publication_id ||
    (row.publication_title ? row.source + ":" + row.publication_title : "");
}

export function periodKey(row: PopulationRow): string {
  const { period_start: start, period_end: end } = row;
  const span = start !== null && end !== null ? start + "-" + end : row.period;
  return row.time_basis + ":" + span;
}

export function periodLabel(row: PopulationRow): string {
  const { period_start: start, period_end: end } = row;
  const basis = row.time_basis === "fiscal_year" ? "FY" :
    row.time_basis === "annual" ? "" : row.time_basis.replaceAll("_", " ") + " ";
  if (start !== null && end !== null) return basis + start + "–" + end;
  return basis + (row.time_basis === "fiscal_year" && row.conditions.fy || row.period);
}

export function publicationRows(rows: PopulationRow[], filter: PublicationFilter) {
  if (!filter.publication) return rows;
  return rows.filter((row) => publicationKey(row) === filter.publication &&
    (!filter.period || periodKey(row) === filter.period))
    .sort((a, b) => (a.display_order ?? Infinity) - (b.display_order ?? Infinity) ||
      a.name.localeCompare(b.name, "en", { numeric: true }) || a.period - b.period);
}

export function publicationPeriods(rows: PopulationRow[]) {
  const periods = new Map<string, string>();
  for (const row of rows) periods.set(periodKey(row), periodLabel(row));
  return [...periods].sort(([a], [b]) => a.localeCompare(b));
}

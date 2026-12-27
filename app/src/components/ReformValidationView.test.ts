import { describe, expect, test } from "bun:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { sourceLabel } from "../sourceLabels";
import {
  BE_REFORM_DESCRIPTION,
  HIGH_INCOME_NOTE,
  ReformValidationView,
  conditionValues,
  filterRows,
  fmtYear,
  formatFigure,
  historyKey,
  releaseCount,
  pathScale,
  showsHighIncomeNote,
  yearPath,
} from "./ReformValidationView";
import type { PopulationRow, PopulationsFeed } from "../types";

describe("Belgian reform source labels", () => {
  test("uses publication-friendly names for each PIT-reform source", () => {
    expect(sourceLabel("spf_finances")).toBe("SPF Finances");
    expect(sourceLabel("cour_des_comptes")).toBe("Cour des comptes");
    expect(sourceLabel("policyengine")).toBe("PolicyEngine");
  });
});

describe("Belgian reform description doctrine", () => {
  test("discloses that PolicyEngine rows are same-computation self-attachments", () => {
    expect(BE_REFORM_DESCRIPTION).toContain("self-attachments");
    expect(BE_REFORM_DESCRIPTION).toContain(
      "each claim and result records the same",
    );
  });

  test("names the EU-SILC input basis of the EUROMOD claims", () => {
    expect(BE_REFORM_DESCRIPTION).toContain("EU-SILC");
    expect(BE_REFORM_DESCRIPTION).toContain("not administrative statistics");
  });

  test("leaves the official period basis unresolved", () => {
    expect(BE_REFORM_DESCRIPTION).toContain(
      "do not specify whether 2030 is an income or assessment year",
    );
    expect(BE_REFORM_DESCRIPTION).toContain("no shared period basis");
  });

  test("never grades the comparison", () => {
    expect(BE_REFORM_DESCRIPTION.toLowerCase()).not.toMatch(
      /\b(wins?|closest|agrees?|match(es|ed)?|confirm(s|ed)?)\b/,
    );
  });
});

describe("Autumn Budget 2025 producer labels (#136)", () => {
  test("every AB2025 producer slug has a publication-friendly name", () => {
    expect(sourceLabel("obr_efo")).toBe("OBR (EFO tables)");
    expect(sourceLabel("tax_policy_associates")).toBe("Tax Policy Associates");
    expect(sourceLabel("trussell_wpi")).toBe("Trussell / WPI Economics");
    expect(sourceLabel("fabian_society")).toBe("Fabian Society");
  });
});

function row(partial: Partial<PopulationRow> & { claim_id: string }): PopulationRow {
  return {
    source: "ifs",
    country: "UK",
    source_column: "",
    name: "",
    window: "",
    publication_title: "",
    url: "",
    metric: "revenue_change",
    unit_concept: "gbp",
    value_kind: "gbp",
    period: 2027,
    time_basis: "fiscal_year",
    period_start: null,
    period_end: null,
    geography: "UK",
    program: null,
    conditions: {},
    reform_framework: "policy_ref",
    reform_key: "k",
    external_value: 1,
    calibration_relationship: "held_out",
    claim_baseline: null,
    latest: {
      status: "not_computed",
      status_effective: "not_computed",
      value: null,
      ratio: null,
      delta: null,
    } as PopulationRow["latest"],
    results: [],
    diagnosis: null,
    ...partial,
  } as PopulationRow;
}

describe("retrieval by event and benchmark class (#136)", () => {
  const rows = [
    row({
      claim_id: "a",
      conditions: { fiscal_event: "autumn_budget_2025", benchmark_class: "different_model" },
    }),
    row({
      claim_id: "b",
      source: "hm_treasury",
      conditions: { fiscal_event: "autumn_budget_2025", benchmark_class: "administrative_fact" },
    }),
    row({ claim_id: "c", source: "uk_hmrc", conditions: {} }),
  ];
  const all = {
    source: "all",
    status: "all",
    releasesOnly: false,
    fiscalEvent: "all",
    benchmarkClass: "all",
  };

  test("option lists come from the rows and count rows without the key", () => {
    expect(conditionValues(rows, "fiscal_event")).toEqual({
      autumn_budget_2025: 2,
      "": 1,
    });
    expect(conditionValues(rows, "benchmark_class")).toEqual({
      different_model: 1,
      administrative_fact: 1,
      "": 1,
    });
  });

  test("filters compose and 'all' disables each one", () => {
    expect(filterRows(rows, all).map((r) => r.claim_id)).toEqual(["a", "b", "c"]);
    expect(
      filterRows(rows, { ...all, fiscalEvent: "autumn_budget_2025" }).map(
        (r) => r.claim_id,
      ),
    ).toEqual(["a", "b"]);
    expect(
      filterRows(rows, {
        ...all,
        fiscalEvent: "autumn_budget_2025",
        benchmarkClass: "administrative_fact",
      }).map((r) => r.claim_id),
    ).toEqual(["b"]);
    expect(filterRows(rows, { ...all, fiscalEvent: "" }).map((r) => r.claim_id)).toEqual(
      ["c"],
    );
    expect(
      filterRows(rows, { ...all, source: "ifs", benchmarkClass: "different_model" }).map(
        (r) => r.claim_id,
      ),
    ).toEqual(["a"]);
  });
});

describe("a window total's year path", () => {
  const conditions = { geography: "US", scenario: "central" };
  const total = row({
    claim_id: "total",
    source: "fiscal_lab",
    country: "US",
    metric: "primary_deficit_change",
    unit_concept: "usd",
    period: 2029,
    period_start: 2027,
    period_end: 2029,
    conditions: { ...conditions, window_kind: "total" },
  });
  const year = (claim_id: string, period: number, extra: Partial<PopulationRow> = {}) =>
    row({
      claim_id,
      source: "fiscal_lab",
      country: "US",
      metric: "primary_deficit_change",
      unit_concept: "usd",
      period,
      conditions,
      ...extra,
    });
  const rows = [
    total,
    year("y2029", 2029),
    year("y2027", 2027),
    year("y2028", 2028),
    year("before", 2026),
    year("after", 2030),
    year("low", 2028, { conditions: { ...conditions, scenario: "low" } }),
    year("other-bill", 2028, { reform_key: "other" }),
    year("other-source", 2028, { source: "cbo" }),
    year("other-metric", 2028, { metric: "revenue_change" }),
    year("other-unit", 2028, { unit_concept: "usd_millions" }),
    year("calendar", 2028, { time_basis: "annual" }),
    year("window", 2028, { period_start: 2027, period_end: 2028 }),
  ];

  test("lists the total's own years in order and nothing else", () => {
    expect(yearPath(total, rows).map((r) => r.claim_id)).toEqual([
      "y2027",
      "y2028",
      "y2029",
    ]);
  });

  test("a year's fy label is set aside, as NZ Treasury's years carry one", () => {
    const nz = [total, year("fy", 2028, { conditions: { ...conditions, fy: "2027-28" } })];
    expect(yearPath(total, nz).map((r) => r.claim_id)).toEqual(["fy"]);
  });

  test("an fy label on the total is set aside too", () => {
    const labelled = {
      ...total,
      conditions: { ...total.conditions, fy: "2026-27 to 2028-29" },
    };
    expect(yearPath(labelled, rows).map((r) => r.claim_id)).toEqual([
      "y2027",
      "y2028",
      "y2029",
    ]);
  });

  test("two rows claiming one year leave no path, rather than a guess", () => {
    const twice = [...rows, year("y2028-again", 2028)];
    expect(yearPath(total, twice)).toEqual([]);
  });

  test("NZ Treasury's Budget 2025 path, as the feed stages it", () => {
    // Working for Families abatement changes: the feed's conditions, less
    // the fiscal_event-to-subgroup keys that every row here shares.
    const shared = {
      accounting_scope: "official_vote_operating_impact",
      fiscal_event: "budget_2025",
      geography: "NZ",
      measure: "Working for Families – Abatement Changes",
      source_scale: "nzd_millions",
      subgroup: "total",
    };
    const nzRow = (claim_id: string, period: number, extra: Partial<PopulationRow>) =>
      row({
        claim_id,
        source: "nz_treasury",
        country: "NZ",
        metric: "operating_cost_change",
        unit_concept: "nzd",
        value_kind: "nzd",
        reform_key: "012d508d622f765c",
        period,
        ...extra,
      });
    const nzTotal = nzRow("nz-total", 2029, {
      period_start: 2025,
      period_end: 2029,
      external_value: 205e6,
      conditions: { ...shared, window_kind: "total" },
    });
    const printed = [0, 15, 63, 64, 63];
    const nzYears = printed.map((m, i) =>
      nzRow(`nz-${2025 + i}`, 2025 + i, {
        external_value: m * 1e6,
        conditions: { ...shared, fy: `${2024 + i}-${String(25 + i).slice(-2)}` },
      }),
    );
    const path = yearPath(nzTotal, [nzTotal, ...nzYears.reverse()]);
    expect(path.map((r) => r.period)).toEqual([2025, 2026, 2027, 2028, 2029]);
    expect(path.reduce((s, r) => s + (r.external_value ?? 0), 0)).toBe(205e6);
    expect(path.map((r) => fmtYear(r.external_value, r.value_kind, pathScale(path)))).toEqual(
      ["NZ$0M", "NZ$15M", "NZ$63M", "NZ$64M", "NZ$63M"],
    );
  });

  test("a year shows the three decimals its source prints", () => {
    const scale = pathScale(
      [70.736e9, 250.94e9, 0].map((v, i) => row({ claim_id: `y${i}`, external_value: v })),
    );
    expect(scale).toEqual([1e9, "B", 3]);
    expect(fmtYear(70.736e9, "usd", scale)).toBe("$70.736B");
    // the source prints 250.940: the column keeps its three decimals
    expect(fmtYear(250.94e9, "usd", scale)).toBe("$250.940B");
    expect(fmtYear(-0.063e9, "usd", scale)).toBe("−$0.063B");
    expect(fmtYear(0, "usd", scale)).toBe("$0.000B");
    expect(fmtYear(null, "usd", scale)).toBe("—");
    expect(fmtYear(0.25, "share", scale)).toBe("25.0%");
  });

  test("a path takes the fewest decimals that print every year exactly", () => {
    const scale = (values: number[]) =>
      pathScale(values.map((v, i) => row({ claim_id: `y${i}`, external_value: v })));
    expect(scale([1.5e9, 2e9])).toEqual([1e9, "B", 1]);
    expect(scale([7e6, 5e6])).toEqual([1e6, "M", 0]);
    expect(scale([0, 0])).toEqual([1, "", 0]);
  });

  test("no nonzero year prints as zero (round 2)", () => {
    const scale = (values: number[]) =>
      pathScale(values.map((v, i) => row({ claim_id: `y${i}`, external_value: v })));
    // $1 beside $2B: billions cannot print $1, so the column moves down a unit
    const tiny = scale([2e9, 1]);
    expect(tiny).toEqual([1e3, "k", 3]);
    expect(fmtYear(1, "usd", tiny)).toBe("$0.001k");
    // $250,000 beside $2B needs four decimals of a billion: millions instead
    const quarter = scale([2e9, 250_000]);
    expect(quarter).toEqual([1e6, "M", 2]);
    expect([2e9, 250_000].map((v) => fmtYear(v, "usd", quarter))).toEqual([
      "$2000.00M",
      "$0.25M",
    ]);
    // a PolicyEngine value the column's decimals would round to zero
    const millions = scale([7e6, 5e6]);
    expect(millions).toEqual([1e6, "M", 0]);
    expect(fmtYear(-400_000, "usd", millions)).toBe("−$0.4M");
    expect(fmtYear(-100, "usd", millions)).toBe("−$100");
    expect(fmtYear(5.3e6, "usd", millions)).toBe("$5M");
  });

  test("small-dollar years keep their decimals and never read as $0 (round 3)", () => {
    const scale = (values: number[]) =>
      pathScale(values.map((v, i) => row({ claim_id: `y${i}`, external_value: v })));
    // $7.0000005 is not exact at any decimals up to three: the column keeps three
    const near = scale([7.0000005, 5]);
    expect(near).toEqual([1, "", 3]);
    expect(fmtYear(0.51, "usd", near)).toBe("$0.510");
    // under a dollar beside millions: its own unit, then significant figures
    const millions = scale([7e6, 5e6]);
    expect(fmtYear(0.4, "usd", millions)).toBe("$0.4");
    expect(fmtYear(-0.0001, "usd", millions)).toBe("−$0.00010");
    for (const v of [0.25, 0.04, 0.0006, 1e-7])
      expect(fmtYear(v, "usd", millions)).not.toMatch(/^\$0(\.0*)?M?$/);
  });

  test("a row that is not a window total has no path", () => {
    expect(yearPath(rows[1], rows)).toEqual([]);
    const average = { ...total, conditions: { ...conditions, window_kind: "annual_average" } };
    expect(yearPath(average, rows)).toEqual([]);
  });
});

describe("figures and releases", () => {
  test("percentage points stay distinct from percentages", () => {
    const point = row({
      claim_id: "change",
      external_value: 3.4,
      unit_concept: "percentage_points",
      value_kind: "percent",
    });
    expect(formatFigure(point)).toBe("3.4pp");
    expect(formatFigure(point, { ...point.latest, value: 3.4 })).toBe("3.4pp");
  });

  test("a published bound is shown as one, and its counterpart isn't", () => {
    const bound = (kind: string, external_value: number | null = 3e9) =>
      row({
        claim_id: kind,
        external_value,
        unit_concept: "gbp",
        value_kind: "gbp",
        conditions: { estimate_kind: kind },
      });
    expect(formatFigure(bound("lower_bound"))).toBe("≥ £3B");
    expect(formatFigure(bound("upper_bound"))).toBe("≤ £3B");
    expect(formatFigure(bound("central"))).toBe("£3.00B");
    expect(formatFigure(bound("lower_bound", null))).toBe("—");
    const claim = bound("lower_bound");
    expect(formatFigure(claim, { ...claim.latest, value: 3e9 })).toBe("£3.00B");
  });

  // Each unit with the value_kind the feed gives it.
  test.each([
    [7100, "gbp_per_household", "gbp", "≤ £7.1k"],
    [0.45, "gbp", "gbp", "≤ £0.45"],
    [1_000_000_000_001, "gbp", "gbp", "≤ £1000.000000001B"],
    [123_456_789.123, "usd", "usd", "≤ $123.456789123M"],
    [2500, "households", "count", "≤ 2.5k"],
    [12, "children_under_18", "count", "≤ 12"],
    [0.5, "index_0_1", "index", "≤ 0.5"],
    [-1.234e9, "gbp", "gbp", "≤ −£1.234B"],
    [0.0667, "share", "share", "≤ 6.67%"],
    [0.00000012, "share", "share", "≤ 0.000012%"],
    [12.55, "percent", "percent", "≤ 12.55%"],
    [-0.25, "percentage_points", "percent", "≤ −0.25pp"],
    [0, "gbp", "gbp", "≤ £0"],
  ])("a bound of %s %s is never rounded", (external_value, unit_concept, value_kind, shown) => {
    const claim = row({
      claim_id: "bound",
      external_value,
      unit_concept,
      value_kind,
      conditions: { estimate_kind: "upper_bound" },
    });
    expect(formatFigure(claim)).toBe(shown);
  });

  test("a bound in a path keeps the path's unit and its own digits", () => {
    const claim = row({
      claim_id: "bound",
      external_value: 7.125e8,
      unit_concept: "gbp",
      value_kind: "gbp",
      conditions: { estimate_kind: "lower_bound" },
    });
    expect(formatFigure(claim, undefined, [1e9, "B", 1])).toBe("≥ £0.7125B");
  });

  test("a nearby estimate has its own unit, including in history", () => {
    const rate = row({
      claim_id: "rate",
      unit_concept: "share",
      value_kind: "share",
      external_value: 0.1,
    });
    const estimate = {
      ...rate.latest,
      value: 12,
      unit_concept: "percent",
      value_kind: "percent",
    };
    expect(formatFigure(rate)).toBe("10.0%");
    expect(formatFigure(rate, estimate)).toBe("12.0%");
    expect(formatFigure(rate, { ...estimate, value: null })).toBe("—");
    expect(formatFigure(rate, { ...estimate, unit_concept: "percentage_points" })).toBe(
      "12.0pp",
    );
    expect(formatFigure(rate, estimate, [1, "", 1])).toBe("12.0%");
    expect(formatFigure(rate, { ...estimate, unit_concept: "gbp", value_kind: "gbp" })).toBe(
      "£12",
    );
  });

  test("reruns have distinct keys and count as one release", () => {
    const r = row({ claim_id: "rerun" });
    const first = { ...r.latest, data_bundle: "a", computed_at: "2026-10-19" };
    const next = { ...first, computed_at: "2026-10-20" };
    r.results = [first, next];
    const filters = {
      source: "all",
      status: "all",
      releasesOnly: true,
      fiscalEvent: "all",
      benchmarkClass: "all",
    };
    expect(releaseCount(r)).toBe(1);
    expect(filterRows([r], filters)).toEqual([]);
    expect(historyKey(first, 0)).not.toBe(historyKey(next, 1));
    r.results.push({ ...next, data_bundle: "b" });
    expect(filterRows([r], filters)).toEqual([r]);
    expect(releaseCount(r)).toBe(2);
  });
});

describe("note on taxes on high incomes", () => {
  const BRACKET = "additional 39.6% bracket above {'JOINT': 2120000}";
  const scored = (claim_id: string, data_bundle: string, construction: string) => {
    const base = row({ claim_id, country: "US", name: `Claim ${claim_id}` });
    return { ...base, latest: { ...base.latest, data_bundle, construction } };
  };
  const SEPTEMBER = "populace-us-2024-spm-20260915";

  test("shows on the bracket, alone or with another provision, on the July and September releases", () => {
    const july = "populace-us-2024-buildp-sparse-rmloss100-cae8640-20260728T011454Z";
    expect(showsHighIncomeNote(scored("a", SEPTEMBER, BRACKET))).toBe(true);
    expect(showsHighIncomeNote(scored("b", july, BRACKET))).toBe(true);
    expect(
      showsHighIncomeNote(scored("c", SEPTEMBER, `CTC base 2200 -> 2500; ${BRACKET}`)),
    ).toBe(true);
  });

  test("shows on CBO's options for the two highest brackets and the $300,000 surtax, not the wider ones", () => {
    const shown = (construction: string) =>
      showsHighIncomeNote(scored("a", SEPTEMBER, construction));
    expect(shown("gov.irs.income.bracket.rates.6-7 +0.02 (0.35 -> 0.37) from 2027")).toBe(true);
    expect(shown("bracket 1 from 300,000 single and 600,000 joint in 2027")).toBe(true);
    expect(shown("gov.irs.income.bracket.rates.4-7 +0.02 (0.24 -> 0.26) from 2027")).toBe(false);
    expect(shown("bracket 1 from 100,000 single and 200,000 joint in 2027")).toBe(false);
  });

  test("goes once the latest result ran on another release, and never shows on another reform", () => {
    expect(showsHighIncomeNote(scored("a", "a-later-release", BRACKET))).toBe(false);
    expect(showsHighIncomeNote(scored("b", SEPTEMBER, "CTC base 2200 -> 2500"))).toBe(false);
    expect(showsHighIncomeNote(row({ claim_id: "c" }))).toBe(false);
  });

  test("the table prints it once, under the row it is about", () => {
    const feed: PopulationsFeed = {
      built: "2026-12-22",
      note: "",
      summary: {
        claims: 2,
        multi_release_claims: 0,
        by_source: {},
        by_latest_status: {},
      },
      rows: [
        scored("bracket", SEPTEMBER, BRACKET),
        scored("credit", SEPTEMBER, "CTC base 2200 -> 2500"),
      ],
    };
    const html = renderToStaticMarkup(
      createElement(ReformValidationView, {
        feed,
        country: "US",
        claim: null,
        onClaimChange: () => {},
      }),
    );
    const cell = (name: string) =>
      html.split("</td>").find((part) => part.includes(name)) ?? "";
    expect(html.split(HIGH_INCOME_NOTE)).toHaveLength(2);
    expect(cell("Claim bracket")).toContain(HIGH_INCOME_NOTE);
    expect(cell("Claim credit")).not.toContain(HIGH_INCOME_NOTE);
  });
});

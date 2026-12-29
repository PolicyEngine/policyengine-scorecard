"""Ingest CBO's December 2026 budget options (lane cbo-budget-options).

"Options for Reducing the Deficit: 2027 to 2036" (publication 62259,
sources/cbo-budget-options-2026/): 240 claims, the 20 alternatives of
options 16, 37, 38, 39, 40, 42, 45, 48 and 49, each with fiscal years
2027-2036 and the printed 2027-2031 and 2027-2036 totals, read from
data/externals/cbo-budget-options-2026.json (the source's adapter).

Own lane, not cbo-cost-estimates: an options menu is a different kind of
publication from a cost estimate for enacted or reported legislation, it
is measured against a different counterfactual (CBO's February 2026
baseline updated through June 10, 2026, where publication 61367 used the
January 2025 baseline), and every claim here is scored against current
law, so the claims carry the null baseline.

Each alternative is its own policy world (``BUDGET_OPTION_REFORMS``, keyed
by CBO's label verbatim, which campaign descriptors name). Conditions:
geography, the option number, CBO's row verbatim ("Decrease (-) in the
deficit" for the revenue options, "Change in mandatory outlays" for option
16), its sign convention, conventional scoring, the baseline vintage, and
``window_kind`` "total" on the two window claims. Revenue options are
``primary_deficit_change`` (CBO's row leaves out debt service), option 16
``benefit_cost_change``. Values in dollars; fiscal years.

    PYTHONPATH=. python -m scorecard_db.ingest_cbo_budget_options data/scorecard.db
"""

from __future__ import annotations

import json
from pathlib import Path

from .db import ScorecardDB
from .harvest import REPO, finish, parse_window, policy_ref
from .models import (
    CalibrationRelationship,
    ExternalScore,
    Metric,
    TimeBasis,
    UnitConcept,
)

SOURCE_ID = "cbo-budget-options-2026"
EXTRACT = REPO / "data" / "externals" / f"{SOURCE_ID}.json"
SOURCE_JSON = REPO / "sources" / SOURCE_ID / "source.json"
LANE = "cbo-budget-options"
LANE_UPDATED = "2026-12-10"
EXPECTED_ROWS = 240

DEFICIT_ROW = "Decrease (-) in the deficit"
OUTLAY_ROW = "Change in mandatory outlays"
METRICS = {
    DEFICIT_ROW: Metric.PRIMARY_DEFICIT_CHANGE,
    OUTLAY_ROW: Metric.BENEFIT_COST_CHANGE,
}
# signs.py reads these: "positive = cost" (borrowing family) and
# "positive = increase in" (spending family) orient both rows the way
# PolicyEngine's values run, so the comparison needs no flip.
SIGN_CONVENTION = {
    DEFICIT_ROW: "positive = cost (increases the deficit); as printed in the "
    "row 'Decrease (-) in the deficit', negative numbers reduce the deficit",
    OUTLAY_ROW: "positive = increase in mandatory outlays; as printed in the "
    "row 'Change in mandatory outlays', negative numbers are lower outlays",
}
DATA_VINTAGE = "cbo_baseline_2026_02_updated_2026_06_10"

# CBO's label (verbatim; a single-row table's label is the option title)
# -> policy world.
BUDGET_OPTION_REFORMS = {
    "Eliminate Subsidies for Certain Meals in the National School Lunch, "
    "School Breakfast, and Child and Adult Care Food Programs": (
        "cbo_options_2026_16_eliminate_paid_meal_subsidies"
    ),
    "Raise tax rates on ordinary income in all tax brackets by 2 percentage "
    "points": "cbo_options_2026_37_all_brackets",
    "Raise tax rates on ordinary income in the four highest tax brackets by "
    "2 percentage points": "cbo_options_2026_37_four_highest",
    "Raise tax rates on ordinary income in the two highest tax brackets by "
    "2 percentage points": "cbo_options_2026_37_two_highest",
    "Impose a surtax of 2 percentage points on AGI above $20,000 for single "
    "filers and $40,000 for joint filers": "cbo_options_2026_38_surtax_20k_40k",
    "Impose a surtax of 2 percentage points on AGI above $100,000 for single "
    "filers and $200,000 for joint filers": ("cbo_options_2026_38_surtax_100k_200k"),
    "Impose a surtax of 2 percentage points on AGI above $300,000 for single "
    "filers and $600,000 for joint filers": ("cbo_options_2026_38_surtax_300k_600k"),
    "Eliminate head-of-household filing status": "cbo_options_2026_39_eliminate_hoh",
    "Limit head-of-household filing status to unmarried people with a "
    "qualifying child under age 17": "cbo_options_2026_39_hoh_child_under_17",
    "Eliminate itemized deductions": "cbo_options_2026_40_eliminate_itemized",
    "Eliminate itemized deductions and close the PTE SALT workaround": (
        "cbo_options_2026_40_eliminate_itemized_close_pte_salt"
    ),
    "Limit the tax benefit of itemized deductions to 22 percent of their "
    "total value": "cbo_options_2026_40_limit_22pct",
    "Limit the tax benefit of itemized deductions to 22 percent of their "
    "total value and close the PTE SALT workaround": (
        "cbo_options_2026_40_limit_22pct_close_pte_salt"
    ),
    "Eliminate the AOTC and the Lifetime Learning Credit": (
        "cbo_options_2026_42_eliminate_aotc_llc"
    ),
    "Phase out the deduction for student loan interest payments and "
    "eliminate the AOTC and the Lifetime Learning Credit": (
        "cbo_options_2026_42_eliminate_aotc_llc_phase_out_sli"
    ),
    "Increase the Tax Rates on Long-Term Capital Gains and Qualified "
    "Dividends": "cbo_options_2026_45_cg_qdiv_rates_plus_2pp",
    "Impose a payroll tax of 2 percent on all earnings": (
        "cbo_options_2026_48_earnings_2pct"
    ),
    "Impose a payroll tax of 2 percent on all compensation": (
        "cbo_options_2026_48_compensation_2pct"
    ),
    "Do not provide additional benefits on earnings above the taxable "
    "maximum": "cbo_options_2026_49_no_additional_benefits",
    "Provide benefits on all taxed earnings": (
        "cbo_options_2026_49_benefits_on_all_earnings"
    ),
}

_EXTRACT_FIELDS = frozenset(
    {
        "option",
        "option_title",
        "category",
        "alternative_index",
        "alternative",
        "single_row",
        "row",
        "period",
        "value",
        "value_verbatim",
        "unit",
        "data_source",
        "effective",
        "pdf_page",
        "printed_page",
        "footnote_marker",
        "table_notes",
    }
)


def _source_model(data_source: str) -> str:
    """The estimating model, from the table's own data-source line."""
    if data_source == "Data source: Staff of the Joint Committee on Taxation.":
        return "jct_revenue_estimate"
    if data_source == (
        "Data sources: Congressional Budget Office; staff of the Joint "
        "Committee on Taxation."
    ):
        return "cbo_jct_estimate"
    if data_source == "Data source: Congressional Budget Office.":
        return "cbo_cost_estimate"
    raise ValueError(f"{SOURCE_ID}: unknown data source line {data_source!r}")


def stage() -> list[ExternalScore]:
    """The 240 claims, every extract field consumed explicitly."""
    rows = json.loads(EXTRACT.read_text())
    if len(rows) != EXPECTED_ROWS:
        raise ValueError(f"{SOURCE_ID}: {len(rows)} rows, expected {EXPECTED_ROWS}")
    source = json.loads(SOURCE_JSON.read_text())
    url = source["url"]
    title = source["name"]
    seen_labels = set()
    scores = []
    for row in rows:
        unknown = set(row) - _EXTRACT_FIELDS
        if unknown:
            raise ValueError(f"{SOURCE_ID}: unhandled fields {sorted(unknown)}")
        if row["unit"] != "usd_billion":
            raise ValueError(f"{SOURCE_ID}: unit {row['unit']!r}")
        label = row["alternative"]
        if label not in BUDGET_OPTION_REFORMS:
            raise ValueError(f"{SOURCE_ID}: unknown alternative {label!r}")
        seen_labels.add(label)
        policy = BUDGET_OPTION_REFORMS[label]
        if not policy.startswith(f"cbo_options_2026_{row['option']}_"):
            raise ValueError(f"{SOURCE_ID}: {label!r} filed under {row['option']}")
        if policy not in source["reforms"]:
            raise ValueError(f"{SOURCE_ID}: {policy} missing from source.json")
        conditions = {
            "geography": "US",
            "budget_option": str(row["option"]),
            "budget_row": row["row"],
            "sign_convention": SIGN_CONVENTION[row["row"]],
            "scoring": "conventional",
            "data_vintage": DATA_VINTAGE,
        }
        window = "-" in row["period"]
        if window:
            start, end = parse_window(row["period"])
            conditions["window_kind"] = "total"
            period, span = end, {"period_start": start, "period_end": end}
        else:
            period, span = int(row["period"]), {}
        publication = {
            # the claim's own name (export_populations shows it): the option
            # and CBO's alternative label; not part of the claim id
            "name": f"CBO option {row['option']}: {label}",
            "title": title,
            "url": url,
            "publication_url": "https://www.cbo.gov/publication/62259",
            "date": source["published"],
            "option": f"Option {row['option']}: {row['option_title']}",
            "page": f"printed page {row['printed_page']} (PDF page {row['pdf_page']})",
            "data_source": row["data_source"],
            "effective": row["effective"],
            "value_verbatim": row["value_verbatim"],
        }
        if row.get("table_notes"):
            publication["table_notes"] = row["table_notes"]
        if row.get("footnote_marker"):
            publication["footnote_marker"] = row["footnote_marker"]
        scores.append(
            ExternalScore(
                source="cbo",
                source_model=_source_model(row["data_source"]),
                metric=METRICS[row["row"]],
                unit_concept=UnitConcept.USD,
                period=period,
                time_basis=TimeBasis.FISCAL_YEAR,
                value=round(row["value"] * 1e9),
                conditions=conditions,
                reform=policy_ref(policy),
                calibration_relationship=CalibrationRelationship.HELD_OUT,
                source_column=f"{row['row']}, {row['period']}",
                publication=publication,
                value_kind="usd",
                **span,
            )
        )
    if seen_labels != set(BUDGET_OPTION_REFORMS):
        raise ValueError(
            f"{SOURCE_ID}: alternatives drifted: "
            f"{sorted(set(BUDGET_OPTION_REFORMS) ^ seen_labels)}"
        )
    return finish(scores, "cbo")


def ingest(db_path: Path) -> dict:
    scores = stage()
    db = ScorecardDB(db_path)
    n = db.upsert_scores(scores)
    options = sorted({int(s.conditions["budget_option"]) for s in scores})
    db.set_lane(
        LANE,
        "ingested",
        f"{len(scores)} claims from CBO's Options for Reducing the Deficit: "
        f"2027 to 2036 (publication 62259, December 2026): the "
        f"{len(BUDGET_OPTION_REFORMS)} alternatives of options "
        f"{', '.join(map(str, options))}, FY2027-2036 and the 2027-2031 and "
        "2027-2036 totals, vs CBO's February 2026 baseline updated through "
        "June 10; and the reform-validation registry's option from the "
        "December 2024 edition (federal.cbo_rates_plus_1pt, FY2026, vs "
        "pre-OBBBA current law)",
        LANE_UPDATED,
    )
    db.close()
    return {"scores": n, "options": options}


if __name__ == "__main__":
    import sys

    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/scorecard.db")
    print(json.dumps(ingest(out), indent=1))

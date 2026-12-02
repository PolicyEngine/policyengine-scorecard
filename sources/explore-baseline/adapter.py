"""Adapter: the outside figures beside the app's Explore page -> tidy rows
(lane explore-baseline, issue #275).

Inputs (raw/):
    admin_by_state.csv
        The app's own copy of the agency figures it shows beside each
        Explore measure (policyengine-app-v2
        analysis/explore-baseline/admin_by_state.csv, blob 8bbdf93, PR #1576).
        Columns: measure, geography, value, unit, period, source, url.
    acs/acsdt1y2024-<table>.us_state_cd119.dat
        ACS 2024 1-year table-based summary file rows for the nation, the
        States, DC and Puerto Rico, and the 437 districts of the 119th
        Congress (GEO_ID prefixes 0100000US, 0400000US, 5001900US), cut from
        the Census files whose hashes source.json records. Tables: B19083
        (Gini index of household income), B19013 (median household income),
        B22001 (households that received SNAP in the past 12 months).
Output: data/externals/explore-baseline.json.

Every admin measure in the CSV is either mapped to a claim (MEASURES) or
dropped with a stated reason (DROPPED); an unknown measure, unit or period
raises. Counts stay in raw units: thousands, millions and billions are
scaled here, and the scale is chosen from the CSV's own unit column.

QC (any failure raises):
  1. every CSV measure is mapped or dropped, and each mapped row's unit is
     the one the map expects
  2. ACS: each table has exactly 1 nation, 52 State-level rows (50 States,
     DC, Puerto Rico) and 437 district rows, with no duplicates
  3. ACS: every at-large district (AK, DE, ND, SD, VT, WY, and DC's
     delegate) equals its State in all three tables (an independent
     re-estimate of the same population by the same survey)
  4. ACS B22001: total households = received SNAP + did not, everywhere
  5. WIC: the FNS national summary (thousands) equals the State table's US
     row to the rounding of the summary
  6. NSLP FY2025: free + reduced price = the free-or-reduced line, to the
     rounding of the summary (0.1 million)
  7. Medicaid FY2024 spending: the 50 States and DC add to MACPAC's
     States subtotal (to rounding: the table is in whole millions)
  8. School food FY2024 and FY2025: NSLP and SBP cash payments are each
     below the total federal cost
  9. SNAP QC FY2023 households equal the snap-qc lane's own extract of
     the same table (data/externals/snap-qc-characteristics.json)

Run (stdlib only):
    python sources/explore-baseline/adapter.py
"""

from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"
REPO = HERE.parent.parent
OUT = REPO / "data" / "externals" / "explore-baseline.json"
SNAP_QC_EXTRACT = REPO / "data" / "externals" / "snap-qc-characteristics.json"

STATES = [
    "AL",
    "AK",
    "AZ",
    "AR",
    "CA",
    "CO",
    "CT",
    "DE",
    "DC",
    "FL",
    "GA",
    "HI",
    "ID",
    "IL",
    "IN",
    "IA",
    "KS",
    "KY",
    "LA",
    "ME",
    "MD",
    "MA",
    "MI",
    "MN",
    "MS",
    "MO",
    "MT",
    "NE",
    "NV",
    "NH",
    "NJ",
    "NM",
    "NY",
    "NC",
    "ND",
    "OH",
    "OK",
    "OR",
    "PA",
    "RI",
    "SC",
    "SD",
    "TN",
    "TX",
    "UT",
    "VT",
    "VA",
    "WA",
    "WV",
    "WI",
    "WY",
]
FIPS = {
    "01": "AL",
    "02": "AK",
    "04": "AZ",
    "05": "AR",
    "06": "CA",
    "08": "CO",
    "09": "CT",
    "10": "DE",
    "11": "DC",
    "12": "FL",
    "13": "GA",
    "15": "HI",
    "16": "ID",
    "17": "IL",
    "18": "IN",
    "19": "IA",
    "20": "KS",
    "21": "KY",
    "22": "LA",
    "23": "ME",
    "24": "MD",
    "25": "MA",
    "26": "MI",
    "27": "MN",
    "28": "MS",
    "29": "MO",
    "30": "MT",
    "31": "NE",
    "32": "NV",
    "33": "NH",
    "34": "NJ",
    "35": "NM",
    "36": "NY",
    "37": "NC",
    "38": "ND",
    "39": "OH",
    "40": "OK",
    "41": "OR",
    "42": "PA",
    "44": "RI",
    "45": "SC",
    "46": "SD",
    "47": "TN",
    "48": "TX",
    "49": "UT",
    "50": "VT",
    "51": "VA",
    "53": "WA",
    "54": "WV",
    "55": "WI",
    "56": "WY",
    "72": "PR",
}
AT_LARGE = {"AK", "DE", "ND", "SD", "VT", "WY", "DC"}

# --- admin measures --------------------------------------------------------
# measure -> claim spec. "units" maps each CSV unit the measure may carry to
# its scale factor; "publisher" is the claim's source slug (one per agency
# series, so a lane re-ingest owns exactly its own rows).
_USD = {"USD": 1}
_USD_K = {"USD thousands": 1_000}
_USD_M = {"USD millions": 1_000_000}
_PERSONS = {"persons": 1}
MEASURES = {
    # SNAP (USDA FNS)
    "snap_benefits": {
        "publisher": "usda_fns",
        "program": "snap",
        "metric": "benefit_cost",
        "unit_concept": "usd",
        "units": _USD,
        "statistic": "benefits_paid",
    },
    "snap_benefits_national": {
        "publisher": "usda_fns",
        "program": "snap",
        "metric": "benefit_cost",
        "unit_concept": "usd",
        "units": _USD_M,
        "statistic": "benefits_paid",
    },
    "snap_qc_households": {
        "publisher": "usda_fns",
        "program": "snap",
        "metric": "participant_count",
        "unit_concept": "households",
        "units": {"households": 1},
        "statistic": "qc_average_month_households",
    },
    # WIC (USDA FNS)
    "wic_avg_monthly_participation": {
        "publisher": "usda_fns",
        "program": "wic",
        "metric": "participant_count",
        "unit_concept": "persons",
        "units": _PERSONS,
        "statistic": "average_month",
    },
    "wic_food_cost_national": {
        "publisher": "usda_fns",
        "program": "wic",
        "metric": "benefit_cost",
        "unit_concept": "usd",
        "units": _USD_M,
        "statistic": "food_cost",
    },
    # School meals (USDA FNS)
    "nslp_total_avg_daily_participation": {
        "publisher": "usda_fns",
        "program": "school_meals",
        "metric": "participant_count",
        "unit_concept": "children",
        "units": {"children": 1},
        "statistic": "nslp_average_daily_all_prices",
    },
    "nslp_free_reduced_avg_daily_participation_national": {
        "publisher": "usda_fns",
        "program": "school_meals",
        "metric": "participant_count",
        "unit_concept": "children",
        "units": {"children": 1},
        "statistic": "nslp_average_daily_free_reduced",
    },
    "school_food_total_federal_cost_national": {
        "publisher": "usda_fns",
        "program": "school_meals",
        "metric": "benefit_cost",
        "unit_concept": "usd",
        "units": _USD_M,
        "statistic": "federal_cost_all_school_food",
    },
    # Tax credits (IRS SOI Historic Table 2)
    "eitc_returns": {
        "publisher": "irs_soi_state",
        "program": "eitc",
        "metric": "return_count",
        "unit_concept": "tax_units",
        "units": {"returns": 1},
        "statistic": "eitc",
    },
    "eitc_amount": {
        "publisher": "irs_soi_state",
        "program": "eitc",
        "metric": "tax_credits_applied",
        "unit_concept": "usd",
        "units": _USD_K,
        "statistic": "eitc",
    },
    "ctc_odc_nonrefundable_returns": {
        "publisher": "irs_soi_state",
        "program": "ctc",
        "metric": "return_count",
        "unit_concept": "tax_units",
        "units": {"returns": 1},
        "statistic": "ctc_odc_nonrefundable",
    },
    "ctc_odc_nonrefundable_amount": {
        "publisher": "irs_soi_state",
        "program": "ctc",
        "metric": "tax_credits_applied",
        "unit_concept": "usd",
        "units": _USD_K,
        "statistic": "ctc_odc_nonrefundable",
    },
    "actc_refundable_returns": {
        "publisher": "irs_soi_state",
        "program": "ctc",
        "metric": "return_count",
        "unit_concept": "tax_units",
        "units": {"returns": 1},
        "statistic": "actc",
    },
    "actc_refundable_amount": {
        "publisher": "irs_soi_state",
        "program": "ctc",
        "metric": "tax_credits_applied",
        "unit_concept": "usd",
        "units": _USD_K,
        "statistic": "actc",
    },
    # ACA premium tax credit (CMS)
    "aca_oep_plan_selections_with_aptc": {
        "publisher": "cms_marketplace",
        "program": "aca_ptc",
        "metric": "enrollment",
        "unit_concept": "persons",
        "units": _PERSONS,
        "statistic": "oep_plan_selections_with_aptc",
    },
    "aca_oep_avg_monthly_aptc_per_aptc_consumer": {
        "publisher": "cms_marketplace",
        "program": "aca_ptc",
        "metric": "average_monthly_benefit",
        "unit_concept": "usd_per_person_per_month",
        "units": {"USD per month": 1},
        "statistic": "oep_average_monthly_aptc",
    },
    "aca_effectuated_enrollment_with_aptc_avg": {
        "publisher": "cms_marketplace",
        "program": "aca_ptc",
        "metric": "enrollment",
        "unit_concept": "persons",
        "units": _PERSONS,
        "statistic": "effectuated_with_aptc_average_month",
    },
    "aca_avg_monthly_aptc_per_aptc_enrollee": {
        "publisher": "cms_marketplace",
        "program": "aca_ptc",
        "metric": "average_monthly_benefit",
        "unit_concept": "usd_per_person_per_month",
        "units": {"USD per month": 1},
        "statistic": "effectuated_average_monthly_aptc",
    },
    # Medicaid (CMS enrollment, MACPAC spending)
    "medicaid_enrollment_excl_chip": {
        "publisher": "cms_medicaid",
        "program": "medicaid",
        "metric": "enrollment",
        "unit_concept": "persons",
        "units": _PERSONS,
        "statistic": "medicaid_excluding_chip",
    },
    "medicaid_total_spending": {
        "publisher": "macpac",
        "program": "medicaid",
        "metric": "benefit_cost",
        "unit_concept": "usd",
        "units": _USD_M,
        "statistic": "benefits_and_administration_all_funds",
    },
    # SSI and Social Security (SSA)
    "ssi_recipients": {
        "publisher": "ssa",
        "program": "ssi",
        "metric": "participant_count",
        "unit_concept": "persons",
        "units": _PERSONS,
        "statistic": "december",
    },
    "ssi_recipients_any_payment_during_year_national": {
        "publisher": "ssa",
        "program": "ssi",
        "metric": "participant_count",
        "unit_concept": "persons",
        "units": _PERSONS,
        "statistic": "any_month_in_year",
    },
    "ssi_payments_monthly": {
        "publisher": "ssa",
        "program": "ssi",
        "metric": "benefit_cost",
        "unit_concept": "usd",
        "units": _USD_K,
        "statistic": "december_payments",
    },
    "ssi_total_annual_payments_national": {
        "publisher": "ssa",
        "program": "ssi",
        "metric": "benefit_cost",
        "unit_concept": "usd",
        "units": _USD_K,
        "statistic": "annual_payments",
    },
    "oasdi_beneficiaries": {
        "publisher": "ssa",
        "program": "social_security",
        "metric": "participant_count",
        "unit_concept": "persons",
        "units": _PERSONS,
        "statistic": "december",
    },
    "oasdi_benefits_monthly": {
        "publisher": "ssa",
        "program": "social_security",
        "metric": "benefit_cost",
        "unit_concept": "usd",
        "units": _USD_K,
        "statistic": "december_payments",
    },
    "oasdi_benefit_payments_national": {
        "publisher": "ssa_trustees",
        "program": "social_security",
        "metric": "benefit_cost",
        "unit_concept": "usd",
        "units": {"USD billions": 1_000_000_000},
        "statistic": "annual_payments",
    },
    # TANF (HHS ACF)
    "tanf_avg_monthly_families": {
        "publisher": "hhs_acf",
        "program": "tanf",
        "metric": "participant_count",
        "unit_concept": "families",
        "units": {"families": 1},
        "statistic": "average_month",
    },
    "tanf_basic_assistance_spending_national": {
        "publisher": "hhs_acf",
        "program": "tanf",
        "metric": "benefit_cost",
        "unit_concept": "usd",
        "units": _USD,
        "statistic": "basic_assistance_all_funds",
    },
}

# measure -> why it is not a claim. Each is still read; several feed the QC.
DROPPED = {
    "snap_avg_monthly_persons": "persons; Explore counts SNAP units (SPM units)",
    "snap_avg_monthly_persons_national": "persons; Explore counts SNAP units",
    "wic_participation_national": "repeats the State table's US row (QC 5)",
    "wic_total_cost_national": "includes nutrition services and administration; the food cost is the benefit",
    "nslp_free_avg_daily_participation_national": "component of the free-or-reduced line (QC 6)",
    "nslp_reduced_avg_daily_participation_national": "component of the free-or-reduced line (QC 6)",
    "nslp_total_avg_daily_participation_national": "includes paid lunches; the free-or-reduced line is the counterpart",
    "nslp_cash_payments_national": "component of the total federal cost (QC 8)",
    "sbp_cash_payments_national": "component of the total federal cost (QC 8)",
    "aca_effectuated_enrollment_avg": "all enrollees, with and without APTC",
    "aca_effectuated_enrollment_month": "all enrollees, with and without APTC",
    "aca_oep_plan_selections": "all plan selections, with and without APTC",
    "chip_enrollment": "CHIP; Explore's Medicaid figure excludes CHIP",
    "medicaid_chip_enrollment": "includes CHIP; Explore's Medicaid figure excludes it",
    "medicaid_federal_spending": "federal share only; the all-funds total is the counterpart",
    "medicaid_total_spending_states_subtotal": "the 50 States and DC, used by QC 7",
    "ssi_federal_annual_payments_national": "federal SSI only; the total includes State supplements",
    "tanf_avg_monthly_recipients": "persons; Explore counts TANF units (SPM units)",
    "tanf_basic_assistance_spending_federal_national": "federal funds only; the all-funds total is the counterpart",
}

# Period strings in the CSV, by prefix -> (time basis, year).
_PERIODS = (
    (re.compile(r"^FY(\d{4})\b.*average monthly|^FY(\d{4}) \(Oct"), "average_month"),
    (re.compile(r"^FY(\d{4}) 9-month average"), "average_month"),
    (re.compile(r"^FY(\d{4})\b"), "fiscal_year"),
    (re.compile(r"^CY(\d{4}) full-year average monthly"), "average_month"),
    (re.compile(r"^CY(\d{4})\b"), "annual"),
    (re.compile(r"^TY(\d{4})\b"), "annual"),
    (re.compile(r"^PY(\d{4}) open enrollment"), "point_in_time"),
    (re.compile(r"^(?:December|July) (\d{4})\b"), "point_in_time"),
)


def parse_period(text: str) -> tuple[int, str]:
    for pattern, basis in _PERIODS:
        m = pattern.match(text)
        if m:
            year = next(g for g in m.groups() if g)
            return int(year), basis
    raise ValueError(f"QC failed: unparsed period {text!r}")


def _variant(text: str) -> str | None:
    """Methodological forks the period text carries: projected vs actual."""
    if "projected" in text:
        return "projected"
    if "actual" in text:
        return "actual"
    return None


def read_admin() -> list[dict]:
    with (RAW / "admin_by_state.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    if rows and list(rows[0]) != [
        "measure",
        "geography",
        "value",
        "unit",
        "period",
        "source",
        "url",
    ]:
        raise ValueError(f"QC failed: admin columns changed: {list(rows[0])}")
    return rows


def admin_rows(raw: list[dict]) -> tuple[list[dict], dict[str, int]]:
    """Tidy rows for the mapped measures, and a tally of dropped rows (QC 1)."""
    out, drops = [], Counter()
    for r in raw:
        name = r["measure"]
        if name in DROPPED:
            drops[name] += 1
            continue
        spec = MEASURES.get(name)
        if spec is None:
            raise ValueError(f"QC failed: unmapped admin measure {name!r}")
        if r["unit"] not in spec["units"]:
            raise ValueError(f"QC failed: {name} unit {r['unit']!r}")
        geo = r["geography"]
        if geo != "US" and geo not in STATES:
            drops[f"territory:{name}"] += 1
            continue
        year, basis = parse_period(r["period"])
        variant = _variant(r["period"])
        out.append(
            {
                "source": "explore-baseline",
                "publisher": spec["publisher"],
                "program": spec["program"],
                "metric": spec["metric"],
                "statistic": spec["statistic"],
                "variant": variant,
                "geography": geo,
                "unit_concept": spec["unit_concept"],
                "period": year,
                "time_basis": basis,
                "period_label": r["period"],
                "value": float(r["value"]) * spec["units"][r["unit"]],
                "status": "ok",
                "publication": r["source"],
                "url": r["url"],
                "source_column": f"admin_by_state.csv: {name}, {geo}, {r['period']}",
            }
        )
    return out, dict(sorted(drops.items()))


def _admin_value(raw, measure, geo, period_prefix=""):
    hits = [
        r
        for r in raw
        if r["measure"] == measure
        and r["geography"] == geo
        and r["period"].startswith(period_prefix)
    ]
    if len(hits) != 1:
        raise ValueError(
            f"QC failed: {measure} {geo} {period_prefix}: {len(hits)} rows"
        )
    return float(hits[0]["value"])


def qc_admin(raw: list[dict]) -> None:
    """QC 5-9."""
    # 5. WIC national summary (thousands, rounded) = State table US row.
    for fy in ("FY2024", "FY2025"):
        table = _admin_value(raw, "wic_avg_monthly_participation", "US", fy)
        summary = _admin_value(raw, "wic_participation_national", "US", fy) * 1000
        if abs(table - summary) > 500:
            raise ValueError(f"QC failed: WIC {fy} US {table} != summary {summary}")
    # 6. NSLP FY2025: free + reduced = free-or-reduced (0.1 million rounding).
    free = _admin_value(
        raw, "nslp_free_avg_daily_participation_national", "US", "FY2025"
    )
    reduced = _admin_value(
        raw, "nslp_reduced_avg_daily_participation_national", "US", "FY2025"
    )
    combined = _admin_value(
        raw, "nslp_free_reduced_avg_daily_participation_national", "US", "FY2025"
    )
    if abs((free + reduced) * 1e6 - combined) > 0.1e6 + 1:
        raise ValueError(f"QC failed: NSLP {free}+{reduced} != {combined}")
    # 7. Medicaid spending: States and DC add to the States subtotal.
    states = sum(
        _admin_value(raw, "medicaid_total_spending", s, "FY2024") for s in STATES
    )
    subtotal = _admin_value(raw, "medicaid_total_spending_states_subtotal", "US")
    if abs(states - subtotal) > len(STATES):  # whole millions, one per row
        raise ValueError(f"QC failed: Medicaid States {states} != subtotal {subtotal}")
    # 8. School food: each cash line is below the total federal cost.
    for fy in ("FY2024", "FY2025"):
        total = _admin_value(raw, "school_food_total_federal_cost_national", "US", fy)
        for part in ("nslp_cash_payments_national", "sbp_cash_payments_national"):
            if not 0 < _admin_value(raw, part, "US", fy) < total:
                raise ValueError(f"QC failed: {part} {fy} not below the total")
    # 9. SNAP QC households equal the snap-qc lane's extract of Table B.1.
    lane = {}
    for row in json.loads(SNAP_QC_EXTRACT.read_text()):
        if row["metric"] == "households" and row["source_column"].startswith(
            "Table B.1:"
        ):
            lane[row["geography"]] = row["value"]
    if not lane:
        raise ValueError("QC failed: snap-qc extract has no B.1 households")
    checked = 0
    for r in raw:
        if r["measure"] != "snap_qc_households":
            continue
        geo = r["geography"]
        if geo in lane:
            checked += 1
            if float(r["value"]) != float(lane[geo]):
                raise ValueError(
                    f"QC failed: SNAP QC {geo} {r['value']} != {lane[geo]}"
                )
    if checked < 52:
        raise ValueError(f"QC failed: only {checked} SNAP QC rows matched the lane")


# --- ACS -------------------------------------------------------------------
ACS_TABLES = {
    "b19083": {
        "column": "B19083_E001",
        "moe": "B19083_M001",
        "program": "household_income",
        "metric": "gini",
        "unit_concept": "index_0_1",
        "statistic": "gini_household_income",
        "cast": float,
    },
    "b19013": {
        "column": "B19013_E001",
        "moe": "B19013_M001",
        "program": "household_income",
        "metric": "income_statistic",
        "unit_concept": "usd_per_household",
        "statistic": "median_household_income",
        "cast": int,
    },
    "b22001": {
        "column": "B22001_E002",
        "moe": "B22001_M002",
        "program": "snap",
        "metric": "participant_count",
        "unit_concept": "households",
        "statistic": "acs_households_received_snap_past_12_months",
        "cast": int,
    },
}


def acs_geography(geo_id: str) -> str | None:
    """GEO_ID -> 'US', a State code, or a district code 'OH-01' (at-large
    districts and DC's delegate are '-01', as Explore names them). Puerto
    Rico returns None (Explore has no Puerto Rico)."""
    if geo_id == "0100000US":
        return "US"
    if geo_id.startswith("0400000US"):
        code = FIPS[geo_id[-2:]]
        return None if code == "PR" else code
    if geo_id.startswith("5001900US"):
        code = FIPS[geo_id[9:11]]
        if code == "PR":
            return None
        district = geo_id[11:13]
        if district in ("00", "98"):
            district = "01"
        return f"{code}-{district}"
    raise ValueError(f"QC failed: unexpected GEO_ID {geo_id}")


def read_acs(table: str) -> dict[str, dict[str, str]]:
    path = RAW / "acs" / f"acsdt1y2024-{table}.us_state_cd119.dat"
    with path.open(newline="") as f:
        rows = list(csv.DictReader(f, delimiter="|"))
    by_geo = {}
    for r in rows:
        if r["GEO_ID"] in by_geo:
            raise ValueError(f"QC failed: {table} {r['GEO_ID']} twice")
        by_geo[r["GEO_ID"]] = r
    kinds = Counter(g[:9] for g in by_geo)
    if kinds != {"0100000US": 1, "0400000US": 52, "5001900US": 437}:
        raise ValueError(f"QC failed: {table} geography counts {dict(kinds)}")
    return by_geo


def qc_acs(tables: dict[str, dict]) -> None:
    """QC 3-4."""
    for name, by_geo in tables.items():
        col = ACS_TABLES[name]["column"]
        for geo_id, row in by_geo.items():
            if not geo_id.startswith("5001900US") or geo_id[11:13] not in ("00", "98"):
                continue
            state = by_geo[f"0400000US{geo_id[9:11]}"]
            if row[col] != state[col]:
                raise ValueError(
                    f"QC failed: {name} at-large {geo_id} {row[col]} != State {state[col]}"
                )
    for geo_id, row in tables["b22001"].items():
        if int(row["B22001_E001"]) != int(row["B22001_E002"]) + int(row["B22001_E005"]):
            raise ValueError(f"QC failed: B22001 {geo_id} total != received + not")


def acs_rows(tables: dict[str, dict]) -> list[dict]:
    out = []
    for name, spec in ACS_TABLES.items():
        for geo_id, row in tables[name].items():
            geo = acs_geography(geo_id)
            if geo is None:
                continue
            out.append(
                {
                    "source": "explore-baseline",
                    "publisher": "census_acs",
                    "program": spec["program"],
                    "metric": spec["metric"],
                    "statistic": spec["statistic"],
                    "variant": None,
                    "geography": geo,
                    "unit_concept": spec["unit_concept"],
                    "period": 2024,
                    "time_basis": "annual",
                    "period_label": "2024 (ACS 1-year)",
                    "value": float(spec["cast"](row[spec["column"]])),
                    "margin_of_error": float(spec["cast"](row[spec["moe"]])),
                    "status": "ok",
                    "publication": f"Census Bureau, American Community Survey 2024 1-year, table {name.upper()}",
                    "url": f"https://data.census.gov/table/ACSDT1Y2024.{name.upper()}",
                    "source_column": f"acsdt1y2024-{name}.dat: {spec['column']}, {geo_id}",
                }
            )
    return out


EXPECTED_ROWS = {"admin": 1208, "acs": 1464}


def run() -> list[dict]:
    raw = read_admin()
    admin, drops = admin_rows(raw)
    qc_admin(raw)
    tables = {name: read_acs(name) for name in ACS_TABLES}
    qc_acs(tables)
    acs = acs_rows(tables)
    counts = {"admin": len(admin), "acs": len(acs)}
    if counts != EXPECTED_ROWS:
        raise SystemExit(
            f"row contract broken: {counts} != {EXPECTED_ROWS}; drops {drops}"
        )
    rows = admin + acs
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rows, indent=1) + "\n")
    return rows


if __name__ == "__main__":
    out = run()
    print(f"wrote {len(out)} rows to {OUT}")

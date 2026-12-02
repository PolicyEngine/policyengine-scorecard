"""Effective calibration relationship per (program, metric).

The doctrine (issue #1 point 2) exists to label tautologies: a comparison
whose PE side was disciplined toward the same administrative quantity class
the external number embodies is not a validation win. Urban's own numbers are
never literally consumed by Microcosm targets, but the FNS/SSA/SOI series
underlying several of its columns are — so relationship is assigned at the
(program, metric) level from the certified build's documented target surface
and seeds (docs/replication-assessment.md §3-§4), not defaulted.

This module is the canonical home; pipeline/build_comparison.py mirrors it
for the JSON path until that path reads the DB.
"""

from .models import CalibrationRelationship as CR
from .models import Metric

_FNS = (
    CR.CONSUMED_AS_TARGET,
    "§3-§4: SNAP participating units count-calibrated to FNS average-month "
    "household counts (national + state) — the same admin-caseload class as "
    "Urban's numerator",
)
_SSA = (
    CR.CONSUMED_AS_TARGET,
    "§3: SSI count-calibrated to SSA state recipient counts and payments",
)
_ASPE = (
    CR.SEED_SOURCE,
    "§3: TANF flag seeded at ASPE 0.219 — a TRIM3 rate, the same model "
    "family as ATTIS; only dollar targets exist (missed −36%)",
)
_HELD_ELIG = (
    CR.HELD_OUT,
    "§4: no eligibility targets; eligibility is disciplined only indirectly "
    "via income/demographic margins",
)

_MAP = {
    ("snap", Metric.PARTICIPATION_RATE): _FNS,
    ("snap", Metric.PARTICIPATION_GAP_COUNT): _FNS,
    ("snap", Metric.PARTICIPANT_COUNT): _FNS,
    ("snap", Metric.ELIGIBLE_COUNT): _HELD_ELIG,
    ("snap", Metric.ELIGIBILITY_RATE): _HELD_ELIG,
    ("ssi", Metric.PARTICIPATION_RATE): _SSA,
    ("ssi", Metric.PARTICIPATION_GAP_COUNT): _SSA,
    ("ssi", Metric.PARTICIPANT_COUNT): _SSA,
    ("ssi", Metric.ELIGIBLE_COUNT): (
        CR.HELD_OUT,
        "payable-under-forced construction; §4 targets recipient counts, "
        "not eligible counts",
    ),
    ("ssi", Metric.ELIGIBILITY_RATE): (
        CR.HELD_OUT,
        "payable-under-forced construction; §4 targets recipient counts, "
        "not eligible counts",
    ),
    ("tanf", Metric.PARTICIPATION_RATE): _ASPE,
    ("tanf", Metric.PARTICIPATION_GAP_COUNT): _ASPE,
    ("tanf", Metric.PARTICIPANT_COUNT): _ASPE,
    ("tanf", Metric.ELIGIBLE_COUNT): _HELD_ELIG,
    ("tanf", Metric.ELIGIBILITY_RATE): _HELD_ELIG,
    ("eitc", Metric.ELIGIBLE_COUNT): (
        CR.HELD_OUT,
        "forced-flag positive-credit count is not itself a target; SOI "
        "claims targets discipline a subset",
    ),
    ("eitc", Metric.ELIGIBILITY_RATE): (
        CR.HELD_OUT,
        "forced-flag positive-credit count is not itself a target; SOI "
        "claims targets discipline a subset",
    ),
    ("ctc_refund", None): (
        CR.CONSUMED_AS_TARGET,
        "§4-§5: refundable CTC claims and dollars are SOI-targeted; no "
        "take-up flag exists, so the count is claims-shaped",
    ),
    ("wic", None): (
        CR.HELD_OUT,
        "§4: zero WIC calibration targets; §6: the near-match is out-of-sample",
    ),
    ("housing", None): (CR.HELD_OUT, "§4: zero housing targets"),
    ("liheap", None): (CR.HELD_OUT, "no PE national model consumes these"),
    ("ccdf", None): (CR.HELD_OUT, "no PE national model consumes these"),
    # poverty blocks (Urban tidy programs "base"/"fullpart")
    ("base", None): (CR.HELD_OUT, None),  # basis set below (permanent)
    ("fullpart", None): (CR.HELD_OUT, None),
}

# Doctrine (Max, 2026-08-02, final formulation): we may not calibrate
# against ANY tax-benefit quantity from a survey — reported or computed —
# or anything derived from such. Four quadrants: admin tax-benefit
# quantities = targets (SOI, FNS, SSA, ACF); raw survey quantities =
# targets (ACS population/structure/income margins); survey tax-benefit
# quantities (total SNAP from the CPS) and their derivatives (SPM/OPM
# poverty above all; other models' survey-based estimates) = NEVER.
# Microcosm replaces the survey's tax-benefit measurement with imputed,
# computed, admin-calibrated values; fitting the survey-derived version
# launders its error back in and destroys the validation signal. Release
# gates may fail on held-out regressions (issue #1 point 3); fitting the
# statistic is categorically different and prohibited.
PERMANENT_HOLDOUT_METRICS = frozenset(
    {
        Metric.POVERTY_RATE,
        Metric.POVERTY_RATE_CHANGE,
        Metric.POVERTY_COUNT_CHANGE,
        # A poverty COUNT is the same survey-derived quantity as a poverty
        # rate with the denominator multiplied back in; the doctrine covers
        # "anything derived from such". Added with the UK HBAI ingest (#33),
        # which is the first population to carry poverty counts.
        Metric.POVERTY_COUNT,
    }
)
PERMANENT_HOLDOUT_BASIS = (
    "PERMANENT holdout (doctrine 2026-08-02): no tax-benefit quantity from "
    "a survey — reported or computed — nor anything derived from such may "
    "be a calibration target; SPM poverty derives from survey tax-benefit "
    "measurement. Admin tax-benefit quantities and raw survey margins "
    "(ACS population/structure) remain legitimate targets."
)


def never_calibrate(metric) -> bool:
    """True if this metric may never become a calibration target."""
    return Metric(metric) in PERMANENT_HOLDOUT_METRICS


def effective_relationship(program, metric):
    """(CalibrationRelationship, basis) for a program × Metric pair."""
    if metric is not None and never_calibrate(metric):
        return CR.HELD_OUT, PERMANENT_HOLDOUT_BASIS
    hit = _MAP.get((program, metric)) or _MAP.get((program, None))
    if hit is None:
        return CR.HELD_OUT, "no PE consumption identified"
    return hit


# --- US sources with a source-keyed rule ----------------------------------
# effective_relationship is the US default, keyed on (program, metric). A
# source whose quantities need a per-source reading of the certified
# target surface is assigned here instead. Unknown combinations raise.
#
# IRS/Census EITC participation (lane nta-eitc), read 2026-10-06 from the
# us-6.2.1 release's calibration_diagnostics.json (5,659 targets): SOI
# Historic Table 2 TY2022 State EITC claims and amounts, by number of
# children, are targets for all 51 jurisdictions (claims within 0.22%,
# by-children claims within 1.7%), as are SOI TY2024 national EITC
# returns (by AGI band) and amount. microcosm's federal_eitc_by_state.json
# comment ("EITC is calibrated nationally, not per state") predates this.
# The participation rate's numerator is therefore the targeted admin
# claims class — the SNAP precedent (_FNS) — and the take-up flag beneath
# it is seeded from an older edition of this very series (NTA 2020 Report,
# Vol. 3, Fig. A.7, TY2016). Eligibility has no target.
_IRS_EITC_CONSUMED = (
    CR.CONSUMED_AS_TARGET,
    "us-6.2.1 calibration targets SOI TY2022 State EITC claims and amounts "
    "by number of children (51 jurisdictions; claims within 0.22%) and SOI "
    "TY2024 national EITC returns and amount — the rate's numerator class; "
    "takes_up_eitc is seeded from the NTA 2020 Report (TY2016 IRS-Census "
    "participation by children). Non-claimants and unclaimed dollars "
    "derive from the same numerator.",
)
_IRS_EITC_HELD = (
    CR.HELD_OUT,
    "modeled EITC eligibility (units, and dollars at full take-up): no "
    "eligibility target in the us-6.2.1 calibration; the State and "
    "national EITC targets fit claims, not the eligible population",
)


# Census STC individual income tax collections (lane census-stc, #176),
# read 2026-10-15 from the same calibration_diagnostics.json: the FY2023
# T40 collections of 44 jurisdictions (41 States with a broad income tax,
# DC, New Hampshire and Washington) are targets
# (census_stc.fy2023.individual_income_tax_collections.<st>.t40), matched
# against the CY2024 State income tax. Other fiscal years of the series
# are not targets, but they are the same quantity one or two years on.
CENSUS_STC_TARGET_YEAR = 2023
_CENSUS_STC_CONSUMED = (
    CR.CONSUMED_AS_TARGET,
    "us-6.2.1 calibrates to Census STC FY2023 T40 individual income tax "
    "collections for 44 jurisdictions "
    "(census_stc.fy2023.individual_income_tax_collections.<st>.t40), "
    "matched against CY2024 State income tax; soft targets, so the "
    "calibrated value can still miss",
)
_CENSUS_STC_HELD = (
    CR.HELD_OUT,
    "not a calibration target; the FY2023 value of this series is (44 "
    "jurisdictions), so a later fiscal year is out of sample only by the "
    "year's growth",
)


# Explore baseline lane (#275), read 2026-11-30 from the two datasets
# us-6.20.2 serves Explore: the national build populace-us-2024-spm-20260915
# (calibration_diagnostics.json sha256 870449b4…, 5,659 targets; the
# nation's figures) and the ACS-local build
# populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z (sha256
# 1f7e609a…, 4,765 targets; States and districts). A claim is
# consumed_as_target only when its own series AND year is a target of the
# dataset its PE value comes from; a later or earlier year of a targeted
# series is held_out with that note (the census-stc precedent). Keys:
# (source, program, metric, statistic) -> {period: (relationship, basis)}
# for consumed years, plus the held-out basis for every other year.
_EXPLORE_TARGETED = {
    ("usda_fns", "snap", "benefit_cost", "benefits_paid"): (
        {2024},
        "usda_snap.fy2024.state_benefits.<st> and national_benefits are "
        "targets in both datasets",
    ),
    ("usda_fns", "snap", "participant_count", "qc_average_month_households"): (
        set(),
        "FY2024 Program Operations households "
        "(usda_snap.fy2024.state_average_monthly_households) are targets in "
        "both datasets; this FY2023 QC series is the same class one year back",
    ),
    ("irs_soi_state", "eitc", "return_count", "eitc"): (
        {2023},
        "SOI Historic Table 2 TY2022 State EITC claims are targets in both "
        "datasets; TY2023 national EITC returns (Table 2.5) are a national "
        "target, so the TY2023 US row is consumed and the State rows are "
        "the targeted class one year on",
    ),
    ("irs_soi_state", "eitc", "tax_credits_applied", "eitc"): (
        {2023},
        "SOI TY2022 State EITC amounts are targets; the TY2023 national "
        "amount (Table 2.5) is a national target",
    ),
    ("irs_soi_state", "ctc", "return_count", "ctc_odc_nonrefundable"): (
        set(),
        "SOI Historic Table 2 TY2022 CTC claims (State and US) are targets "
        "in both datasets; TY2023 is the targeted class one year on",
    ),
    ("irs_soi_state", "ctc", "tax_credits_applied", "ctc_odc_nonrefundable"): (
        set(),
        "SOI TY2022 CTC amounts are targets; TY2023 is one year on",
    ),
    ("irs_soi_state", "ctc", "return_count", "actc"): (
        set(),
        "SOI TY2022 ACTC claims are targets; TY2023 is one year on",
    ),
    ("irs_soi_state", "ctc", "tax_credits_applied", "actc"): (
        set(),
        "SOI TY2022 ACTC amounts are targets; TY2023 is one year on",
    ),
    ("cms_marketplace", "aca_ptc", "enrollment", "oep_plan_selections_with_aptc"): (
        set(),
        "OEP 2024 State APTC recipients (cms_aca.oep2024.state_marketplace."
        "<st>.aptc_recipients) are national-build targets; PY2026 is two "
        "open enrollments on; the ACS-local build has no ACA target",
    ),
    (
        "cms_marketplace",
        "aca_ptc",
        "enrollment",
        "effectuated_with_aptc_average_month",
    ): (
        set(),
        "effectuated enrollment is not a target; OEP 2024 APTC plan "
        "selections are (national build)",
    ),
    (
        "cms_marketplace",
        "aca_ptc",
        "average_monthly_benefit",
        "oep_average_monthly_aptc",
    ): (
        set(),
        "no APTC amount target in either dataset",
    ),
    (
        "cms_marketplace",
        "aca_ptc",
        "average_monthly_benefit",
        "effectuated_average_monthly_aptc",
    ): (
        set(),
        "no APTC amount target in either dataset",
    ),
    ("cms_medicaid", "medicaid", "enrollment", "medicaid_excluding_chip"): (
        set(),
        "December 2024 State Medicaid enrollment (cms_medicaid.month2024_12."
        "state_enrollment.<st>.total_medicaid_enrollment) is a target in "
        "both datasets; July 2026 is the same class 19 months on",
    ),
    ("macpac", "medicaid", "benefit_cost", "benefits_and_administration_all_funds"): (
        set(),
        "no Medicaid spending target in either dataset",
    ),
    ("ssa", "ssi", "participant_count", "december"): (
        set(),
        "CY2024 State SSI recipients (ssa_supplement.cy2024.ssi_recipients) "
        "are national-build targets; December 2025 is one year on",
    ),
    ("ssa", "ssi", "participant_count", "any_month_in_year"): (
        set(),
        "not a target; SSI recipient counts by area and age are",
    ),
    ("ssa", "ssi", "benefit_cost", "december_payments"): (
        set(),
        "CY2024 State SSI payments are national-build targets; December "
        "2025 is one month a year on",
    ),
    ("ssa", "ssi", "benefit_cost", "annual_payments"): (
        {2024},
        "ssa_supplement.cy2024.oasdi_ssi_payments.ssi_payments is a "
        "national-build target",
    ),
    ("ssa", "social_security", "participant_count", "december"): (
        set(),
        "no Social Security beneficiary-count target in either dataset",
    ),
    ("ssa", "social_security", "benefit_cost", "december_payments"): (
        set(),
        "CY2024 Social Security payments by type are national-build "
        "targets; December 2025 is one month a year on",
    ),
    ("ssa_trustees", "social_security", "benefit_cost", "annual_payments"): (
        {2024},
        "ssa_supplement.cy2024.oasdi_ssi_payments.social_security_benefits "
        "is a national-build target (the same CY2024 quantity, another "
        "SSA publication)",
    ),
    ("hhs_acf", "tanf", "participant_count", "average_month"): (
        set(),
        "no TANF caseload target; TANF take-up is seeded (ASPE/TRIM3)",
    ),
    ("hhs_acf", "tanf", "benefit_cost", "basic_assistance_all_funds"): (
        {2024},
        "hhs_acf_tanf.fy2024.cash_assistance.us.basic_assistance_"
        "excluding_relative_foster_care_and_adoption_guardianship.all_funds "
        "is a national-build target",
    ),
    ("usda_fns", "wic", "participant_count", "average_month"): (
        set(),
        "zero WIC targets in either dataset",
    ),
    ("usda_fns", "wic", "benefit_cost", "food_cost"): (
        set(),
        "zero WIC targets in either dataset",
    ),
    (
        "usda_fns",
        "school_meals",
        "participant_count",
        "nslp_average_daily_all_prices",
    ): (
        set(),
        "zero school meal targets in either dataset",
    ),
    (
        "usda_fns",
        "school_meals",
        "participant_count",
        "nslp_average_daily_free_reduced",
    ): (
        set(),
        "zero school meal targets in either dataset",
    ),
    ("usda_fns", "school_meals", "benefit_cost", "federal_cost_all_school_food"): (
        set(),
        "zero school meal targets in either dataset",
    ),
    ("census_acs", "household_income", "gini", "gini_household_income"): (
        set(),
        "not a target: neither dataset targets an income-distribution "
        "statistic; ACS income margins enter only as raw survey inputs",
    ),
    ("census_acs", "household_income", "income_statistic", "median_household_income"): (
        set(),
        "not a target in either dataset",
    ),
}
# Series whose consumed year is a NATIONAL target only: the State rows of
# that year stay held out (the State series is targeted one year back).
_EXPLORE_NATIONAL_ONLY = frozenset(
    {
        ("irs_soi_state", "eitc", "return_count", "eitc"),
        ("irs_soi_state", "eitc", "tax_credits_applied", "eitc"),
    }
)
_ACS_SNAP = (
    CR.HELD_OUT,
    PERMANENT_HOLDOUT_BASIS
    + " ACS SNAP receipt is survey-reported, a tax-benefit quantity from a "
    "survey.",
)


def explore_baseline_relationship(
    source, program, metric, statistic, period, geography
):
    """(CalibrationRelationship, basis) for an explore-baseline claim.
    Unknown series raise: each needs a deliberate reading of the targets."""
    if source == "census_acs" and program == "snap":
        return _ACS_SNAP
    key = (source, program, Metric(metric).value, statistic)
    if key not in _EXPLORE_TARGETED:
        raise ValueError(f"explore_baseline {key} needs a deliberate relationship")
    years, basis = _EXPLORE_TARGETED[key]
    consumed = period in years and (
        key not in _EXPLORE_NATIONAL_ONLY or geography == "US"
    )
    return (CR.CONSUMED_AS_TARGET if consumed else CR.HELD_OUT), basis


def us_source_relationship(source, program, metric, period=None):
    """(CalibrationRelationship, basis) for a US claim whose source has a
    source-keyed rule; every other source takes effective_relationship.
    ``period`` is needed only by rules that depend on the claim's year."""
    if metric is not None and never_calibrate(metric):
        return CR.HELD_OUT, PERMANENT_HOLDOUT_BASIS
    if source == "census_stc":
        if Metric(metric) is not Metric.TAX_COLLECTIONS or period is None:
            raise ValueError(
                f"census_stc {program}/{metric} needs a deliberate "
                "relationship assignment (and the claim's period)"
            )
        if period == CENSUS_STC_TARGET_YEAR:
            return _CENSUS_STC_CONSUMED
        return _CENSUS_STC_HELD
    if source == "irs_eitc_participation":
        metric = Metric(metric)
        if program == "eitc" and metric in (
            Metric.PARTICIPATION_RATE,
            Metric.PARTICIPATION_GAP_COUNT,
            Metric.UNCLAIMED_BENEFIT_AMOUNT,
        ):
            return _IRS_EITC_CONSUMED
        if program == "eitc" and metric in (
            Metric.ELIGIBLE_COUNT,
            Metric.BENEFIT_COST,
        ):
            return _IRS_EITC_HELD
        raise ValueError(
            f"irs_eitc_participation {program}/{metric.value} needs a "
            "deliberate relationship assignment"
        )
    return effective_relationship(program, metric)


# --- UK sources (#33) ----------------------------------------------------
# Assigned from the LITERAL consumption surfaces, read at the certified
# pins (2026-08-19): populace-uk-2023-dd68c73 embeds policyengine-uk-data
# @ dd68c73, whose targets/sources/{obr,dwp,hmrc_spi}.py define the 149
# consumed targets; engine-side take-up parameters read from
# policyengine-uk (gov/dwp/*/takeup.yaml). consumed_as_target is claimed
# ONLY where a row's quantity matches a named consumed line; everything
# else is seed_source (shared base or parameter seeding, evidence named)
# or held_out. Never family-wide defaults in either direction.

# OBR EFO Table 4.9 welfare lines consumed by pe-uk-data@dd68c73
# (targets/sources/obr.py::_parse_welfare row labels; March-2026 EFO,
# forecast columns FY2024-25..2030-31 — the FY2024-25 OUTTURN column is
# also read there, but outturn cells route to Chronicle, never to claims).
# Stated in the ADAPTER's program vocabulary; the pe-uk-data label each
# maps to is quoted (targets/sources/obr.py benefit_rows, verbatim).
OBR_CONSUMED_WELFARE_PROGRAMS = frozenset(
    {
        "housing_benefit_not_jsa",  # "Housing benefit (not on JSA)"
        "dla_and_pip",  # "Disability living allowance and personal indep…"
        "incapacity_benefits",  # "Incapacity benefits"
        "attendance_allowance",  # "Attendance allowance"
        "pension_credit",  # "Pension credit"
        "carers_allowance",  # "Carer's allowance"
        "statutory_maternity_pay",  # "Statutory maternity pay"
        "winter_fuel_payment",  # "Winter fuel payment"
        "universal_credit",  # "Universal credit" (in-cap + outside-cap)
        "child_benefit",  # "Child benefit"
        "state_pension",  # "State pension"
        "jobseekers_allowance",  # "Jobseeker's allowance"
    }
)
_OBR_CONSUMED = (
    CR.CONSUMED_AS_TARGET,
    "pe-uk-data@dd68c73 targets/sources/obr.py::_parse_welfare consumes "
    "this Table 4.9 line's March-2026 EFO forecast values as calibration "
    "targets (read 2026-08-19).",
)
_OBR_UNCONSUMED = (
    CR.HELD_OUT,
    "Table 4.9 line NOT in pe-uk-data@dd68c73's consumed welfare set "
    "(targets/sources/obr.py, read 2026-08-19); forecast-vs-forecast "
    "comparison.",
)

# DWP income-related-benefits take-up (FYE 2024 publication, adapter #43).
# Engine evidence (policyengine-uk, read 2026-08-19):
#   gov/dwp/pension_credit/takeup.yaml = 0.7, citing the FYE-2020 edition
#   of THIS series -> the parameter is seeded from an older edition;
#   gov/dwp/housing_benefit/takeup.yaml = 1.0 "by definition ... only
#   current claimants are eligible (no new claims)" -> a stated modeling
#   choice, the live comparator for policyengine-uk#1813.
# Administrative cells (recipient counts, amounts claimed) route to
# Chronicle and never reach these claims.
_PC_TAKEUP_SEED = (
    CR.SEED_SOURCE,
    "policyengine-uk pension_credit/takeup.yaml (0.7) cites the FYE-2020 "
    "edition of this series — parameter seeding from an older edition, "
    "not calibration to this one; edition mismatch (FYE-2024 here) is a "
    "named axis. Modeled derivatives (entitled non-recipients, unclaimed "
    "amounts) share the seeding series.",
)
_HB_TAKEUP_HELD = (
    CR.HELD_OUT,
    "policyengine-uk housing_benefit/takeup.yaml sets 1.0 by stated "
    "design ('only current claimants are eligible — no new claims'); "
    "nothing is fitted to this series. Live comparator for "
    "policyengine-uk#1813.",
)

# HMRC liabilities (adapter #45): HMRC's liabilities statistics are SPI
# projections; pe-uk-data@dd68c73 consumes SPI Tables 3.6/3.7 income-band
# distributions (targets/sources/hmrc_spi.py) — a shared microdata base,
# not these statistics themselves.
_HMRC_SPI_SEED = (
    CR.SEED_SOURCE,
    "shared SPI base: pe-uk-data@dd68c73 consumes SPI Tables 3.6/3.7 "
    "income-band distributions (targets/sources/hmrc_spi.py, read "
    "2026-08-19); these liabilities tables are projections from the same "
    "SPI microdata, not themselves consumed.",
)
_HMRC_RECKONER_HELD = (
    CR.HELD_OUT,
    "ready-reckoner rows are HMRC model claims (policy-change scores); "
    "nothing in pe-uk-data consumes them.",
)

# DWP workplace pension participation (#98). ASHE-derived, like the LPC
# lane, so the survey difference is the first divergence axis.
_DWP_PENSIONS_HELD = (
    CR.HELD_OUT,
    "DWP's workplace pension participation estimates are derived from ONS "
    "ASHE, an employer survey of jobs, where the certified "
    "policyengine-uk world is FRS-based; no pe-uk-data target and no "
    "policyengine-uk parameter is fitted to a participation rate "
    "(consumption surfaces read 2026-08-25 at the certified pins). Note "
    "the engine models pension contributions and their relief but has no "
    "pension commencement lump sum at all, so the pensions question this "
    "scorecard can ask is narrower than the pensions system.",
)

# Low Pay Commission (#88). Built on ASHE — an employer survey of JOBS —
# where the certified PE-UK world is FRS-based, a household survey. That
# difference is the first divergence axis, not an afterthought.
_LPC_HELD = (
    CR.HELD_OUT,
    "Low Pay Commission coverage and bite estimates are built on the "
    "Annual Survey of Hours and Earnings, an employer survey of jobs; the "
    "certified policyengine-uk world is FRS-based, a household survey, "
    "and no pe-uk-data target or policyengine-uk parameter is fitted to "
    "an LPC statistic (consumption surfaces read 2026-08-24 at the "
    "certified pins). The bite denominator is ASHE's own median hourly "
    "wage, so a PE-vs-LPC bite gap is a survey-population difference "
    "before it is an engine question.",
)

# HMT's Budget distributional analysis (#61). The resolver used to fail
# closed on this source, which was correct but temporary — the entry is
# made deliberately, with its evidence, BEFORE any numeric row can land,
# so the first digitized decile does not arrive needing an emergency
# relationship decision.
_HMT_DA_HELD = (
    CR.HELD_OUT,
    "HM Treasury's distributional analysis is a closed departmental "
    "microsimulation scored against HMT's own no-policy-change "
    "counterfactual; no pe-uk-data target and no policyengine-uk "
    "parameter is fitted to a decile impact from it (consumption "
    "surfaces read 2026-08-19 at the certified pins — the only HMT "
    "material with a consuming pin is the uk_hmt fiscal-event costings "
    "family, which is itself held out). Its benefits-in-kind public-"
    "services allocation has no PE counterpart at all, so a large part "
    "of every bar is not_expressible rather than divergent.",
)

# ONS effects of taxes and benefits (#90). A national statistic built on
# a DIFFERENT survey from the certified PE-UK world (HFS/LCFS vs FRS), so
# it is neither a calibration target nor a shared-input tautology.
_ONS_ETB_HELD = (
    CR.HELD_OUT,
    "ONS's Effects of Taxes and Benefits estimates are built on the "
    "Household Finances Survey / Living Costs and Food Survey, not the "
    "FRS the certified policyengine-uk world uses, and no pe-uk-data "
    "target or policyengine-uk parameter is fitted to an ETB statistic "
    "(consumption surfaces read 2026-08-24 at the certified pins). Its "
    "benefits-in-kind allocation has no PE counterpart at all, so the "
    "`final` income concept is a coverage gap rather than a divergence.",
)

# UK think tanks (#86). Both are INDEPENDENT models — which is precisely
# why their rows are worth carrying: agreement is evidence rather than a
# tautology. Verified at the certified pin before staging, per the #48
# rule that a held-out claim states where it looked.
_THINKTANK_HELD = {
    "ifs": (
        CR.HELD_OUT,
        "TAXBEN is the IFS's own microsimulation model, maintained "
        "independently of PolicyEngine; no pe-uk-data target and no "
        "policyengine-uk parameter is fitted to an IFS output "
        "(consumption surfaces read 2026-08-24 at the certified pins — "
        "the only IFS material the repo previously referenced is the "
        "Green-Budget options BASELINE world in baselines.py, which is a "
        "counterfactual descriptor, not a calibration target).",
    ),
    "resolution_foundation": (
        CR.HELD_OUT,
        "Resolution Foundation's living-standards modelling is "
        "independent of PolicyEngine and nothing in pe-uk-data or "
        "policyengine-uk consumes it (surfaces read 2026-08-24 at the "
        "certified pins). Note that RF itself re-publishes government "
        "figures; those rows are dropped at ingest rather than carried "
        "as RF claims, so this relationship covers RF's OWN outputs only.",
    ),
}

_UKMOD_HELD = (
    CR.HELD_OUT,
    "UKMOD is a peer microsimulation, not a calibration source; no PE UK "
    "parameter is fitted to its published statistics.",
)

# OBR published policy EFFECTS (#55): package impacts on GDP/CPI, the
# per-measure supply-side scorings, and the decisions' effect on
# borrowing. Distinct from the obr welfare-baseline source, whose
# FY2024-25 outturn column pe-uk-data does consume: nothing in
# pe-uk-data or policyengine-uk reads a macro-effect path — they are
# what the Macro members are scored AGAINST.
_OBR_POLICY_EFFECTS_HELD = (
    CR.HELD_OUT,
    "OBR macro/policy-effect estimates are scored, never consumed: no "
    "pe-uk-data target and no policyengine-uk parameter is fitted to a "
    "GDP/CPI impact path, a supply-side scoring, or the decisions' "
    "effect on borrowing (consumption surfaces read 2026-08-19 at the "
    "certified pins; the obr welfare source is the only OBR material "
    "with a consuming pin).",
)

# OBR Policy Measures Database costings (#56, mode 2): the certified
# scorecard lines HM Treasury publishes at each fiscal event, held out
# for the same reason as the EFO tables — policyengine-uk consumes the
# OBR economy determinants and the welfare forecast lines, never a
# measure's costing (consumption surfaces read 2026-08-19 at the
# certified pins; targets/sources/obr.py in pe-uk-data@dd68c73).
_OBR_PMD_HELD = (
    CR.HELD_OUT,
    "OBR-certified measure costings (Policy Measures Database, November "
    "2025 vintage) are scored, never consumed: no pe-uk-data target and "
    "no policyengine-uk parameter is fitted to a scorecard line "
    "(consumption surfaces read 2026-08-19 at the certified pins).",
)


# Autumn Budget 2025 port (#136): every producer that scored the Budget,
# assigned one by one. All held_out — nothing in pe-uk-data@dd68c73
# (targets/sources/{obr,dwp,hmrc_spi}.py) or policyengine-uk 2.89.2
# (takeup.yaml files, economic_assumptions) reads a think-tank, a
# consultancy's or a commercial firm's Budget scoring; consumption surfaces
# read 2026-09-24 at the certified pins. The one OBR caveat is stated on
# its entry. Never family-wide defaults: a source absent here raises.
_AB2025_SURFACES = (
    " (consumption surfaces read 2026-09-24 at the certified pins: "
    "pe-uk-data@dd68c73 targets and policyengine-uk 2.89.2 takeup and "
    "economic_assumptions trees)."
)
_AB2025_HELD: dict[str, tuple] = {
    "jrf": (
        CR.HELD_OUT,
        "JRF's projections run the shared Landman/IPPR tax-benefit model and its own HBAI work; neither is consumed"
        + _AB2025_SURFACES,
    ),
    "ippr": (
        CR.HELD_OUT,
        "IPPR's tax-benefit model outputs and gambling/property arithmetic are scored, never consumed"
        + _AB2025_SURFACES,
    ),
    "cpag": (
        CR.HELD_OUT,
        "CPAG's UKMOD B1.13 runs are a peer microsimulation's output, not a calibration source"
        + _AB2025_SURFACES,
    ),
    "policy_in_practice": (
        CR.HELD_OUT,
        "Policy in Practice's local-authority UC administrative shares are held out: pe-uk-data's UC targets are DWP national caseload and expenditure, not PiP's council extracts"
        + _AB2025_SURFACES,
    ),
    "entitledto": (
        CR.HELD_OUT,
        "entitledto's council tax reduction scheme survey is not a calibration source"
        + _AB2025_SURFACES,
    ),
    "trussell_wpi": (
        CR.HELD_OUT,
        "WPI Economics' severe-hardship projections for Trussell are on WPI's own definition; nothing is fitted to them"
        + _AB2025_SURFACES,
    ),
    "capital_economics": (
        CR.HELD_OUT,
        "Capital Economics's macro calls on the Budget (tax-rise size, headroom, GDP, CPI, Bank Rate) are scored, never consumed"
        + _AB2025_SURFACES,
    ),
    "goldman_sachs": (
        CR.HELD_OUT,
        "Goldman Sachs's macro calls on the Budget (tax-rise size, headroom, GDP, CPI, Bank Rate) are scored, never consumed"
        + _AB2025_SURFACES,
    ),
    "deutsche_bank": (
        CR.HELD_OUT,
        "Deutsche Bank's macro calls on the Budget (tax-rise size, headroom, GDP, CPI, Bank Rate) are scored, never consumed"
        + _AB2025_SURFACES,
    ),
    "barclays": (
        CR.HELD_OUT,
        "Barclays's macro calls on the Budget (tax-rise size, headroom, GDP, CPI, Bank Rate) are scored, never consumed"
        + _AB2025_SURFACES,
    ),
    "societe_generale": (
        CR.HELD_OUT,
        "Société Générale's macro calls on the Budget (tax-rise size, headroom, GDP, CPI, Bank Rate) are scored, never consumed"
        + _AB2025_SURFACES,
    ),
    "oxford_economics": (
        CR.HELD_OUT,
        "Oxford Economics's macro calls on the Budget (tax-rise size, headroom, GDP, CPI, Bank Rate) are scored, never consumed"
        + _AB2025_SURFACES,
    ),
    "ey_item_club": (
        CR.HELD_OUT,
        "EY ITEM Club's macro calls on the Budget (tax-rise size, headroom, GDP, CPI, Bank Rate) are scored, never consumed"
        + _AB2025_SURFACES,
    ),
    "niesr": (
        CR.HELD_OUT,
        "NIESR's HBAI regressions and NiGEM scenarios are scored, never consumed"
        + _AB2025_SURFACES,
    ),
    "centax": (
        CR.HELD_OUT,
        "CenTax's HMRC-microdata estimates are held out; the SPI targets pe-uk-data consumes are HMRC's own published statistics, not CenTax's derived figures"
        + _AB2025_SURFACES,
    ),
    "tax_policy_associates": (
        CR.HELD_OUT,
        "Tax Policy Associates' open-source models and Land Registry tabulations are not consumed"
        + _AB2025_SURFACES,
    ),
    "nef": (
        CR.HELD_OUT,
        "NEF's LCFS/SERL/EHS energy-levy incidence is not a calibration source (the consumption module's NEED calibration is administrative)"
        + _AB2025_SURFACES,
    ),
    "fraser_of_allander": (
        CR.HELD_OUT,
        "Fraser of Allander's UKMOD runs and block-grant arithmetic are not consumed"
        + _AB2025_SURFACES,
    ),
    "scottish_fiscal_commission": (
        CR.HELD_OUT,
        "SFC forecasts are not among the OBR determinants policyengine-uk uprates by; no pe-uk-data target reads them"
        + _AB2025_SURFACES,
    ),
    "wbg": (
        CR.HELD_OUT,
        "WBG's UKMOD B2025.08 gender splits are peer-model output" + _AB2025_SURFACES,
    ),
    "cebr": (
        CR.HELD_OUT,
        "Cebr's freeze yield sits on Cebr's own earnings forecast (an assumptions-registry axis, #10), not on anything consumed"
        + _AB2025_SURFACES,
    ),
    "smf": (
        CR.HELD_OUT,
        "SMF's fuel-duty and gambling estimates are not consumed" + _AB2025_SURFACES,
    ),
    "public_first": (
        CR.HELD_OUT,
        "Public First's FRS 2023-24 tabulations are the same survey pe-uk-data is built on but not a target: an independent tabulation, not a calibration"
        + _AB2025_SURFACES,
    ),
    "demos": (
        CR.HELD_OUT,
        "Demos' static arithmetic (and CenTax's, where re-published) is not consumed"
        + _AB2025_SURFACES,
    ),
    "fabian_society": (
        CR.HELD_OUT,
        "Nothing is fitted to the Fabian Society's figures. Its freeze-extension row was computed WITH PolicyEngine, which is benchmark_class same_assumptions on the claim, a different question from calibration"
        + _AB2025_SURFACES,
    ),
    "taxpayers_alliance": (
        CR.HELD_OUT,
        "TaxPayers' Alliance tallies are sums of OBR figures (dropped as restated) or its own; neither is consumed"
        + _AB2025_SURFACES,
    ),
    "cps": (
        CR.HELD_OUT,
        "CPS arithmetic on OBR paths is not consumed" + _AB2025_SURFACES,
    ),
    "onward": (
        CR.HELD_OUT,
        "Onward's FRS arithmetic is not consumed" + _AB2025_SURFACES,
    ),
    "tax_justice_uk": (
        CR.HELD_OUT,
        "Tax Justice UK's package inherits its components' yields; not consumed"
        + _AB2025_SURFACES,
    ),
    "iea": (CR.HELD_OUT, "IEA fiscal arithmetic is not consumed" + _AB2025_SURFACES),
    "policy_exchange": (
        CR.HELD_OUT,
        "Policy Exchange costings are not consumed (and not staged without the primary)"
        + _AB2025_SURFACES,
    ),
    "ppi": (
        CR.HELD_OUT,
        "Pensions Policy Institute worked examples are arithmetic on stated rates"
        + _AB2025_SURFACES,
    ),
    "loughborough_crsp": (
        CR.HELD_OUT,
        "Minimum Income Standard budgets are context benchmarks, not calibration targets"
        + _AB2025_SURFACES,
    ),
    "obr_efo": (
        CR.HELD_OUT,
        "OBR EFO costings tables, boxes, uncertainty ratings and supplementary "
        "costing notes are scored, never consumed. policyengine-uk DOES uprate "
        "by the OBR economy determinants (gov.economic_assumptions.indices.obr.*) "
        "— those forecast paths are deliberately NOT staged in this family, so "
        "the caveat stays a statement rather than a row" + _AB2025_SURFACES,
    ),
}


# Autumn Budget 2026 port (#230, tranche 2): the producers whose AB2026
# claims reach the DB and that AB2025 didn't have. Held out:
# policyengine-uk 2.151.0, the Budget-day engine, names Citizens Advice
# nowhere in its parameters or variables (searched 2026-11-05).
_AB2026_HELD: dict[str, tuple] = {
    "citizens_advice": (
        CR.HELD_OUT,
        "Citizens Advice's Budget figures are scored, never consumed "
        "(policyengine-uk 2.151.0's parameters and variables searched "
        "2026-11-05).",
    ),
}

# Centre for British Progress, "Rates and wrongs" technical appendix (lane
# uk-childcare-100k), read 2026-10-21: the certified Microcosm UK 2023 build's 149
# calibration targets (microcosm fixture packages/microcosm-data/tests/
# fixtures/uk_june_2023/populace-uk-2023-dd68c73-4aa4b14-20260619T023711Z/
# calibration_diagnostics.json) include no childcare entitlement, Tax-Free
# Childcare or CBP quantity, and policyengine-uk 2.89.2 names neither CBP
# nor CenTax anywhere in its package. CenTax's own entry is _AB2025_HELD.
_CBP_HELD = (
    CR.HELD_OUT,
    "CBP's synthetic-microsimulation reform estimates are scored, never "
    "consumed: none of the certified Microcosm UK 2023 build's 149 targets is a "
    "childcare or CBP quantity, and policyengine-uk 2.89.2 reads nothing "
    "from CBP (read 2026-10-21)",
)


def uk_relationship(source, metric, program=None, kind=None):
    """(CalibrationRelationship, basis) for a UK claim, keyed exactly.

    ``program`` is the claim's program condition; ``kind`` disambiguates
    within a source where the publication mixes products:
      dwp_takeup: "takeup_rate" | "modeled_estimate" (ENR / unclaimed) |
                  "average_award"
      uk_hmrc:    "liabilities" | "reckoner"
      obr:        forecast rows only (outturn cells route to Chronicle
                  before relationships are assigned)
    Unknown combinations raise — assignment is always deliberate.
    """
    if metric is not None and never_calibrate(metric):
        return CR.HELD_OUT, PERMANENT_HOLDOUT_BASIS
    if source == "dwp_takeup":
        if program in ("housing_benefit_pensioners", "housing_benefit"):
            return _HB_TAKEUP_HELD
        if program in (
            "pension_credit",
            "guarantee_credit",
            "savings_credit_only",
        ):
            if kind == "average_award":
                return (
                    CR.HELD_OUT,
                    "average award amounts fall out of the modelled "
                    "entitlement; not a seeding series input.",
                )
            return _PC_TAKEUP_SEED
        raise ValueError(
            f"dwp_takeup program {program!r} needs a deliberate relationship assignment"
        )
    if source == "uk_hmrc":
        if kind == "reckoner":
            return _HMRC_RECKONER_HELD
        if kind == "liabilities":
            return _HMRC_SPI_SEED
        if kind == "tiin":
            return (
                CR.HELD_OUT,
                "HMRC tax information and impact note counts (individuals "
                "affected by a measure) are scored, never consumed: pe-uk-data's "
                "SPI targets are the liabilities statistics, not TIIN impact "
                "counts" + _AB2025_SURFACES,
            )
        raise ValueError(f"uk_hmrc kind {kind!r} needs a deliberate assignment")
    if source == "obr":
        if kind == "outturn":
            raise ValueError(
                "OBR outturn cells route to Chronicle before relationship "
                "assignment — an outturn row must never become a claim"
            )
        if program in OBR_CONSUMED_WELFARE_PROGRAMS:
            return _OBR_CONSUMED
        return _OBR_UNCONSUMED
    if source == "dwp_pensions":
        return _DWP_PENSIONS_HELD
    if source == "lpc":
        return _LPC_HELD
    if source == "ons_etb":
        return _ONS_ETB_HELD
    if source in ("ifs", "resolution_foundation"):
        return _THINKTANK_HELD[source]
    if source == "obr_policy_effects":
        if kind not in ("post_behavioural", "supply_side"):
            raise ValueError(
                f"obr_policy_effects basis {kind!r} needs a deliberate assignment"
            )
        return _OBR_POLICY_EFFECTS_HELD
    if source == "ukmod":
        return _UKMOD_HELD
    if source == "hmt_distributional":
        return _HMT_DA_HELD
    if source == "hm_treasury":
        return (CR.HELD_OUT, "fiscal-event costings are scored, never consumed.")
    if source == "obr_pmd":
        return _OBR_PMD_HELD
    if source == "ons_cpi":
        return (
            CR.CONSUMED_AS_TARGET,
            "policyengine-uk enters ONS D7G7 September rates as statutory "
            "uprating inputs (gov.economic_assumptions.statutory_uprating_"
            "inputs.cpi_september); a match checks that the input is current, "
            "not model skill.",
        )
    if source == "obr_efo_economy":
        return (
            CR.CONSUMED_AS_TARGET,
            "policyengine-uk uprates by the OBR economy determinants "
            "(gov.economic_assumptions.yoy_growth.obr.*) of the EFO it last "
            "loaded; a match checks the vintage, not model skill.",
        )
    if source in _AB2025_HELD:
        return _AB2025_HELD[source]
    if source in _AB2026_HELD:
        return _AB2026_HELD[source]
    if source == "centre_for_british_progress":
        return _CBP_HELD
    if source == "dwp":
        return (
            CR.HELD_OUT,
            "FRR impact statements are scored, never consumed; the DWP "
            "quarterly deductions OUTTURN tables PE's parameters do "
            "consume are deliberately not ingested as external scores.",
        )
    raise ValueError(
        f"no UK calibration relationship for ({source!r}, {metric}, "
        f"{program!r}, {kind!r}) — assign it here rather than defaulting"
    )

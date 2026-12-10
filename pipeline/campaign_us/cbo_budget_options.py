"""Family ``cbo_budget_options`` (240 rows, run_id
campaign-20261210-cbo-budget-options).

CBO, "Options for Reducing the Deficit: 2027 to 2036" (publication 62259,
December 2026; sources/cbo-budget-options-2026/): every alternative of
options 16, 37, 38, 39, 40, 42, 45, 48 and 49, each with fiscal years
2027-2036 and the printed 2027-2031 and 2027-2036 totals. The claims are
staged by that source's adapter and ingested by
scorecard_db/ingest_cbo_budget_options.py (lane cbo-budget-options).

Revenue options (37-49) print "Decrease (-) in the deficit". PolicyEngine's
counterpart is -1 x the revenue change: the weighted sum of federal
``income_tax`` (liability net of refundable credits, so credit outlays are
in) under the option minus under current law, plus, for options 48 and 49,
the change in employee and employer Social Security and Medicare tax,
self-employment tax and Additional Medicare Tax. Tax years 2027-2036, each
option in effect from 1 January 2027, one fresh simulation per (world,
year). Fiscal years: FY t = 0.25 x TY(t-1) + 0.75 x TY t with TY2026 = 0, so
FY2027 = 0.75 x TY2027 and the 2027-2036 total is TY2027..TY2035 +
0.75 x TY2036; the run log keeps the tax-year values.

Option 16 prints "Change in mandatory outlays" and takes effect in July
2027. PolicyEngine's benefit variable ``school_meal_net_subsidy`` nets the
paid-meal rate out of every child's subsidy, so zeroing the paid rate would
RAISE it; the counterpart is instead the federal reimbursement itself:
sum over SPM units of ``school_meal_daily_subsidy`` (lunch plus breakfast
at the unit's tier) x K-12 children x ``school_days``. The paid rates go to
zero from 2027-07-01. PolicyEngine reads annual parameters at 1 January,
so the change first applies in year 2028, and since the rates are set
each July, PE year t carries the rates of school year (t-1)-t, the school
year inside FY t: FY t <- PE year t.

Reforms (each from 2027-01-01 to ``common.FAR_END`` unless stated):

* 37 all / four highest / two highest: ``gov.irs.income.bracket.rates.N``
  +0.02 for N = 1-7 / 4-7 / 6-7 (10-37 percent -> 12-39).
* 38 (three thresholds): ``gov.contrib.crfb.surtax.in_effect`` true (the
  contributed AGI surtax); in ``rate.single`` and ``rate.joint`` bracket 1's
  threshold -> the CBO threshold (20,000 / 100,000 / 300,000 single and
  40,000 / 200,000 / 600,000 joint), indexed from 2028 on
  ``gov.irs.uprating`` relative to 2027 and unrounded (CBO: "adjusted for
  inflation", no index or rounding stated), and brackets 1 and 2 at 0.02;
  ``increased_base.in_effect`` stays false (AGI only).
* 39 eliminate: ``gov.contrib.congress.romney.family_security_act.
  remove_head_of_household`` true.
* 40 eliminate: ``gov.irs.deductions.itemized_deductions`` -> [] and
  ``wagering_losses_deduction`` dropped from
  ``gov.irs.deductions.deductions_if_itemizing`` (the current-law list of
  each year, read from the engine).
* 42 AOTC + LLC: ``gov.irs.credits.education.american_opportunity_credit.
  abolition`` and ``lifetime_learning_credit.abolition`` true; the second
  alternative also sets ``gov.irs.ald.student_loan_interest.cap`` (single,
  joint, head of household, surviving spouse) to 2,500 - 250 x (year - 2026):
  2,250 in 2027 to 0 in 2036.
* 45: ``gov.irs.capital_gains.rates.1/2/3`` 0 / 0.15 / 0.20 -> 0.02 / 0.17
  / 0.22.
* 48 earnings: ``gov.irs.payroll.medicare.rate.employee`` 0.0145 -> 0.0345
  and ``gov.irs.self_employment.rate.medicare`` 0.029 -> 0.049 (the new 2
  percent tax on all earnings, paid by employees, at the same rate for the
  self-employed, uncapped).
* 49 no additional benefits: ``gov.irs.payroll.social_security.cap`` ->
  infinity.
* 16: ``gov.usda.school_meals.amount.{nslp,sbp}.{CONTIGUOUS_US,AK,HI}.PAID``
  -> 0 from 2027-07-01.

Not computed (pe_gap, with the reason on each row): 39 limited to a child
under 17 (policyengine-us#12245), 40 with the PTE SALT workaround closed
(no pass-through-entity tax in the engine), 40 limited to 22 percent (no
lever: the engine's limitation is OBBB's 2/37 rule), 48 on all compensation
(no employer retirement contributions or group term life insurance). 49
with benefits on all taxed earnings is concept_mismatch: it carries the
first alternative's revenue change and lacks CBO's off-budget benefit
outlays.

Jobs: 15 worlds (current law and the 14 computed reforms) x 10 years, and
the two reproduction checks the Tax Foundation family runs (the TPC family's
CY2026 current law and CTC option 1, staged us-6.2.1 value -12,422,174,012),
which tie the environment to the bundle the other US families ran on. 152
jobs, on Modal, one container per job, never locally:

    caffeinate -i -s modal run --detach pipeline/campaign_us/modal_run.py \\
        --family cbo_budget_options

which writes sources/campaign-20261210/us/cbo_budget_options.jsonl and the
run log pipeline/campaign_us/runs/cbo_budget_options__<bundle_id>.json.
From a saved results file:

    python3 pipeline/campaign_us/cbo_budget_options.py --results <results.json> \\
        [--modal-call <id> --modal-tag <tag>]
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from common import FAR_END, REPO, log, now_utc, provenance

STEM = "cbo_budget_options"
RUN_ID = "campaign-20261210-cbo-budget-options"
OUT_DIR = REPO / "sources" / "campaign-20261210" / "us"
SOURCE_DIR = REPO / "sources" / "cbo-budget-options-2026"
EXTRACT = REPO / "data" / "externals" / "cbo-budget-options-2026.json"
YEARS = tuple(range(2027, 2037))
START = YEARS[0]
WINDOWS = {"2027-2031": (2027, 2031), "2027-2036": (2027, 2036)}
MEALS_START = "2027-07-01"

DEFICIT_ROW = "Decrease (-) in the deficit"
OUTLAY_ROW = "Change in mandatory outlays"
# The claim conditions scorecard_db/ingest_cbo_budget_options.py writes
# (tests check every staged row resolves to exactly one claim).
SIGN_CONVENTION = {
    DEFICIT_ROW: "positive = cost (increases the deficit); as printed in the "
    "row 'Decrease (-) in the deficit', negative numbers reduce the deficit",
    OUTLAY_ROW: "positive = increase in mandatory outlays; as printed in the "
    "row 'Change in mandatory outlays', negative numbers are lower outlays",
}
METRIC = {DEFICIT_ROW: "primary_deficit_change", OUTLAY_ROW: "benefit_cost_change"}
DATA_VINTAGE = "cbo_baseline_2026_02_updated_2026_06_10"

# key -> (option, CBO's label verbatim, world that computes it, status)
ALTERNATIVES = {
    "16": (
        16,
        "Eliminate Subsidies for Certain Meals in the National School Lunch, "
        "School Breakfast, and Child and Adult Care Food Programs",
        "16",
        "constructed",
    ),
    "37a": (
        37,
        "Raise tax rates on ordinary income in all tax brackets by 2 percentage points",
        "37a",
        "constructed",
    ),
    "37b": (
        37,
        "Raise tax rates on ordinary income in the four highest tax brackets "
        "by 2 percentage points",
        "37b",
        "constructed",
    ),
    "37c": (
        37,
        "Raise tax rates on ordinary income in the two highest tax brackets "
        "by 2 percentage points",
        "37c",
        "constructed",
    ),
    "38a": (
        38,
        "Impose a surtax of 2 percentage points on AGI above $20,000 for "
        "single filers and $40,000 for joint filers",
        "38a",
        "constructed",
    ),
    "38b": (
        38,
        "Impose a surtax of 2 percentage points on AGI above $100,000 for "
        "single filers and $200,000 for joint filers",
        "38b",
        "constructed",
    ),
    "38c": (
        38,
        "Impose a surtax of 2 percentage points on AGI above $300,000 for "
        "single filers and $600,000 for joint filers",
        "38c",
        "constructed",
    ),
    "39a": (39, "Eliminate head-of-household filing status", "39a", "constructed"),
    "39b": (
        39,
        "Limit head-of-household filing status to unmarried people with a "
        "qualifying child under age 17",
        None,
        "pe_gap",
    ),
    "40a": (40, "Eliminate itemized deductions", "40a", "constructed"),
    "40b": (
        40,
        "Eliminate itemized deductions and close the PTE SALT workaround",
        None,
        "pe_gap",
    ),
    "40c": (
        40,
        "Limit the tax benefit of itemized deductions to 22 percent of their "
        "total value",
        None,
        "pe_gap",
    ),
    "40d": (
        40,
        "Limit the tax benefit of itemized deductions to 22 percent of their "
        "total value and close the PTE SALT workaround",
        None,
        "pe_gap",
    ),
    "42a": (
        42,
        "Eliminate the AOTC and the Lifetime Learning Credit",
        "42a",
        "constructed",
    ),
    "42b": (
        42,
        "Phase out the deduction for student loan interest payments and "
        "eliminate the AOTC and the Lifetime Learning Credit",
        "42b",
        "constructed",
    ),
    "45": (
        45,
        "Increase the Tax Rates on Long-Term Capital Gains and Qualified Dividends",
        "45",
        "constructed",
    ),
    "48a": (
        48,
        "Impose a payroll tax of 2 percent on all earnings",
        "48a",
        "constructed",
    ),
    "48b": (
        48,
        "Impose a payroll tax of 2 percent on all compensation",
        None,
        "pe_gap",
    ),
    "49a": (
        49,
        "Do not provide additional benefits on earnings above the taxable maximum",
        "49a",
        "constructed",
    ),
    "49b": (
        49,
        "Provide benefits on all taxed earnings",
        "49a",
        "concept_mismatch",
    ),
}
REFORM_WORLDS = (
    "37a",
    "37b",
    "37c",
    "38a",
    "38b",
    "38c",
    "39a",
    "40a",
    "42a",
    "42b",
    "45",
    "48a",
    "49a",
    "16",
)
WORLDS = ("baseline", *REFORM_WORLDS)
PAYROLL_WORLDS = ("48a", "49a")
# (world, payroll variable) changes the assembly records but does not count
# (see assemble()).
STRAY_ALLOWED = {("39a", "additional_medicare_tax")}

# The spec, from the option pages (tests check these against the extract
# and the page text).
BRACKETS = {"37a": range(1, 8), "37b": range(4, 8), "37c": range(6, 8)}
RATE_INCREASE = 0.02
SURTAX_RATE = 0.02
SURTAX_THRESHOLDS = {  # (single, joint) in 2027
    "38a": (20_000, 40_000),
    "38b": (100_000, 200_000),
    "38c": (300_000, 600_000),
}
CG_RATES = {1: 0.02, 2: 0.17, 3: 0.22}
NEW_PAYROLL_RATE = 0.02
SLI_LIMIT, SLI_STEP = 2_500, 250
SLI_STATUSES = ("SINGLE", "JOINT", "HEAD_OF_HOUSEHOLD", "SURVIVING_SPOUSE")
CBO_SS_CAP_2027 = 192_300
MEAL_PROGRAMS = ("nslp", "sbp")
MEAL_GROUPS = ("CONTIGUOUS_US", "AK", "HI")

IRS = "gov.irs"
SURTAX = "gov.contrib.crfb.surtax"
HOH = "gov.contrib.congress.romney.family_security_act.remove_head_of_household"
ITEMIZED = "gov.irs.deductions.itemized_deductions"
IF_ITEMIZING = "gov.irs.deductions.deductions_if_itemizing"
AOTC = "gov.irs.credits.education.american_opportunity_credit.abolition"
LLC = "gov.irs.credits.education.lifetime_learning_credit.abolition"
SLI_CAP = "gov.irs.ald.student_loan_interest.cap"
SS_CAP = "gov.irs.payroll.social_security.cap"
MEDICARE_EMPLOYEE = "gov.irs.payroll.medicare.rate.employee"
SE_MEDICARE = "gov.irs.self_employment.rate.medicare"

# Current law the spec assumes, checked against the baseline read-backs
# before any row is written.
CURRENT_LAW = {
    **{
        f"{IRS}.income.bracket.rates.{n}": r
        for n, r in zip(range(1, 8), (0.10, 0.12, 0.22, 0.24, 0.32, 0.35, 0.37))
    },
    f"{IRS}.capital_gains.rates.1": 0.0,
    f"{IRS}.capital_gains.rates.2": 0.15,
    f"{IRS}.capital_gains.rates.3": 0.20,
    MEDICARE_EMPLOYEE: 0.0145,
    SE_MEDICARE: 0.029,
    "gov.irs.self_employment.rate.social_security": 0.124,
    "gov.irs.ald.misc.employer_share": 0.5,
    f"{SLI_CAP}.SINGLE": SLI_LIMIT,
    f"{SLI_CAP}.JOINT": SLI_LIMIT,
    f"{SLI_CAP}.HEAD_OF_HOUSEHOLD": SLI_LIMIT,
    f"{SLI_CAP}.SURVIVING_SPOUSE": SLI_LIMIT,
    f"{SLI_CAP}.SEPARATE": 0,
    AOTC: 0,
    LLC: 0,
    f"{SURTAX}.in_effect": 0,
    f"{SURTAX}.increased_base.in_effect": 0,
    HOH: 0,
    "gov.simulation.capital_gains_responses.elasticity": 0,
}
READBACK = (
    *CURRENT_LAW,
    *(
        f"{SURTAX}.rate.{s}[{b}].{f}"
        for s in ("single", "joint")
        for b in (1, 2)
        for f in ("threshold", "rate")
    ),
    SS_CAP,
    "gov.irs.uprating",
    "gov.usda.school_meals.school_days",
    *(
        f"gov.usda.school_meals.amount.{p}.{g}.PAID"
        for p in MEAL_PROGRAMS
        for g in MEAL_GROUPS
    ),
)
LIST_READBACK = (ITEMIZED, IF_ITEMIZING)
PAYROLL = (
    "employee_social_security_tax",
    "employee_medicare_tax",
    "employer_social_security_tax",
    "employer_medicare_tax",
    "self_employment_tax",
    "additional_medicare_tax",
)
TOTALS = (
    "income_tax",
    *PAYROLL,
    "self_employment_social_security_tax",
    "self_employment_medicare_tax",
    "self_employment_tax_ald",
    "taxable_self_employment_income",
    "payroll_tax_gross_wages",
    "refundable_ctc",
    "capital_gains_tax",
    "american_opportunity_credit",
    "lifetime_learning_credit",
    "student_loan_interest_ald",
    "tax_unit_itemizes",
)
# The placeholders annotations.json texts may use: the measured
# quantities _diagnostics() fills in, and the two values of the row.
ANNOTATION_FIELDS = (
    "pe_cap_2027",
    "hoh_units_2027",
    "itemizers_2027",
    "education_credits_2027",
    "se_ss_delta_2028",
    "se_ald_delta_2028",
    "rctc_delta_2028",
    "income_tax_49a_2028",
    "amt_39a_2028",
    "paid_children_2028",
    "k12_children_2028",
    "paid_reimbursement_2028",
    "net_subsidy_change_2028",
    "meals_blend_total",
    "ty2027_share",
    "cbo",
    "pe",
)
# The TPC family's staged us-6.2.1 CTC option 1 (CY2026), the
# reproduction check's target, and validate.py's tolerance.
REPRO_TARGET = -12_422_174_012.0
REPRO_TOL = 1e-3


# ---------------------------------------------------------------------------
# reforms
# ---------------------------------------------------------------------------


def _from_start(value, start: str = f"{START}-01-01") -> dict:
    return {f"{start}.{FAR_END}": value}


def _by_year(values: dict[int, object]) -> dict:
    """{period: value}: one-year windows, the last year held to FAR_END."""
    out = {}
    for y, v in values.items():
        end = FAR_END if y == YEARS[-1] else f"{y}-12-31"
        out[f"{y}-01-01.{end}"] = v
    return out


def surtax_schedule(uprating: dict[int, float]) -> dict[str, dict[int, tuple]]:
    """Each surtax alternative's (single, joint) thresholds by year: the 2027
    values, then indexed on gov.irs.uprating relative to 2027, unrounded."""
    return {
        world: {
            y: (
                single * uprating[y] / uprating[START],
                joint * uprating[y] / uprating[START],
            )
            for y in YEARS
        }
        for world, (single, joint) in SURTAX_THRESHOLDS.items()
    }


def sli_schedule() -> dict[int, int]:
    """The student loan interest limit, cut by $250 a year from 2027."""
    return {y: max(0, SLI_LIMIT - SLI_STEP * (y - (START - 1))) for y in YEARS}


def build_reform(
    world: str,
    uprating: dict[int, float] | None = None,
    itemizing: dict[int, list] | None = None,
) -> dict:
    """The world's reform dict, from the engine values it needs
    (``uprating`` for option 38, ``itemizing`` for option 40)."""
    if world in BRACKETS:
        return {
            f"{IRS}.income.bracket.rates.{n}": _from_start(
                round(CURRENT_LAW[f"{IRS}.income.bracket.rates.{n}"] + RATE_INCREASE, 4)
            )
            for n in BRACKETS[world]
        }
    if world in SURTAX_THRESHOLDS:
        sched = surtax_schedule(uprating)[world]
        out = {f"{SURTAX}.in_effect": _from_start(True)}
        for k, status in enumerate(("single", "joint")):
            out[f"{SURTAX}.rate.{status}[1].threshold"] = _by_year(
                {y: v[k] for y, v in sched.items()}
            )
            out[f"{SURTAX}.rate.{status}[1].rate"] = _from_start(SURTAX_RATE)
            out[f"{SURTAX}.rate.{status}[2].rate"] = _from_start(SURTAX_RATE)
        return out
    if world == "39a":
        return {HOH: _from_start(True)}
    if world == "40a":
        return {
            ITEMIZED: _from_start([]),
            IF_ITEMIZING: _by_year(
                {
                    y: [d for d in itemizing[y] if d != "wagering_losses_deduction"]
                    for y in YEARS
                }
            ),
        }
    if world in ("42a", "42b"):
        out = {AOTC: _from_start(True), LLC: _from_start(True)}
        if world == "42b":
            for status in SLI_STATUSES:
                out[f"{SLI_CAP}.{status}"] = _by_year(sli_schedule())
        return out
    if world == "45":
        return {
            f"{IRS}.capital_gains.rates.{n}": _from_start(r)
            for n, r in CG_RATES.items()
        }
    if world == "48a":
        return {
            MEDICARE_EMPLOYEE: _from_start(
                round(CURRENT_LAW[MEDICARE_EMPLOYEE] + NEW_PAYROLL_RATE, 6)
            ),
            SE_MEDICARE: _from_start(
                round(CURRENT_LAW[SE_MEDICARE] + NEW_PAYROLL_RATE, 6)
            ),
        }
    if world == "49a":
        return {SS_CAP: _from_start(math.inf)}
    if world == "16":
        return {
            f"gov.usda.school_meals.amount.{p}.{g}.PAID": _from_start(0, MEALS_START)
            for p in MEAL_PROGRAMS
            for g in MEAL_GROUPS
        }
    raise ValueError(f"unknown world {world!r}")


def _engine_values(path: str) -> dict[int, object]:
    """A current-law parameter's value at 1 January of each year, read from
    the engine in the simulation process."""
    from policyengine_core.parameters import get_parameter
    from policyengine_us.system import system

    node = get_parameter(system.parameters, path)
    return {y: node(f"{y}-01-01") for y in YEARS}


def reform(world: str) -> dict:
    """``build_reform`` with the engine's current-law values (simulation
    process only)."""
    uprating = itemizing = None
    if world in SURTAX_THRESHOLDS:
        uprating = {y: float(v) for y, v in _engine_values("gov.irs.uprating").items()}
    if world == "40a":
        itemizing = {y: list(v) for y, v in _engine_values(IF_ITEMIZING).items()}
    return build_reform(world, uprating, itemizing)


# ---------------------------------------------------------------------------
# measures (simulation process)
# ---------------------------------------------------------------------------


def measures(sim, year: int, extras: tuple = ()) -> dict:
    """Totals for one calendar year in one world, the parameter read-backs,
    and the surtax ("surtax") or school-meal ("meals") measures."""
    from policyengine_core.parameters import get_parameter

    y = year
    out = {}
    params = sim.tax_benefit_system.parameters
    for path in READBACK:
        out[f"param|{path}"] = float(get_parameter(params, path)(f"{y}-01-01"))
    for path in LIST_READBACK:
        value = list(get_parameter(params, path)(f"{y}-01-01"))
        out[f"len|{path}"] = len(value)
        out[f"wagering|{path}"] = float("wagering_losses_deduction" in value)
    for variable in TOTALS:
        out[variable] = sim.calculate(variable, y).sum()
    status = sim.calculate("filing_status", y)
    out["head_of_household_units"] = status[
        status.values == "HEAD_OF_HOUSEHOLD"
    ].weights.sum()
    out["tax_units"] = status.weights.sum()
    if "surtax" in extras:
        surtax = sim.calculate("agi_surtax", y)
        out["agi_surtax"] = surtax.sum()
        out["agi_surtax_units"] = surtax[surtax.values > 0].weights.sum()
    if "meals" in extras:
        days = float(
            get_parameter(params, "gov.usda.school_meals.school_days")(f"{y}-01-01")
        )
        daily = sim.calculate("school_meal_daily_subsidy", y)
        kids = sim.calculate("is_in_k12_school", y, map_to="spm_unit")
        tier = sim.calculate("school_meal_tier", y).values
        gross = daily * kids * days
        out["meals_gross_reimbursement"] = gross.sum()
        out["meals_net_subsidy"] = sim.calculate("school_meal_net_subsidy", y).sum()
        out["meals_k12_children"] = kids.sum()
        for t in ("FREE", "REDUCED", "PAID"):
            mask = tier == t
            out[f"meals_k12_children|{t}"] = kids[mask].sum()
            out[f"meals_gross_reimbursement|{t}"] = gross[mask].sum()
    return out


# ---------------------------------------------------------------------------
# jobs
# ---------------------------------------------------------------------------


def _extras(world: str) -> list[str]:
    if world in SURTAX_THRESHOLDS:
        return ["surtax"]
    if world in ("baseline", "16"):
        return ["meals"]
    return []


def jobs() -> list[dict]:
    """152 jobs, each one fresh simulation (see the module docstring)."""
    from tpc_t25_0209_t26_0029 import _ctc_reform

    out = []
    for world in WORLDS:
        for y in YEARS:
            job = {
                "key": f"{world}@{y}",
                "label": f"cbo options {world} CY{y}",
                "measure": f"{STEM}:measures",
                "measure_args": {"year": y, "extras": _extras(world)},
            }
            if world != "baseline":
                job["reform_builder"] = f"{STEM}:reform"
                job["reform_builder_args"] = {"world": world}
            out.append(job)
    repro = {"measure": "tpc_t25_0209_t26_0029:measures", "measure_args": {}}
    out.append({"key": "repro_tpc_baseline@2026", "label": "repro tpc CY2026", **repro})
    out.append(
        {
            "key": "repro_tpc_ctc1@2026",
            "label": "repro tpc ctc option 1 CY2026",
            "reform": _ctc_reform(1),
            **repro,
        }
    )
    return out


# ---------------------------------------------------------------------------
# assembly (parent side, standard library only)
# ---------------------------------------------------------------------------


def fiscal_years(ty: dict[int, float]) -> dict[int, float]:
    """FY t = 0.25 x TY(t-1) + 0.75 x TY t, with the year before the first
    tax year at zero (the options start on 1 January 2027)."""
    return {y: 0.25 * ty.get(y - 1, 0.0) + 0.75 * ty[y] for y in YEARS}


def window_total(fy: dict[int, float], window: str) -> float:
    a, b = WINDOWS[window]
    return sum(fy[y] for y in range(a, b + 1))


def _annotations() -> list[dict]:
    spec = json.loads((SOURCE_DIR / "annotations.json").read_text())
    for a in spec["annotations"]:
        if not a.get("basis"):
            raise ValueError(f"annotation {a['id']} has no basis")
    return spec["annotations"]


def _applies(a: dict, key: str, window: bool) -> bool:
    if a["alternatives"] != "all" and key not in a["alternatives"]:
        return False
    if a.get("statuses") and ALTERNATIVES[key][3] not in a["statuses"]:
        return False
    cells = a.get("cells", "all")
    return cells == "all" or (cells == "window") == window


def _billions(x: float) -> str:
    """Dollars for annotation text: billions, or millions below $1
    billion so a small measured effect does not print as $0.0 billion."""
    sign = "-" if x < 0 else ""
    if abs(x) < 1e9:
        return f"{sign}${abs(x) / 1e6:,.1f} million"
    return f"{sign}${abs(x) / 1e9:,.1f} billion"


def _millions(x: float) -> str:
    return f"{x / 1e6:,.1f} million"


def _sanitize(x):
    """JSON-strict copy: infinities become the string 'inf'."""
    if isinstance(x, float) and math.isinf(x):
        return "inf" if x > 0 else "-inf"
    if isinstance(x, dict):
        return {k: _sanitize(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_sanitize(v) for v in x]
    return x


def _check_current_law(results: dict) -> dict:
    """The spec's current law against the baseline read-backs of every year.
    A mismatch stops the run."""
    checked = {}
    for y in YEARS:
        got = results[f"baseline@{y}"]["values"]
        for path, value in CURRENT_LAW.items():
            engine = got[f"param|{path}"]
            if abs(engine - float(value)) > 1e-9:
                raise RuntimeError(
                    f"current law {path} at {y} = {engine}, spec {value}"
                )
            checked[f"{path}@{y}"] = engine
        if got[f"wagering|{IF_ITEMIZING}"] != 1.0:
            raise RuntimeError(f"wagering losses not itemizing-only at {y}")
    return checked


def _check_applied(results: dict, uprating: dict[int, float]) -> dict:
    """Every world's read-backs carry its reform in every year, and the
    measured footprints are the ones the reform must leave."""

    def got(world, y, key):
        return results[f"{world}@{y}"]["values"][key]

    surtax = surtax_schedule(uprating)
    sli = sli_schedule()
    checks = {}
    for y in YEARS:
        for world, ns in BRACKETS.items():
            for n in range(1, 8):
                path = f"{IRS}.income.bracket.rates.{n}"
                want = CURRENT_LAW[path] + (RATE_INCREASE if n in ns else 0)
                if abs(got(world, y, f"param|{path}") - want) > 1e-9:
                    raise RuntimeError(f"{world}@{y}: {path}")
        for world, sched in surtax.items():
            if got(world, y, f"param|{SURTAX}.in_effect") != 1.0:
                raise RuntimeError(f"{world}@{y}: surtax not in effect")
            for k, status in enumerate(("single", "joint")):
                t = got(world, y, f"param|{SURTAX}.rate.{status}[1].threshold")
                if abs(t - sched[y][k]) > 1e-6:
                    raise RuntimeError(f"{world}@{y}: {status} threshold {t}")
                for b in (1, 2):
                    r = got(world, y, f"param|{SURTAX}.rate.{status}[{b}].rate")
                    if abs(r - SURTAX_RATE) > 1e-12:
                        raise RuntimeError(f"{world}@{y}: {status}[{b}] rate {r}")
            if got(world, y, "agi_surtax") <= 0:
                raise RuntimeError(f"{world}@{y}: no surtax collected")
        if got("39a", y, "head_of_household_units") != 0:
            raise RuntimeError(f"39a@{y}: head-of-household units remain")
        if (
            got("40a", y, "tax_unit_itemizes") != 0
            or got("40a", y, f"len|{ITEMIZED}") != 0
        ):
            raise RuntimeError(f"40a@{y}: itemizers remain")
        if got("40a", y, f"wagering|{IF_ITEMIZING}") != 0:
            raise RuntimeError(f"40a@{y}: wagering losses still deductible")
        for world in ("42a", "42b"):
            if got(world, y, "american_opportunity_credit") or got(
                world, y, "lifetime_learning_credit"
            ):
                raise RuntimeError(f"{world}@{y}: education credits remain")
        for status in SLI_STATUSES:
            if got("42b", y, f"param|{SLI_CAP}.{status}") != sli[y]:
                raise RuntimeError(f"42b@{y}: student loan interest cap")
        for n, r in CG_RATES.items():
            if abs(got("45", y, f"param|{IRS}.capital_gains.rates.{n}") - r) > 1e-12:
                raise RuntimeError(f"45@{y}: capital gains rate {n}")
        if abs(got("48a", y, f"param|{MEDICARE_EMPLOYEE}") - 0.0345) > 1e-12:
            raise RuntimeError(f"48a@{y}: employee Medicare rate")
        if abs(got("48a", y, f"param|{SE_MEDICARE}") - 0.049) > 1e-12:
            raise RuntimeError(f"48a@{y}: self-employment Medicare rate")
        if not math.isinf(got("49a", y, f"param|{SS_CAP}")):
            raise RuntimeError(f"49a@{y}: taxable maximum not removed")
        paid = [
            got("16", y, f"param|gov.usda.school_meals.amount.{p}.{g}.PAID")
            for p in MEAL_PROGRAMS
            for g in MEAL_GROUPS
        ]
        base = [
            got("baseline", y, f"param|gov.usda.school_meals.amount.{p}.{g}.PAID")
            for p in MEAL_PROGRAMS
            for g in MEAL_GROUPS
        ]
        if y == START and paid != base:
            raise RuntimeError("16@2027: paid rates changed before July 2027")
        if y > START and any(paid):
            raise RuntimeError(f"16@{y}: paid rates not zero")
        if y > START and got("16", y, "meals_gross_reimbursement|PAID") != 0:
            raise RuntimeError(f"16@{y}: paid reimbursements remain")
    checks["surtax_thresholds"] = {
        w: {y: list(v) for y, v in s.items()} for w, s in surtax.items()
    }
    checks["student_loan_interest_cap"] = sli
    return checks


def assemble(results: dict[str, dict]) -> tuple[list[dict], dict]:
    """Rows in the campaign JSONL schema and the run log, from job results
    keyed as jobs() keys them."""
    missing = sorted({j["key"] for j in jobs()} - set(results))
    if missing:
        raise RuntimeError(f"jobs missing from results: {missing}")
    prov = provenance(list(results.values()))
    current_law = _check_current_law(results)

    def v(world: str, y: int, key: str) -> float:
        return results[f"{world}@{y}"]["values"][key]

    uprating = {y: v("baseline", y, "param|gov.irs.uprating") for y in YEARS}
    applied = _check_applied(results, uprating)

    repro = (
        results["repro_tpc_ctc1@2026"]["values"]["income_tax_2026"]
        - results["repro_tpc_baseline@2026"]["values"]["income_tax_2026"]
    )
    repro_rel = (repro - REPRO_TARGET) / REPRO_TARGET
    if abs(repro_rel) > REPRO_TOL:
        raise RuntimeError(
            f"TPC CTC option 1 reproduces at {repro:,.0f}, staged {REPRO_TARGET:,.0f}"
        )

    def delta(world, y, key):
        return v(world, y, key) - v("baseline", y, key)

    revenue_ty, payroll_ty = {}, {}
    for w in REFORM_WORLDS:
        if w == "16":
            continue
        payroll_ty[w] = {y: sum(delta(w, y, k) for k in PAYROLL) for y in YEARS}
        revenue_ty[w] = {
            y: delta(w, y, "income_tax")
            + (payroll_ty[w][y] if w in PAYROLL_WORLDS else 0.0)
            for y in YEARS
        }
    # Payroll taxes must not move in an income-tax-only world, with one
    # known exception: remove_head_of_household only neutralizes
    # head_of_household_eligible, so filing_status sends filers separated
    # under section 7703(b) down its is_separated branch to SEPARATE, whose
    # Additional Medicare Tax exclusion is $125,000, not $200,000; under
    # 7703(b) they are not considered married and should file as single
    # (policyengine-us#12245). That change is recorded (diagnostics,
    # annotation construction-39a), not counted.
    stray = {
        (w, k): max(abs(delta(w, y, k)) for y in YEARS)
        for w in payroll_ty
        if w not in PAYROLL_WORLDS
        for k in PAYROLL
        if (w, k) not in STRAY_ALLOWED
    }
    moved = {key: x for key, x in stray.items() if x > 1.0}
    if moved:
        raise RuntimeError(f"payroll taxes moved in an income-tax-only world: {moved}")
    deficit_fy = {
        w: {y: -x for y, x in fiscal_years(ty).items()} for w, ty in revenue_ty.items()
    }
    meals_ty = {y: delta("16", y, "meals_gross_reimbursement") for y in YEARS}
    outlays_fy = dict(meals_ty)  # FY t <- PE year t (school-year mapping)
    meals_blend = fiscal_years(meals_ty)
    pe_fy = {**deficit_fy, "16": outlays_fy}

    diag = _diagnostics(results, revenue_ty, meals_ty, meals_blend)
    construction = _constructions(results, uprating)
    notes = _annotations()

    externals = json.loads(EXTRACT.read_text())
    by_cell = {(e["option"], e["alternative"], e["period"]): e for e in externals}
    computed_at = max(
        (r["finished_at"] for r in results.values() if r.get("finished_at")),
        default=now_utc(),
    )
    rows = []
    for key, (option, label, world, status) in ALTERNATIVES.items():
        periods = [*map(str, YEARS), *WINDOWS]
        for period in periods:
            ext = by_cell[(option, label, period)]
            window = period in WINDOWS
            row_label = ext["row"]
            if world is None:
                value = None
            else:
                fy = pe_fy[world]
                x = window_total(fy, period) if window else fy[int(period)]
                value = float(round(x))
            fields = dict(diag["fields"], cbo=f"{ext['value_verbatim']} billion")
            if value is not None:
                fields["pe"] = _billions(value)
            anns = [
                a["text"].format(**fields) for a in notes if _applies(a, key, window)
            ]
            cond = {
                "geography": "US",
                "budget_option": str(option),
                "budget_row": row_label,
                "sign_convention": SIGN_CONVENTION[row_label],
                "scoring": "conventional",
                "data_vintage": DATA_VINTAGE,
            }
            if window:
                cond["window_kind"] = "total"
            cond["alternative"] = label
            if world is None:
                text = f"not computed ({status}) — see the annotation for the gap"
            else:
                measure = (
                    "reform_delta: gross federal school-meal reimbursement (school_meal_daily_subsidy x K-12 children x school_days), FY t <- PE year t"
                    if world == "16"
                    else "-1 x reform_delta: income_tax"
                    + (
                        " + payroll taxes (employee and employer OASDI and HI, self-employment, Additional Medicare)"
                        if world in PAYROLL_WORLDS
                        else ""
                    )
                    + ", FY t = 0.25 x TY(t-1) + 0.75 x TY t, TY2026 = 0"
                )
                span = (
                    f"FY{period[:4]}-FY{period[-4:]} summed"
                    if window
                    else f"FY{period}"
                )
                text = f"{measure}; {span} — {construction[world]}"
                if status == "concept_mismatch":
                    text = f"alternative 1's value (no benefit-side outlays): {text}"
            rows.append(
                {
                    "engine_version": prov["engine_version"],
                    "data_bundle": prov["data_bundle"],
                    "pe_value": value,
                    "status": status,
                    "pe_construction": text,
                    "computed_at": computed_at,
                    "run_id": RUN_ID,
                    "annotations": anns,
                    "external_claim_match": {
                        "source": "cbo",
                        "metric": METRIC[row_label],
                        "period": int(period[-4:]),
                        "conditions": cond,
                    },
                }
            )
    meta = {
        "family": STEM,
        "provenance": prov,
        "run_id": RUN_ID,
        "current_law_check": current_law,
        "applied_check": applied,
        "reproduction_check": {
            "family": "tpc_t25_0209_t26_0029",
            "row": "CTC option 1, CY2026",
            "staged_us_6_2_1": REPRO_TARGET,
            "this_environment": repro,
            "rel_diff": repro_rel,
        },
        "fiscal_year_rule": "FY t = 0.25 x TY(t-1) + 0.75 x TY t, TY2026 = 0 (revenue options); FY t <- PE year t (option 16)",
        "uprating": uprating,
        "revenue_change_ty": revenue_ty,
        "payroll_change_ty": payroll_ty,
        "pe_fiscal_year": pe_fy,
        "pe_windows": {
            w: {k: window_total(fy, k) for k in WINDOWS} for w, fy in pe_fy.items()
        },
        "meals_outlay_change_pe_year": meals_ty,
        "meals_outlay_change_blended_fy": meals_blend,
        "diagnostics": diag["log"],
        "jobs": [_sanitize(r) for r in results.values()],
        "rows": [
            {
                "pe_value": r["pe_value"],
                "status": r["status"],
                "match": r["external_claim_match"],
            }
            for r in rows
        ],
    }
    return rows, meta


def _diagnostics(
    results: dict, revenue_ty: dict, meals_ty: dict, meals_blend: dict
) -> dict:
    """Measured quantities the annotations quote, and the run-log record."""

    def v(world, y, key):
        return results[f"{world}@{y}"]["values"][key]

    def d(world, y, key):
        return v(world, y, key) - v("baseline", y, key)

    y0, ym = START, START + 1
    cap = v("baseline", y0, f"param|{SS_CAP}")
    log_ = {
        "ss_cap_2027": {
            "policyengine": cap,
            "cbo_text": CBO_SS_CAP_2027,
            "rel_diff": (cap - CBO_SS_CAP_2027) / CBO_SS_CAP_2027,
        },
        "head_of_household_units": {
            y: v("baseline", y, "head_of_household_units") for y in YEARS
        },
        "itemizers": {y: v("baseline", y, "tax_unit_itemizes") for y in YEARS},
        "education_credits": {
            y: v("baseline", y, "american_opportunity_credit")
            + v("baseline", y, "lifetime_learning_credit")
            for y in YEARS
        },
        "student_loan_interest_ald": {
            y: d("42b", y, "student_loan_interest_ald") for y in YEARS
        },
        "agi_surtax_units": {
            w: {y: v(w, y, "agi_surtax_units") for y in YEARS}
            for w in SURTAX_THRESHOLDS
        },
        "se_side_effects_48a": {
            y: {
                "self_employment_social_security_tax": d(
                    "48a", y, "self_employment_social_security_tax"
                ),
                "self_employment_tax_ald": d("48a", y, "self_employment_tax_ald"),
                "taxable_self_employment_income": d(
                    "48a", y, "taxable_self_employment_income"
                ),
                "refundable_ctc": d("48a", y, "refundable_ctc"),
                "employee_medicare_tax": d("48a", y, "employee_medicare_tax"),
                "self_employment_medicare_tax": d(
                    "48a", y, "self_employment_medicare_tax"
                ),
                "income_tax": d("48a", y, "income_tax"),
            }
            for y in YEARS
        },
        "income_tax_49a": {y: d("49a", y, "income_tax") for y in YEARS},
        "additional_medicare_tax_39a": {
            y: d("39a", y, "additional_medicare_tax") for y in YEARS
        },
        "meals": {
            y: {
                f"{w}|{k}": v(w, y, k)
                for w in ("baseline", "16")
                for k in (
                    "meals_gross_reimbursement",
                    "meals_net_subsidy",
                    "meals_k12_children",
                    *(f"meals_k12_children|{t}" for t in ("FREE", "REDUCED", "PAID")),
                    *(
                        f"meals_gross_reimbursement|{t}"
                        for t in ("FREE", "REDUCED", "PAID")
                    ),
                )
            }
            | {"net_subsidy_change": d("16", y, "meals_net_subsidy")}
            for y in YEARS
        },
    }
    se = log_["se_side_effects_48a"][ym]
    fields = {
        "pe_cap_2027": f"${cap:,.0f}",
        "hoh_units_2027": _millions(log_["head_of_household_units"][y0]),
        "itemizers_2027": _millions(log_["itemizers"][y0]),
        "education_credits_2027": _billions(log_["education_credits"][y0]),
        "se_ss_delta_2028": _billions(se["self_employment_social_security_tax"]),
        "se_ald_delta_2028": _billions(se["self_employment_tax_ald"]),
        "rctc_delta_2028": _billions(se["refundable_ctc"]),
        "income_tax_49a_2028": _billions(log_["income_tax_49a"][ym]),
        "amt_39a_2028": _billions(log_["additional_medicare_tax_39a"][ym]),
        "paid_children_2028": _millions(v("baseline", ym, "meals_k12_children|PAID")),
        "k12_children_2028": _millions(v("baseline", ym, "meals_k12_children")),
        "paid_reimbursement_2028": _billions(
            v("baseline", ym, "meals_gross_reimbursement|PAID")
        ),
        "net_subsidy_change_2028": _billions(log_["meals"][ym]["net_subsidy_change"]),
        "meals_blend_total": _billions(sum(meals_blend.values())),
        "ty2027_share": f"{100 * 0.75:.0f}",
    }
    if set(fields) | {"cbo", "pe"} != set(ANNOTATION_FIELDS):
        raise RuntimeError("annotation fields drifted from ANNOTATION_FIELDS")
    return {"log": log_, "fields": fields}


def _constructions(results: dict, uprating: dict[int, float]) -> dict[str, str]:
    """Each world's construction text, with the values the run applied."""

    def applied(world: str, y: int, path: str) -> float:
        return results[f"{world}@{y}"]["values"][f"param|{path}"]

    def money(x: float) -> str:
        return f"{x:,.0f}"

    last = YEARS[-1]
    out = {}
    for world, ns in BRACKETS.items():
        rates = ", ".join(
            f"{CURRENT_LAW[f'{IRS}.income.bracket.rates.{n}']:.2f} -> {applied(world, START, f'{IRS}.income.bracket.rates.{n}'):.2f}"
            for n in ns
        )
        out[world] = (
            f"{IRS}.income.bracket.rates.{ns[0]}-{ns[-1]} +0.02 ({rates}) from 2027"
        )
    for world, (single, joint) in SURTAX_THRESHOLDS.items():
        out[world] = (
            f"{SURTAX}.in_effect true (contributed AGI surtax); rate.single and rate.joint "
            f"brackets 1 and 2 at 0.02 with bracket 1 from {money(single)} single and "
            f"{money(joint)} joint in 2027, indexed on gov.irs.uprating from 2028 "
            f"({money(applied(world, last, f'{SURTAX}.rate.single[1].threshold'))} / "
            f"{money(applied(world, last, f'{SURTAX}.rate.joint[1].threshold'))} in {last}); "
            "increased_base off; head of household, separate and surviving spouse "
            "use the single schedule"
        )
    out["39a"] = f"{HOH} true from 2027 (head_of_household_eligible neutralized)"
    out["40a"] = (
        f"{ITEMIZED} -> [] and wagering_losses_deduction removed from {IF_ITEMIZING} "
        "from 2027; the non-itemizer charitable deduction kept"
    )
    out["42a"] = f"{AOTC} and {LLC} true from 2027"
    sli = sli_schedule()
    out["42b"] = (
        f"{out['42a']}; {SLI_CAP} (single, joint, head of household, surviving "
        f"spouse) {money(SLI_LIMIT)} -> {money(sli[START])} in 2027, falling "
        f"{money(SLI_STEP)} a year to {money(sli[last])} in {last}"
    )
    out["45"] = (
        f"{IRS}.capital_gains.rates.1/2/3 0 / 0.15 / 0.20 -> 0.02 / 0.17 / 0.22 from 2027"
    )
    out["48a"] = (
        f"{MEDICARE_EMPLOYEE} 0.0145 -> 0.0345 and {SE_MEDICARE} 0.029 -> 0.049 from "
        "2027 (a 2 percent uncapped tax on employees' wages and the self-employed's "
        "taxable self-employment income)"
    )
    out["49a"] = (
        f"{SS_CAP} -> infinity from 2027 (2027 current law {money(applied('baseline', START, SS_CAP))})"
    )
    out["16"] = (
        "gov.usda.school_meals.amount.nslp and .sbp PAID (contiguous US, AK, HI) -> 0 "
        f"from {MEALS_START}, first read in PE year 2028"
    )
    return out


def write(rows: list[dict], meta: dict) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{STEM}.jsonl"
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    runs = HERE / "runs"
    runs.mkdir(exist_ok=True)
    tag = meta["provenance"]["bundle_id"] or "unknown"
    (runs / f"{STEM}__{tag}.json").write_text(
        json.dumps(_sanitize(meta), indent=1, allow_nan=False) + "\n"
    )
    return out


def summary(meta: dict) -> None:
    for w, totals in meta["pe_windows"].items():
        log(f"{w}: 2027-2036 {totals['2027-2036'] / 1e9:,.1f}B")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument(
        "--results",
        type=Path,
        required=True,
        help="job results saved by pipeline/campaign_us/modal_run.py",
    )
    ap.add_argument("--modal-call", help="the Modal call id that ran the jobs")
    ap.add_argument("--modal-tag", help="the run tag on the Modal Volume")
    args = ap.parse_args()
    results = json.loads(args.results.read_text())
    rows, meta = assemble(results)
    if args.modal_call or args.modal_tag:
        meta["modal"] = {
            "app": "scorecard-campaign-us",
            "call": args.modal_call,
            "tag": args.modal_tag,
        }
    out = write(rows, meta)
    summary(meta)
    log(f"wrote {len(rows)} rows to {out}")


if __name__ == "__main__":
    main()

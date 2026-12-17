"""Family ``jct_tax_expenditures`` (149 rows, run_id
campaign-20261210-jct-tax-expenditures).

Joint Committee on Taxation, "Estimates of Federal Tax Expenditures for
Fiscal Years 2026-2030" (JCX-56-26, 8 December 2026;
sources/jct-tax-expenditures-2026/): Table 1's estimates for 25 individual
income tax lines, fiscal years 2026-2030 and the printed 2026-30 total,
staged by that source's adapter (data/externals/
jct-tax-expenditures-2026.json) and ingested by scorecard_db/ingest_jct.py.

PE counterpart of a line in tax year y: the weighted sum of federal
income tax net of every refundable credit, the premium tax credit included,
with the provision neutralized, minus the same sum under current law
(enacted P.L. 119-21), one fresh simulation per world and year. PE-US's
``income_tax`` leaves the premium tax credit out (gov.irs.credits.refundable
carries none, by its own comment), so the measure in every world is
``income_tax_excluding_ptc`` (``LIABILITY``), which the engine defines as
income_tax minus assigned_aca_ptc (the credit at modeled take-up): a repeal
that raises AGI also changes the credit, and JCT's estimates include
refundable portions (Table 1 footnote [2]). The value is the liability
redetermined without the provision minus present-law liability, so a
provision that lowers tax has a positive value (revenue forgone), with
behavior unchanged (JCX-56-26 printed page 13) and each provision alone with
every other tax expenditure in the Code (page 14). Both sides are static.

Fiscal years. JCT reports liabilities by fiscal year, without the timing of
receipts (page 15), and does not publish how it splits a tax year across
fiscal years. PE assumes FY_t = 0.25 x TY_(t-1) + 0.75 x TY_t, which is
consistent with JCT's FY2029 cells for the four OBBBA deductions: they end
after TY2028 and run 0.25-0.26 of FY2028 (sources/
jct-tax-expenditures-2026/NOTES.md, "Fiscal years"). FY2026-2030 needs
TY2025-2030. The 2026-30 row is the sum of the five unrounded fiscal years.

Worlds. Every change holds from 2025-01-01 to ``common.FAR_END``.
``gov.abolitions.<v>`` is policyengine-core's neutralization switch: with it
true, ``Simulation.calculate`` returns the variable's default (zero) for
every period, wherever the variable is computed (policyengine-core 3.32.10,
simulations/simulation.py). policyengine-us 2.2.1's CountryTaxBenefitSystem
adds the switches before it applies a reform, so a dict reform can set them.
A switch exists only for a variable with a formula (or adds/subtracts) and a
bool, float or int value type; an input variable is zeroed with the job's
``inputs`` instead. Where microcosm's US_JCT_TAX_EXPENDITURE_REFORMS
(microcosm-build us_runtime/fiscal_targets.py) defines a line, the world
neutralizes the same variable:

* ``salt``: salt_deduction (microcosm)
* ``mortgage``: deductible_mortgage_interest (microcosm)
* ``charitable``: charitable_deduction (microcosm) and
  charitable_deduction_for_non_itemizers, the TY2026+ non-itemizer
  deduction microcosm's CY2024 definition predates, switched off together.
  This one joint repeal is compared with the sum of JCT's three charitable
  lines (an adapter-derived claim); the three lines themselves are
  ``pe_gap`` (neither PE deduction splits by the donee's purpose). So 22 of
  the 25 lines have a world of their own and the charitable three share one.
* ``medical``: medical_expense_deduction (microcosm)
* ``qbid``: qualified_business_income_deduction (microcosm)
* ``sehi``: self_employed_health_insurance_ald (microcosm)
* ``hsa``: health_savings_account_ald (microcosm), an input variable with
  no formula: set to 0 for the year before any calculation
* ``student_loan``: student_loan_interest_ald (microcosm)
* ``keogh``: self_employed_pension_contribution_ald (microcosm)
* ``trad_ira``: traditional_ira_contributions (microcosm), which is both
  the IRA deduction (gov.irs.ald.deductions) and part of the saver's credit
  base, so the world also loses some saver's credit (measured, annotated)
* ``cdcc``: cdcc (microcosm)
* ``tips``, ``overtime``, ``vehicle``, ``seniors``: tip_income_deduction,
  overtime_income_deduction, auto_loan_interest_deduction,
  additional_senior_deduction
* ``ctc``: ctc (with the credit for other dependents; refundable_ctc and
  non_refundable_ctc both derive from it)
* ``eitc``: eitc
* ``ptc``: aca_ptc. The measure (above) moves by the credit removed plus
  any income_tax change
* ``ss``: gov.irs.social_security.taxability.threshold.{base,adjusted_base}
  .main.<status> and .separate_cohabitating -> -1e12, and
  rate.additional.benefit_cap 0.85 -> 1, so every benefit counted in
  tax_unit_social_security_for_taxability (OASDI and tier 1 railroad
  retirement) is taxable; the run checks that taxable is within one part
  per million of gross
* ``addl_std``: additional_standard_deduction
* ``tuition``: american_opportunity_credit and lifetime_learning_credit
  (the refundable and non-refundable AOC both derive from the first)
* ``savers``: savers_credit
* ``reduced_rates``: has_qdiv_or_ltcg, capital_gains_excluded_from_
  taxable_income, capital_gains_tax and amt_part_iii_required, so qualified
  dividends and long-term gains are taxed at the ordinary rates in regular
  tax and in the AMT, with realizations unchanged

Checks before any row is written (each failure stops the run): the
results hold every job of ``jobs()`` and no other, each under its own key
with the label, reform and inputs ``jobs()`` gives it and a finish time;
every job carries the same bundle record; the baseline jobs' engine
metadata agree wherever a variable is recorded twice; the baseline's
CY2026 and CY2027 income_tax reproduce the totals the TPC and Tax
Foundation families logged on us-6.2.1 to within a dollar; every
neutralized variable sums to zero in its world in every year (has_qdiv_or_
ltcg and amt_part_iii_required count zero); taxable Social Security is
within one part per million of gross in ``ss`` in every year; and PE
current law ends the four OBBBA deductions after TY2028 as JCT does (both
deduction lists carry them 2025-2028 and drop them from 2029, read back
from the engine). The SALT cap and the credit-list memberships are read
back and logged (``current_law``) but not checked against a value.

Jobs: 24 worlds (current law and 23 neutralizations) x TY2025-2030 = 144,
each one fresh simulation, on Modal (pipeline/campaign_us/modal_run.py),
never locally:

    caffeinate -i -s modal run --detach pipeline/campaign_us/modal_run.py \\
        --family jct_tax_expenditures

which writes sources/campaign-20261210/us/jct_tax_expenditures.jsonl and
the run log pipeline/campaign_us/runs/jct_tax_expenditures__<bundle_id>.json
(tax-year deltas, fiscal years, toggle and current-law checks, engine
metadata of the variables used). From a saved results file:

    python3 pipeline/campaign_us/jct_tax_expenditures.py --results FILE \\
        [--modal-call <id> --modal-tag <tag>]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from common import FAR_END, REPO, log, provenance

STEM = "jct_tax_expenditures"
RUN_ID = "campaign-20261210-jct-tax-expenditures"
OUT_DIR = REPO / "sources" / "campaign-20261210" / "us"
SOURCE_DIR = REPO / "sources" / "jct-tax-expenditures-2026"
EXTERNALS = REPO / "data" / "externals" / "jct-tax-expenditures-2026.json"
RV_REGISTRY = (
    REPO
    / "sources"
    / "populace-reform-validation"
    / "raw"
    / "populace-us-2024-spm-20260915.json"
)
TAX_YEARS = tuple(range(2025, 2031))
FISCAL_YEARS = tuple(range(2026, 2031))
START = TAX_YEARS[0]
PRIOR_SHARE = 0.25  # FY_t = PRIOR_SHARE x TY_(t-1) + (1 - PRIOR_SHARE) x TY_t
STATUSES = ("SINGLE", "JOINT", "SEPARATE", "HEAD_OF_HOUSEHOLD", "SURVIVING_SPOUSE")
SS = "gov.irs.social_security.taxability"
SS_PARAMS = {
    **{f"{SS}.threshold.base.main.{s}": -1e12 for s in STATUSES},
    **{f"{SS}.threshold.adjusted_base.main.{s}": -1e12 for s in STATUSES},
    f"{SS}.threshold.base.separate_cohabitating": -1e12,
    f"{SS}.threshold.adjusted_base.separate_cohabitating": -1e12,
    f"{SS}.rate.additional.benefit_cap": 1.0,
}
OBBBA_VARS = (
    "tip_income_deduction",
    "overtime_income_deduction",
    "auto_loan_interest_deduction",
    "additional_senior_deduction",
)
OBBBA_LAST_YEAR = 2028
DEDUCTION_LISTS = (
    "gov.irs.deductions.deductions_if_itemizing",
    "gov.irs.deductions.deductions_if_not_itemizing",
)
CREDIT_LISTS = {
    "gov.irs.credits.refundable": (
        "eitc",
        "refundable_ctc",
        "refundable_american_opportunity_credit",
        "cdcc",
    ),
    "gov.irs.credits.non_refundable": (
        "cdcc",
        "non_refundable_ctc",
        "savers_credit",
        "lifetime_learning_credit",
    ),
}
SALT_CAP = "gov.irs.deductions.itemized.salt_and_real_estate.cap"
# The measure in every world: federal income tax net of every refundable
# credit, the premium tax credit included (module docstring).
LIABILITY = "income_tax_excluding_ptc"

# world -> how the provision is removed. "abolish": gov.abolitions switches;
# "zero": input variables set to 0; "params": parameter values.
WORLDS = {
    "salt": {"abolish": ("salt_deduction",)},
    "mortgage": {"abolish": ("deductible_mortgage_interest",)},
    "charitable": {
        "abolish": ("charitable_deduction", "charitable_deduction_for_non_itemizers")
    },
    "medical": {"abolish": ("medical_expense_deduction",)},
    "qbid": {"abolish": ("qualified_business_income_deduction",)},
    "sehi": {"abolish": ("self_employed_health_insurance_ald",)},
    "hsa": {"zero": ("health_savings_account_ald",)},
    "student_loan": {"abolish": ("student_loan_interest_ald",)},
    "keogh": {"abolish": ("self_employed_pension_contribution_ald",)},
    "trad_ira": {"abolish": ("traditional_ira_contributions",)},
    "cdcc": {"abolish": ("cdcc",)},
    "tips": {"abolish": ("tip_income_deduction",)},
    "overtime": {"abolish": ("overtime_income_deduction",)},
    "vehicle": {"abolish": ("auto_loan_interest_deduction",)},
    "seniors": {"abolish": ("additional_senior_deduction",)},
    "ctc": {"abolish": ("ctc",)},
    "eitc": {"abolish": ("eitc",)},
    "ptc": {"abolish": ("aca_ptc",)},
    "ss": {"params": SS_PARAMS},
    "addl_std": {"abolish": ("additional_standard_deduction",)},
    "tuition": {"abolish": ("american_opportunity_credit", "lifetime_learning_credit")},
    "savers": {"abolish": ("savers_credit",)},
    "reduced_rates": {
        "abolish": (
            "has_qdiv_or_ltcg",
            "capital_gains_excluded_from_taxable_income",
            "capital_gains_tax",
            "amt_part_iii_required",
        )
    },
}
TOGGLED = tuple(
    dict.fromkeys(
        v for w in WORLDS.values() for v in (*w.get("abolish", ()), *w.get("zero", ()))
    )
)
# Totals every job records (the toggled variables are added to these).
TOTALS = (
    "income_tax",
    "income_tax_excluding_ptc",
    "assigned_aca_ptc",
    "aca_ptc",
    "savers_credit",
    "tax_unit_taxable_social_security",
    "tax_unit_social_security_for_taxability",
    "alternative_minimum_tax",
    "refundable_ctc",
    "refundable_american_opportunity_credit",
)
# Variables whose engine metadata the run records (baseline jobs).
METADATA = tuple(
    dict.fromkeys((*TOTALS, *TOGGLED, "income_tax_before_refundable_credits"))
)

# Externals line key -> (world, status of a computed row). Lines without a
# world are pe_gap rows with no value.
LINE_WORLD = {
    "salt": "salt",
    "mortgage": "mortgage",
    "charitable_sum": "charitable",
    "medical": "medical",
    "qbid": "qbid",
    "sehi": "sehi",
    "hsa": "hsa",
    "student_loan": "student_loan",
    "keogh": "keogh",
    "trad_ira": "trad_ira",
    "cdcc": "cdcc",
    "tips": "tips",
    "overtime": "overtime",
    "vehicle": "vehicle",
    "seniors": "seniors",
    "ctc": "ctc",
    "eitc": "eitc",
    "ptc": "ptc",
    "ss": "ss",
    "addl_std": "addl_std",
    "tuition": "tuition",
    "savers": "savers",
    "reduced_rates": "reduced_rates",
}
NO_WORLD = ("charitable_education", "charitable_health", "charitable_other")
STATUS = {
    # one variable, one concept
    **{
        k: "comparable"
        for k in (
            "salt",
            "mortgage",
            "medical",
            "qbid",
            "sehi",
            "student_loan",
            "tips",
            "overtime",
            "vehicle",
            "seniors",
            "ctc",
            "eitc",
            "addl_std",
            "savers",
        )
    },
    # the engine models the credits, but microcosm#253 reports that us-6.2.1
    # carries almost no qualified tuition expenses: PE's value and its
    # difference from JCT are kept for reference, and pe_gap keeps them out
    # of the like-for-like assessment
    "tuition": "pe_gap",
    # same concept, built from several switches or a different account
    "charitable_sum": "constructed",
    "ptc": "constructed",
    "ss": "constructed",
    "reduced_rates": "constructed",
    # PE neutralizes a narrower item than the line names
    "hsa": "concept_mismatch",
    "keogh": "concept_mismatch",
    "trad_ira": "concept_mismatch",
    "cdcc": "concept_mismatch",
    **{k: "pe_gap" for k in NO_WORLD},
}
# JCT's line (elective deferrals and IRA contributions) prints 1.4 for
# FY2026 and 0.3 for FY2027, then '---' for FY2028-2030, and JCT lists the
# section 6433 Saver's Match separately as not quantified. From 2027
# section 25B covers only ABLE contributions by the designated beneficiary,
# which the line's label does not name. PE-US 2.2.1, the us-6.2.1 pin,
# keeps the full credit after TY2026; PE-US main limits the base to ABLE
# contributions from 2027 (policyengine-us#10590, merge 3fb8e8f672). Rows
# whose fiscal year reaches TY2027 are pe_gap for the pinned release.
SAVERS_LAST_TAX_YEAR = 2026
# The microcosm target id of each line us-6.2.1 calibrated at its CY2024
# JCX-48-24 value (populace-us-2024-spm-20260915).
CALIBRATED = {
    "salt": "salt_deduction",
    "medical": "medical_expense_deduction",
    "charitable_sum": "charitable_deduction",
    "mortgage": "deductible_mortgage_interest",
    "qbid": "qualified_business_income_deduction",
    "sehi": "self_employed_health_insurance_deduction",
    "hsa": "health_savings_account_deduction",
    "student_loan": "student_loan_interest_deduction",
    "keogh": "self_employed_pension_contribution_deduction",
    "trad_ira": "traditional_ira_deduction",
    "cdcc": "cdcc_and_employer_child_care_exclusion",
}
# Baseline income_tax totals logged on us-6.2.1 by other families
# (runs/tpc_t25_0209_t26_0029 via the TF reproduction job, and
# runs/tf_ctc_expansion__us-6.2.1.json): this run must reproduce them.
REPRO = {2026: 2610499432897.5215, 2027: 2740394134011.787}
REPRO_TOL_USD = 1.0  # to within a dollar


# ---------------------------------------------------------------------------
# reforms and jobs
# ---------------------------------------------------------------------------


def reform(world: str) -> dict:
    """The world's reform dict ({} for an inputs-only world)."""
    spec = WORLDS[world]
    period = f"{START}-01-01.{FAR_END}"
    out = {f"gov.abolitions.{v}": {period: True} for v in spec.get("abolish", ())}
    out.update({p: {period: v} for p, v in spec.get("params", {}).items()})
    return out


def jobs() -> list[dict]:
    """144 jobs, each one fresh simulation (see the module docstring)."""
    out = []
    for world in ("baseline", *WORLDS):
        for y in TAX_YEARS:
            job = {
                "key": f"{world}@{y}",
                "label": f"jct te {world} TY{y}",
                "measure": f"{STEM}:measures",
                "measure_args": {"year": y, "metadata": world == "baseline"},
            }
            if world != "baseline":
                r = reform(world)
                if r:
                    job["reform"] = r
                zero = WORLDS[world].get("zero", ())
                if zero:
                    job["inputs"] = {v: {"value": 0.0, "years": [y]} for v in zero}
            out.append(job)
    return out


# ---------------------------------------------------------------------------
# measures (simulation process)
# ---------------------------------------------------------------------------


def _metadata(system, name: str) -> dict:
    v = system.variables[name]
    return {
        "name": name,
        "label": v.label,
        "entity": v.entity.key,
        "definition_period": str(v.definition_period),
        "value_type": v.value_type.__name__,
        "documentation": v.documentation,
        "adds": v.adds,
        "subtracts": v.subtracts,
        "defined_for": getattr(v.defined_for, "name", v.defined_for),
        "input_variable": v.is_input_variable(),
    }


def measures(sim, year: int, metadata: bool = False) -> dict:
    """Weighted totals for one tax year in one world, parameter read-backs
    and (metadata=True) the engine metadata of every variable used, carried
    in keys ``meta|<json>`` because job values must be numbers."""
    from policyengine_core.parameters import get_parameter

    y = year
    out = {}
    params = sim.tax_benefit_system.parameters
    instant = f"{y}-01-01"
    for name in dict.fromkeys((*TOTALS, *TOGGLED)):
        out[name] = sim.calculate(name, y).sum()
    for path in DEDUCTION_LISTS:
        members = list(get_parameter(params, path)(instant))
        for v in (*OBBBA_VARS, "charitable_deduction_for_non_itemizers"):
            out[f"param|in|{path}|{v}"] = float(v in members)
    for path, names in CREDIT_LISTS.items():
        members = list(get_parameter(params, path)(instant))
        for v in names:
            out[f"param|in|{path}|{v}"] = float(v in members)
    for s in ("SINGLE", "JOINT"):
        out[f"param|{SALT_CAP}.{s}"] = float(
            get_parameter(params, f"{SALT_CAP}.{s}")(instant)
        )
    for path in SS_PARAMS:
        out[f"param|{path}"] = float(get_parameter(params, path)(instant))
    if metadata:
        system = sim.tax_benefit_system
        for name in METADATA:
            record = json.dumps(_metadata(system, name), sort_keys=True, default=str)
            out[f"meta|{record}"] = 1.0
    return out


# ---------------------------------------------------------------------------
# assembly (parent side, standard library only)
# ---------------------------------------------------------------------------


def fiscal_years(ty: dict[int, float]) -> dict[int, float]:
    return {
        t: PRIOR_SHARE * ty[t - 1] + (1 - PRIOR_SHARE) * ty[t] for t in FISCAL_YEARS
    }


def _annotations() -> list[dict]:
    spec = json.loads((SOURCE_DIR / "annotations.json").read_text())
    for a in spec["annotations"]:
        if not a.get("basis"):
            raise ValueError(f"annotation {a['id']} has no basis")
    return spec["annotations"]


def _applies(a: dict, line: str, window: bool, status: str) -> bool:
    if a["lines"] != "all" and line not in a["lines"]:
        return False
    rows = a.get("rows", "all")
    if rows == "computed" and status == "pe_gap" and line in NO_WORLD:
        return False
    if rows == "total" and not window:
        return False
    return rows != "annual" or not window


def _b(x: float) -> str:
    """Dollars in billions, or in millions below $1B, so a small effect is
    not shown as $0.0B."""
    if x == 0:
        return "$0"
    sign = "-" if x < 0 else ""
    if abs(x) < 1e9:
        return f"{sign}${abs(x) / 1e6:,.1f}M"
    return f"{sign}${abs(x) / 1e9:,.1f}B"


def _check_jobs(results: dict) -> None:
    """The results hold every job of ``jobs()`` and no other, each with the
    label, reform and inputs ``jobs()`` gives it and a finish time, so a
    stale or edited results file stops the run."""
    want = {j["key"]: j for j in jobs()}
    missing = sorted(set(want) - set(results))
    extra = sorted(set(results) - set(want))
    if missing or extra:
        raise RuntimeError(f"results vs jobs(): missing {missing}, extra {extra}")
    bundle = results[next(iter(want))].get("bundle")
    for key, job in want.items():
        r = results[key]
        if r.get("key") != key:
            raise RuntimeError(f"{key}: saved under key {r.get('key')!r}")
        if r.get("bundle") != bundle:
            raise RuntimeError(f"{key}: bundle record differs from the first job's")
        inputs = [
            f"{n}={s['value']} {s['years']}" for n, s in job.get("inputs", {}).items()
        ]
        if r.get("label") != job["label"]:
            raise RuntimeError(
                f"{key}: label {r.get('label')!r}, want {job['label']!r}"
            )
        if (r.get("reform") or None) != (job.get("reform") or None):
            raise RuntimeError(f"{key}: saved reform differs from jobs()")
        if list(r.get("inputs_set") or []) != inputs:
            raise RuntimeError(f"{key}: inputs {r.get('inputs_set')}, want {inputs}")
        if not r.get("finished_at"):
            raise RuntimeError(f"{key}: no finish time")


def _check(results: dict) -> dict:
    """The toggle, current-law and reproduction checks (module docstring)."""

    def v(world, y, key):
        return results[f"{world}@{y}"]["values"][key]

    toggles = {}
    for world, spec in WORLDS.items():
        for name in (*spec.get("abolish", ()), *spec.get("zero", ())):
            for y in TAX_YEARS:
                got = v(world, y, name)
                if got != 0:
                    raise RuntimeError(f"{world} TY{y}: {name} sums to {got}, want 0")
            toggles[f"{world}|{name}"] = {y: v("baseline", y, name) for y in TAX_YEARS}
    for y in TAX_YEARS:
        taxable = v("ss", y, "tax_unit_taxable_social_security")
        gross = v("ss", y, "tax_unit_social_security_for_taxability")
        if abs(taxable - gross) > 1e-6 * gross:
            raise RuntimeError(f"ss TY{y}: taxable {taxable} != gross {gross}")
    current_law = {}
    for y in TAX_YEARS:
        # List membership is how PE-US 2.2.1 ends the OBBBA deductions. On
        # main, tips and overtime stay listed and their in_effect parameters
        # end them (policyengine-us#10397): rewrite this for a newer release.
        want = 1.0 if y <= OBBBA_LAST_YEAR else 0.0
        for path in DEDUCTION_LISTS:
            for name in OBBBA_VARS:
                got = v("baseline", y, f"param|in|{path}|{name}")
                if got != want:
                    raise RuntimeError(
                        f"PE current law: {name} in {path} at {y} = {got}, "
                        f"JCT implies {want}"
                    )
                current_law[f"{name} in {path.rsplit('.', 1)[1]}@{y}"] = got
        for s in ("SINGLE", "JOINT"):
            current_law[f"{SALT_CAP}.{s}@{y}"] = v(
                "baseline", y, f"param|{SALT_CAP}.{s}"
            )
        for path, names in CREDIT_LISTS.items():
            for name in names:
                current_law[f"{name} in {path}@{y}"] = v(
                    "baseline", y, f"param|in|{path}|{name}"
                )
    repro = {}
    for y, want in REPRO.items():
        got = v("baseline", y, "income_tax")
        if abs(got - want) > REPRO_TOL_USD:
            raise RuntimeError(
                f"baseline TY{y} income_tax {got:,.2f}, logged {want:,.2f}"
            )
        repro[y] = {"logged_us_6_2_1": want, "this_run": got, "diff_usd": got - want}
    return {"toggles": toggles, "current_law": current_law, "reproduction": repro}


def _metadata_records(results: dict) -> dict:
    """Each variable's engine metadata from the baseline jobs, read in tax
    year order; a variable recorded twice must agree, and the records come
    out in ``METADATA`` order whatever the input order."""
    out = {}
    for y in TAX_YEARS:
        for k in results[f"baseline@{y}"]["values"]:
            if k.startswith("meta|"):
                record = json.loads(k[len("meta|") :])
                seen = out.setdefault(record["name"], record)
                if seen != record:
                    raise RuntimeError(
                        f"conflicting engine metadata for {record['name']}"
                    )
    missing = sorted(set(METADATA) - set(out))
    if missing:
        raise RuntimeError(f"engine metadata missing for {missing}")
    return {name: out[name] for name in METADATA}


def _calibration() -> dict[str, dict]:
    """Each calibrated line's CY2024 target and us-6.2.1 fit, from the
    reform-validation registry committed in this repo."""
    reg = json.loads(RV_REGISTRY.read_text())
    by_id = {r["id"]: r for r in reg["reforms"]}
    out = {}
    for line, target in CALIBRATED.items():
        r = by_id[f"jct.tax_expenditures.cy2024.{target}.revenue_loss"]
        jct, pe = r["jct"]["score"], r["microcosm"]["budget_effect"]
        out[line] = {
            "target": f"jct.tax_expenditures.cy2024.{target}",
            "jct24": jct,
            "pe24": pe,
            "fit": pe / jct - 1,
            "in_sample": r["in_sample"],
        }
    return out


def assemble(results: dict[str, dict]) -> tuple[list[dict], dict]:
    """Rows in the campaign JSONL schema and the run log."""
    _check_jobs(results)
    ordered = [results[j["key"]] for j in jobs()]
    prov = provenance(ordered)
    checks = _check(results)
    metadata = _metadata_records(results)
    calibration = _calibration()

    def v(world, y, key):
        return results[f"{world}@{y}"]["values"][key]

    def delta(world, y, key):
        return v(world, y, key) - v("baseline", y, key)

    ty = {w: {y: delta(w, y, LIABILITY) for y in TAX_YEARS} for w in WORLDS}
    fy = {w: fiscal_years(t) for w, t in ty.items()}
    totals = {w: sum(f.values()) for w, f in fy.items()}
    # The two parts of each value: the income_tax change, and the assigned
    # premium tax credit the repeal takes away (quoted in annotations).
    ty_income_tax = {
        w: {y: delta(w, y, "income_tax") for y in TAX_YEARS} for w in WORLDS
    }
    ty_ptc_cut = {
        w: {y: -delta(w, y, "assigned_aca_ptc") for y in TAX_YEARS} for w in WORLDS
    }
    fy_income_tax = {w: fiscal_years(t) for w, t in ty_income_tax.items()}
    fy_ptc_cut = {w: fiscal_years(t) for w, t in ty_ptc_cut.items()}

    externals = json.loads(EXTERNALS.read_text())
    notes = _annotations()
    y0 = FISCAL_YEARS[0]
    fields_all = {
        "savers_ty2027": _b(v("baseline", 2027, "savers_credit")),
        "savers_ty2026": _b(v("baseline", 2026, "savers_credit")),
        "ira_savers_loss": _b(-delta("trad_ira", 2026, "savers_credit")),
        "ptc_paid": _b(v("baseline", 2026, "assigned_aca_ptc")),
        "ptc_eligible": _b(v("baseline", 2026, "aca_ptc")),
        "ptc_income_tax": _b(delta("ptc", 2026, "income_tax")),
        "ss_taxable": _b(v("ss", 2026, "tax_unit_taxable_social_security")),
        "ss_base_taxable": _b(v("baseline", 2026, "tax_unit_taxable_social_security")),
        "ss_tolerance_ty2026": _b(
            1e-6 * v("ss", 2026, "tax_unit_social_security_for_taxability")
        ),
        "salt_cap_2026": f"{v('baseline', 2026, f'param|{SALT_CAP}.JOINT'):,.0f}",
        "salt_cap_2030": f"{v('baseline', 2030, f'param|{SALT_CAP}.JOINT'):,.0f}",
        "charitable_fy2026": _b(fy["charitable"][y0]),
        "charitable_itemized_ty2026": _b(v("baseline", 2026, "charitable_deduction")),
        "charitable_nonitemized_ty2026": _b(
            v("baseline", 2026, "charitable_deduction_for_non_itemizers")
        ),
        "hsa_ald_ty2026": _b(v("baseline", 2026, "health_savings_account_ald")),
        "aoc_ty2026": _b(v("baseline", 2026, "american_opportunity_credit")),
        "llc_ty2026": _b(v("baseline", 2026, "lifetime_learning_credit")),
        "tuition_ty2026": _b(delta("tuition", 2026, LIABILITY)),
        "tips_ty2026": _b(v("baseline", 2026, "tip_income_deduction")),
        "vehicle_ty2026": _b(v("baseline", 2026, "auto_loan_interest_deduction")),
    }
    computed_at = max(r["finished_at"] for r in ordered)
    rows = []
    for e in externals:
        line = e["line_key"]
        period = e["period"]
        window = "fy_span" in e["conditions"]
        status = STATUS[line]
        world = LINE_WORLD.get(line)
        fields = dict(fields_all)
        if world is None:
            value = None
            text = (
                "no PE construction: PE's two charitable deductions are switched "
                "off together for one joint comparison with the sum of the three "
                "lines, and neither splits by the donee's purpose"
            )
        else:

            def cell(series):
                return sum(series[world].values()) if window else series[world][period]

            value = float(round(cell(fy)))
            fields.update(
                ptc_cut=_b(cell(fy_ptc_cut)), income_tax_only=_b(cell(fy_income_tax))
            )
            how = f"{LIABILITY}(world {world}) - {LIABILITY}(current law)"
            span = (
                "summed over FY2026-FY2030"
                if window
                else f"FY{period} = 0.25 x TY{period - 1} + 0.75 x TY{period}"
            )
            text = f"tax_expenditure: {how}, weighted, {span} — {_construction(world)}"
            if line == "savers" and (window or period - 1 >= SAVERS_LAST_TAX_YEAR):
                status = "pe_gap"
        if line in calibration:
            c = calibration[line]
            fields.update(
                target=c["target"],
                jct24=_b(c["jct24"]),
                pe24=_b(c["pe24"]),
                fit=f"{c['fit']:+.0%}",
            )
        if e.get("outlays_verbatim"):
            fields.update(outlay_fy2026=e["outlays_verbatim"][0])
        anns = [
            a["text"].format(**fields)
            for a in notes
            if _applies(a, line, window, status)
        ]
        cond = {
            "geography": "US",
            "line": e["conditions"]["line"],
            "bill_version": e["conditions"]["bill_version"],
            "row_kind": e["row_kind"],
            "taxpayer": e["conditions"]["taxpayer"],
        }
        if window:
            cond["window_kind"] = "total"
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
                    "source": "jct",
                    "metric": "tax_expenditure",
                    "period": period,
                    "conditions": cond,
                },
            }
        )
    meta = {
        "family": STEM,
        "provenance": prov,
        "run_id": RUN_ID,
        "fiscal_year_rule": "FY_t = 0.25 x TY_(t-1) + 0.75 x TY_t",
        "measure": f"{LIABILITY}(world) - {LIABILITY}(current law)",
        **checks,
        "calibration_cy2024": calibration,
        "tax_year_te": ty,
        "fiscal_year_te": fy,
        "totals_2026_2030": totals,
        "side_effects": {
            "income_tax_change": ty_income_tax,
            "assigned_aca_ptc_cut": ty_ptc_cut,
            "trad_ira_savers_credit_change": {
                y: delta("trad_ira", y, "savers_credit") for y in TAX_YEARS
            },
            "ptc_income_tax_change": {
                y: delta("ptc", y, "income_tax") for y in TAX_YEARS
            },
            "ptc_aca_ptc_change": {y: delta("ptc", y, "aca_ptc") for y in TAX_YEARS},
            "ptc_assigned_aca_ptc_change": {
                y: delta("ptc", y, "assigned_aca_ptc") for y in TAX_YEARS
            },
        },
        "baseline_totals": {
            name: {y: v("baseline", y, name) for y in TAX_YEARS}
            for name in dict.fromkeys((*TOTALS, *TOGGLED))
        },
        "engine_metadata": metadata,
        "jobs": [
            {
                k: (
                    {kk: vv for kk, vv in x.items() if not kk.startswith("meta|")}
                    if k == "values"
                    else x
                )
                for k, x in r.items()
            }
            for r in ordered
        ],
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


def _construction(world: str) -> str:
    spec = WORLDS[world]
    parts = [f"gov.abolitions.{v} true" for v in spec.get("abolish", ())]
    parts += [f"{v} set to 0 (input)" for v in spec.get("zero", ())]
    if "params" in spec:
        parts.append(
            f"{SS}.threshold.base and adjusted_base (main by filing status, "
            "separate_cohabitating) -> -1e12; "
            f"{SS}.rate.additional.benefit_cap 0.85 -> 1"
        )
    return "; ".join(parts) + f"; from {START}"


def write(rows: list[dict], meta: dict) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{STEM}.jsonl"
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    runs = HERE / "runs"
    runs.mkdir(exist_ok=True)
    tag = meta["provenance"]["bundle_id"] or "unknown"
    (runs / f"{STEM}__{tag}.json").write_text(json.dumps(meta, indent=1) + "\n")
    return out


def summary(meta: dict) -> None:
    for w, f in meta["fiscal_year_te"].items():
        log(
            f"{w}: FY2026 {f[2026] / 1e9:,.1f}B, "
            f"2026-30 {meta['totals_2026_2030'][w] / 1e9:,.1f}B"
        )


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

"""Family ``tf_ctc_expansion`` (102 rows, run_id
campaign-20261204-tf-ctc-expansion).

Tax Foundation, "Restoring the 2021 Child Tax Credit Expansion Could Cost
Hundreds of Billions" (Andrew Lautz, 4 December 2026;
sources/tax-foundation-ctc-expansion/): six CTC options, each from
1 January 2027. Table 1 gives the conventional revenue effect for each year
2027-2036 and the ten-year total; Table 3 the 2036 percent change in
after-tax income by quintile. The claims are staged by that source's adapter
and ingested by scorecard_db/ingest_tax_foundation.py.

Revenue change of an option in a year = weighted sum of federal
``income_tax`` (liability net of refundable credits) under the option minus
under current law (enacted P.L. 119-21), calendar year, rounded to whole
dollars, as in the TPC family. The 2027-2036 row is the sum of the ten
unrounded years.

Reforms (parameter paths under ``gov.irs.credits.ctc``; every change holds
from 2027-01-01 to ``common.FAR_END``):

* ``arpa`` (Table 1 row 1, "not indexed"): ``amount.arpa[0].amount`` 0 ->
  3600 (under 6) and ``amount.arpa[1].amount`` 0 -> 3000;
  ``phase_out.arpa.in_effect`` -> True, so the increase over the base amount
  phases out at 5% above the first-tier thresholds, which stay at the
  engine's ARPA values (75,000 single and separate, 112,500 head of
  household, 150,000 joint and surviving spouse), down to the current-law
  amount, and the current-law phase-out applies above 200,000 / 400,000;
  ``refundable.fully_refundable`` -> True; ``child_ssn_requirement_applies``
  and ``adult_ssn_requirement_applies`` -> False (Table 4: an ITIN suffices
  for child and parents). ``amount.base[1].threshold`` stays 17: Tax
  Foundation does not model ARPA's extension to 17-year-olds, nor its
  monthly advance payments (PE has none).
* ``arpa_indexed`` (row 2, "indexed to inflation after 2027"): ``arpa`` with
  the two ARPA amounts and the five first-tier thresholds set year by year
  from 2028. The appendix rounds each amount (the 3,000 base and the 600
  under-6 bonus separately) to the nearest $10 and the single threshold to
  the nearest $5,000, with head of household 1.5 x and joint 2 x single
  (separate = single, surviving spouse = joint, as ARPA). The index is the
  engine's chained CPI-U path ``gov.irs.uprating`` relative to 2027, its log
  growth scaled so the 2036 factor is 3,590 / 3,000: Table 4's 2036 base.
  The unscaled path gives a 2036 base of $3,580 (bonus $720 and threshold
  $90,000 either way), so it runs as the variant ``arpa_indexed_engine``,
  quoted in an annotation like the TPC family's AFA floor bound.
* ``fully_refundable`` (row 3): ``refundable.fully_refundable`` -> True.
* ``first_dollar`` (row 4): ``refundable.phase_in.threshold`` 2500 -> 0.
* ``cap_removed`` (row 5): ``refundable.individual_max`` -> the current-law
  ``amount.base[0].amount`` of each year (read from the engine at runtime:
  2,300 in 2027 to 2,700 in 2036).
* ``first_dollar_cap_removed`` (row 6): rows 4 and 5 together.

Distribution (2036, Table 3): tax units are ranked by a PE construction of
Tax Foundation's market income (harvest NOTES: AGI + tax-exempt interest +
non-taxable Social Security + the employer payroll tax share; its imputed
corporate tax, fringe benefits and DC contributions have no counterpart):
``adjusted_gross_income`` + ``tax_exempt_interest_income`` +
(``tax_unit_social_security`` - ``tax_unit_taxable_social_security``) +
``employer_social_security_tax`` + ``employer_medicare_tax``, into weighted
quintiles with microdf's ``quintile_rank``. After-tax income = that market
income - ``income_tax`` - employee and employer Social Security and Medicare
tax - ``additional_medicare_tax`` - ``self_employment_tax``. A quintile's
percent change = 100 x -(reform income_tax - baseline income_tax) / baseline
after-tax income. Market income does not depend on the CTC, so each world's
own ranking is the baseline's (assemble() checks it).

Jobs: one fresh simulation per (world, year), as in the TPC family: current
law and the six options for each year 2027-2036, the ``arpa_indexed_engine``
variant for each year, and two reproduction checks on the TPC family's
CY2026 current law and CTC option 1 (staged us-6.2.1 value
-12,422,174,012), which tie the environment to the bundle the other US
families ran on. 82 jobs. They run on Modal, one container per job
(pipeline/campaign_us/modal_run.py), never locally:

    caffeinate -i -s modal run --detach pipeline/campaign_us/modal_run.py \\
        --family tf_ctc_expansion

which writes sources/campaign-20261204/us/tf_ctc_expansion.jsonl and the run
log pipeline/campaign_us/runs/tf_ctc_expansion__<bundle_id>.json. From a
saved results file (the Modal Volume keeps one per run):

    python3 pipeline/campaign_us/tf_ctc_expansion.py --results <results.json> \\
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

STEM = "tf_ctc_expansion"
RUN_ID = "campaign-20261204-tf-ctc-expansion"
OUT_DIR = REPO / "sources" / "campaign-20261204" / "us"
SOURCE_DIR = REPO / "sources" / "tax-foundation-ctc-expansion"
YEARS = tuple(range(2027, 2037))
DIST_YEAR = 2036
START = YEARS[0]
CTC = "gov.irs.credits.ctc"
STATUSES = ("SINGLE", "JOINT", "SEPARATE", "HEAD_OF_HOUSEHOLD", "SURVIVING_SPOUSE")

# Table order: option key -> Tax Foundation's label (verbatim; the
# ingest maps the label to the claim's policy).
OPTIONS = {
    "arpa": "ARPA CTC: $3,000 per child ($3,600 under age 6), fully refundable, "
    "not indexed",
    "arpa_indexed": "ARPA CTC: $3,000 per child ($3,600 under age 6), fully "
    "refundable, indexed to inflation after 2027",
    "fully_refundable": "Make the current-law CTC fully refundable",
    "first_dollar": "Begin CTC refundability at the first dollar of earnings",
    "cap_removed": "Remove the cap on the refundable portion of the CTC",
    "first_dollar_cap_removed": "Begin CTC refundability at the first dollar of "
    "earnings and remove the refundable cap (combined)",
}
VARIANT = "arpa_indexed_engine"
WORLDS = ("baseline", *OPTIONS, VARIANT)

# Table 4 and the appendix (sources/tax-foundation-ctc-expansion/adapter.py
# parse_spec; tests check these against the page).
ARPA_BASE, ARPA_BONUS = 3000, 600
ARPA_THRESHOLD_SINGLE = 75000
INDEXED_BASE_2036 = 3590
AMOUNT_ROUNDING, THRESHOLD_ROUNDING = 10, 5000
HOH_MULTIPLE, JOINT_MULTIPLE = 1.5, 2
# Tax Foundation's current-law reference (Table 4), checked against the
# engine's baseline read-backs before any row is written.
CURRENT_LAW = {
    2027: {
        f"{CTC}.amount.base[0].amount": 2300,
        f"{CTC}.refundable.individual_max": 1800,
        f"{CTC}.refundable.phase_in.threshold": 2500,
        f"{CTC}.refundable.phase_in.rate": 0.15,
        f"{CTC}.phase_out.threshold.SINGLE": 200000,
        f"{CTC}.phase_out.threshold.JOINT": 400000,
        f"{CTC}.amount.base[1].threshold": 17,
    },
    2036: {
        f"{CTC}.amount.base[0].amount": 2700,
        f"{CTC}.phase_out.threshold.SINGLE": 200000,
        f"{CTC}.phase_out.threshold.JOINT": 400000,
        f"{CTC}.amount.base[1].threshold": 17,
    },
}
READBACK = (
    f"{CTC}.amount.base[0].amount",
    f"{CTC}.amount.base[1].threshold",
    f"{CTC}.amount.arpa[0].amount",
    f"{CTC}.amount.arpa[1].amount",
    f"{CTC}.refundable.individual_max",
    f"{CTC}.refundable.fully_refundable",
    f"{CTC}.refundable.phase_in.threshold",
    f"{CTC}.refundable.phase_in.rate",
    f"{CTC}.phase_out.threshold.SINGLE",
    f"{CTC}.phase_out.threshold.JOINT",
    f"{CTC}.phase_out.threshold.HEAD_OF_HOUSEHOLD",
    f"{CTC}.phase_out.arpa.in_effect",
    *(f"{CTC}.phase_out.arpa.threshold.{s}" for s in STATUSES),
    f"{CTC}.child_ssn_requirement_applies",
    f"{CTC}.adult_ssn_requirement_applies",
    "gov.irs.uprating",
)
QUINTILES = {1: "0%-20%", 2: "20%-40%", 3: "40%-60%", 4: "60%-80%", 5: "80%-100%"}
# The TPC family's staged us-6.2.1 CTC option 1 (CY2026), the
# reproduction check's target, and validate.py's tolerance.
REPRO_TARGET = -12_422_174_012.0
REPRO_TOL = 1e-3


# ---------------------------------------------------------------------------
# reforms
# ---------------------------------------------------------------------------


def round_half_up(x: float, step: int) -> int:
    return int(math.floor(x / step + 0.5) * step)


def indexed_schedule(
    uprating: dict[int, float], target_base_2036: float | None
) -> dict[int, dict]:
    """The indexed option's amounts and first-tier thresholds by year.

    factor(y) = uprating(y) / uprating(2027); with a target, the log of
    every factor is scaled by one constant so factor(2036) =
    target / 3000. Amounts round to the nearest $10 (base and bonus each),
    the single threshold to the nearest $5,000; the other statuses follow
    the appendix's multiples (separate = single, surviving spouse = joint).
    """
    base = {y: uprating[y] / uprating[START] for y in YEARS}
    scale = 1.0
    if target_base_2036 is not None:
        scale = math.log(target_base_2036 / ARPA_BASE) / math.log(base[DIST_YEAR])
    out = {}
    for y in YEARS:
        f = base[y] ** scale
        amount = round_half_up(ARPA_BASE * f, AMOUNT_ROUNDING)
        bonus = round_half_up(ARPA_BONUS * f, AMOUNT_ROUNDING)
        single = round_half_up(ARPA_THRESHOLD_SINGLE * f, THRESHOLD_ROUNDING)
        joint = single * JOINT_MULTIPLE
        out[y] = {
            "factor": f,
            "base": amount,
            "bonus": bonus,
            "under_6": amount + bonus,
            "SINGLE": single,
            "SEPARATE": single,
            "HEAD_OF_HOUSEHOLD": single * HOH_MULTIPLE,
            "JOINT": joint,
            "SURVIVING_SPOUSE": joint,
        }
    return out


def _from_start(value) -> dict:
    return {f"{START}-01-01.{FAR_END}": value}


def _by_year(values: dict[int, float]) -> dict:
    """{period: value}: one-year windows, the last year held to FAR_END."""
    out = {}
    for y, v in values.items():
        end = FAR_END if y == YEARS[-1] else f"{y}-12-31"
        out[f"{y}-01-01.{end}"] = v
    return out


ARPA = {
    f"{CTC}.amount.arpa[0].amount": ARPA_BASE + ARPA_BONUS,
    f"{CTC}.amount.arpa[1].amount": ARPA_BASE,
    f"{CTC}.phase_out.arpa.in_effect": True,
    f"{CTC}.refundable.fully_refundable": True,
    f"{CTC}.child_ssn_requirement_applies": False,
    f"{CTC}.adult_ssn_requirement_applies": False,
}


def _engine_values(path: str) -> dict[int, float]:
    """A current-law parameter's value at 1 January of each year, read from
    the engine in the simulation process."""
    from policyengine_core.parameters import get_parameter
    from policyengine_us.system import system

    node = get_parameter(system.parameters, path)
    return {y: float(node(f"{y}-01-01")) for y in YEARS}


def reform(option: str) -> dict:
    """The option's reform dict (built in the simulation process: the
    indexed and cap options read current-law values from the engine)."""
    out: dict = {}
    if option in ("arpa", "arpa_indexed", VARIANT):
        out.update({p: _from_start(v) for p, v in ARPA.items()})
    if option in ("arpa_indexed", VARIANT):
        target = INDEXED_BASE_2036 if option == "arpa_indexed" else None
        sched = indexed_schedule(_engine_values("gov.irs.uprating"), target)
        out[f"{CTC}.amount.arpa[0].amount"] = _by_year(
            {y: s["under_6"] for y, s in sched.items()}
        )
        out[f"{CTC}.amount.arpa[1].amount"] = _by_year(
            {y: s["base"] for y, s in sched.items()}
        )
        for status in STATUSES:
            out[f"{CTC}.phase_out.arpa.threshold.{status}"] = _by_year(
                {y: s[status] for y, s in sched.items()}
            )
    if option == "fully_refundable":
        out[f"{CTC}.refundable.fully_refundable"] = _from_start(True)
    if option in ("first_dollar", "first_dollar_cap_removed"):
        out[f"{CTC}.refundable.phase_in.threshold"] = _from_start(0)
    if option in ("cap_removed", "first_dollar_cap_removed"):
        out[f"{CTC}.refundable.individual_max"] = _by_year(
            _engine_values(f"{CTC}.amount.base[0].amount")
        )
    if not out:
        raise ValueError(f"unknown option {option!r}")
    return out


# ---------------------------------------------------------------------------
# measures (simulation process)
# ---------------------------------------------------------------------------


def measures(sim, year: int, distribution: bool = False) -> dict:
    """Totals for one calendar year in one world, the parameter read-backs,
    and (distribution=True) the market-income quintile sums."""
    from policyengine_core.parameters import get_parameter

    y = year
    out = {}
    params = sim.tax_benefit_system.parameters
    for path in READBACK:
        out[f"param|{path}"] = float(get_parameter(params, path)(f"{y}-01-01"))
    tax = sim.calculate("income_tax", y)
    refundable = sim.calculate("refundable_ctc", y)
    filer = sim.calculate("tax_unit_is_filer", y).values.astype(bool)
    out["income_tax"] = tax.sum()
    out["ctc"] = sim.calculate("ctc", y).sum()
    out["ctc_value"] = sim.calculate("ctc_value", y).sum()
    out["refundable_ctc"] = refundable.sum()
    out["refundable_ctc_nonfiler"] = refundable[~filer].sum()
    child = sim.calculate("ctc_qualifying_child", y)
    has_tin = sim.calculate("has_tin", y).values.astype(bool)
    out["qualifying_children"] = child.sum()
    out["qualifying_children_no_tin"] = child[~has_tin].sum()
    if not distribution:
        return out

    def to_unit(variable):
        return sim.calculate(variable, y, map_to="tax_unit")

    employer = to_unit("employer_social_security_tax") + to_unit(
        "employer_medicare_tax"
    )
    employee = (
        to_unit("employee_social_security_tax")
        + to_unit("employee_medicare_tax")
        + sim.calculate("additional_medicare_tax", y)
    )
    market = (
        sim.calculate("adjusted_gross_income", y)
        + to_unit("tax_exempt_interest_income")
        + sim.calculate("tax_unit_social_security", y)
        - sim.calculate("tax_unit_taxable_social_security", y)
        + employer
    )
    after_tax = market - tax - employee - employer - to_unit("self_employment_tax")
    quintile = market.quintile_rank().values
    out["units"] = market.weights.sum()
    out["units_market_le_0"] = market[market.values <= 0].weights.sum()
    groups = {f"q{k}": quintile == k for k in QUINTILES}
    groups["total"] = quintile > 0
    for name, mask in groups.items():
        out[f"{name}|units"] = market[mask].weights.sum()
        out[f"{name}|market_income"] = market[mask].sum()
        out[f"{name}|after_tax_income"] = after_tax[mask].sum()
        out[f"{name}|income_tax"] = tax[mask].sum()
        out[f"{name}|refundable_ctc"] = refundable[mask].sum()
    return out


# ---------------------------------------------------------------------------
# jobs
# ---------------------------------------------------------------------------


def jobs() -> list[dict]:
    """82 jobs, each one fresh simulation (see the module docstring)."""
    from tpc_t25_0209_t26_0029 import _ctc_reform

    out = []
    for world in WORLDS:
        for y in YEARS:
            job = {
                "key": f"{world}@{y}",
                "label": f"tf ctc {world} CY{y}",
                "measure": f"{STEM}:measures",
                "measure_args": {"year": y, "distribution": y == DIST_YEAR},
            }
            if world != "baseline":
                job["reform_builder"] = f"{STEM}:reform"
                job["reform_builder_args"] = {"option": world}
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


def _annotations() -> list[dict]:
    spec = json.loads((SOURCE_DIR / "annotations.json").read_text())
    for a in spec["annotations"]:
        if not a.get("basis"):
            raise ValueError(f"annotation {a['id']} has no basis")
    return spec["annotations"]


def _applies(a: dict, option: str, metric: str, bound: bool) -> bool:
    if a["options"] != "all" and option not in a["options"]:
        return False
    if metric not in a["metrics"]:
        return False
    return a.get("rows") != "bound" or bound


def _billions(x: float) -> str:
    return f"{'-' if x < 0 else ''}${abs(x) / 1e9:,.1f}B"


def _check_current_law(results: dict) -> dict:
    """Tax Foundation's Table 4 reference against the engine's current law
    (the baseline jobs' read-backs). A mismatch stops the run."""
    checked = {}
    for y, expected in CURRENT_LAW.items():
        got = results[f"baseline@{y}"]["values"]
        for path, value in expected.items():
            engine = got[f"param|{path}"]
            if abs(engine - value) > 1e-9:
                raise RuntimeError(
                    f"current law {path} at {y} = {engine}, Tax Foundation {value}"
                )
            checked[f"{path}@{y}"] = engine
    return checked


def _check_applied(results: dict) -> dict:
    """The options' read-backs: ages stay under 17 in every world, and the
    indexed schedule's 2036 values are Table 4's."""
    for key, r in results.items():
        if key.startswith("repro"):
            continue
        age = r["values"][f"param|{CTC}.amount.base[1].threshold"]
        if age != 17:
            raise RuntimeError(f"{key}: age limit {age}, want 17")
    last = results[f"arpa_indexed@{DIST_YEAR}"]["values"]
    want = {
        f"{CTC}.amount.arpa[1].amount": INDEXED_BASE_2036,
        f"{CTC}.amount.arpa[0].amount": INDEXED_BASE_2036 + 720,
        f"{CTC}.phase_out.arpa.threshold.SINGLE": 90000,
        f"{CTC}.phase_out.arpa.threshold.JOINT": 180000,
        f"{CTC}.phase_out.arpa.threshold.HEAD_OF_HOUSEHOLD": 135000,
    }
    for path, value in want.items():
        if last[f"param|{path}"] != value:
            raise RuntimeError(f"indexed 2036 {path} = {last[f'param|{path}']}")
    return want


def assemble(results: dict[str, dict]) -> tuple[list[dict], dict]:
    """Rows in the campaign JSONL schema and the run log, from job results
    keyed as jobs() keys them."""
    missing = sorted({j["key"] for j in jobs()} - set(results))
    if missing:
        raise RuntimeError(f"jobs missing from results: {missing}")
    prov = provenance(list(results.values()))
    current_law = _check_current_law(results)
    applied = _check_applied(results)

    repro = (
        results["repro_tpc_ctc1@2026"]["values"]["income_tax_2026"]
        - results["repro_tpc_baseline@2026"]["values"]["income_tax_2026"]
    )
    repro_rel = (repro - REPRO_TARGET) / REPRO_TARGET
    if abs(repro_rel) > REPRO_TOL:
        raise RuntimeError(
            f"TPC CTC option 1 reproduces at {repro:,.0f}, staged {REPRO_TARGET:,.0f}"
        )

    def v(world: str, y: int, key: str) -> float:
        return results[f"{world}@{y}"]["values"][key]

    revenue = {
        w: {y: v(w, y, "income_tax") - v("baseline", y, "income_tax") for y in YEARS}
        for w in (*OPTIONS, VARIANT)
    }
    groups = [*(f"q{k}" for k in QUINTILES), "total"]
    for w in (*OPTIONS, VARIANT):
        for g in groups:
            for field in ("units", "market_income"):
                a, b = (
                    v(w, DIST_YEAR, f"{g}|{field}"),
                    v("baseline", DIST_YEAR, f"{g}|{field}"),
                )
                if abs(a - b) > 1e-9 * max(1.0, abs(b)):
                    raise RuntimeError(f"{w} {g} {field} differs from baseline")
    distribution = {
        w: {
            g: 100
            * -(
                v(w, DIST_YEAR, f"{g}|income_tax")
                - v("baseline", DIST_YEAR, f"{g}|income_tax")
            )
            / v("baseline", DIST_YEAR, f"{g}|after_tax_income")
            for g in groups
        }
        for w in (*OPTIONS, VARIANT)
    }
    uprating = {y: v("baseline", y, "param|gov.irs.uprating") for y in YEARS}
    schedules = {
        "arpa_indexed": indexed_schedule(uprating, INDEXED_BASE_2036),
        VARIANT: indexed_schedule(uprating, None),
    }

    externals = json.loads(
        (REPO / "data" / "externals" / "tax-foundation-ctc-expansion.json").read_text()
    )
    by_cell = {}
    for e in externals:
        key = (
            e["reform_hint"],
            e["proposed_metric"],
            e["period"],
            e["conditions"].get("window"),
            e["conditions"].get("income_group"),
        )
        by_cell[key] = e

    def measured(option: str) -> dict:
        y = START
        return {
            "refundable_change": _billions(
                v(option, y, "refundable_ctc") - v("baseline", y, "refundable_ctc")
            ),
            "nonfiler_change": _billions(
                v(option, y, "refundable_ctc_nonfiler")
                - v("baseline", y, "refundable_ctc_nonfiler")
            ),
            "children_no_tin": (
                f"{v(option, y, 'qualifying_children_no_tin') / 1e3:,.0f} thousand"
            ),
            "children_added": (
                f"{(v(option, y, 'qualifying_children') - v('baseline', y, 'qualifying_children')) / 1e3:,.0f} thousand"
            ),
            "engine_base_2036": schedules[VARIANT][DIST_YEAR]["base"],
            "bonus_2036": schedules["arpa_indexed"][DIST_YEAR]["bonus"],
            "single_2036": schedules["arpa_indexed"][DIST_YEAR]["SINGLE"],
        }

    construction = _constructions(results)
    notes = _annotations()
    computed_at = max(
        (r["finished_at"] for r in results.values() if r.get("finished_at")),
        default=now_utc(),
    )
    rows = []
    for option, label in OPTIONS.items():
        fields = measured(option)
        cells = [(y, None, None) for y in YEARS]
        cells.append((YEARS[-1], "2027-2036", None))
        cells += [(DIST_YEAR, None, q) for q in (*QUINTILES.values(), "Total")]
        for period, window, group in cells:
            metric = "pct_change_after_tax_income" if group else "revenue_change"
            ext = by_cell[(label, metric, period, window, group)]
            bound = ext["status"] == "suppressed"
            if group:
                g = "total" if group == "Total" else f"q{_q(group)}"
                value = round(distribution[option][g], 6)
                variant = f"{distribution[VARIANT][g]:+.3f}%"
            elif window:
                value = float(round(sum(revenue[option].values())))
                variant = _billions(sum(revenue[VARIANT].values()))
            else:
                value = float(round(revenue[option][period]))
                variant = _billions(revenue[VARIANT][period])
            extra = dict(fields, variant=variant)
            if bound:
                verbatim = ext["value_verbatim"]
                positive = verbatim.startswith("<+")
                inside = (0 < value < 0.05) if positive else (-0.05 < value < 0)
                where = "inside" if inside else "outside"
                if value == 0:  # rounds to zero at the staged precision
                    where = "at the zero edge of"
                extra.update(verbatim=verbatim, pe=value, inside=where)
            anns = [
                a["text"].format(**extra)
                for a in notes
                if _applies(a, option, metric, bound)
            ]
            match_cond = {"geography": "US", "scoring": "conventional"}
            if window:
                match_cond["window_kind"] = "total"
            if group:
                match_cond["income_group"] = group
                match_cond["income_axis"] = "market_income_percentile"
            match_cond["option"] = label
            if group:
                text = (
                    f"pct_change_after_tax_income {DIST_YEAR} by PE market-income "
                    f"quintile of tax units: 100 x -(reform - baseline income_tax) "
                    f"/ baseline after-tax income — {construction[option]}"
                )
            elif window:
                text = (
                    "reform_delta:income_tax summed over CY2027-CY2036 (one fresh "
                    f"simulation per world and year) — {construction[option]}"
                )
            else:
                text = f"reform_delta:income_tax CY{period} — {construction[option]}"
            rows.append(
                {
                    "engine_version": prov["engine_version"],
                    "data_bundle": prov["data_bundle"],
                    "pe_value": value,
                    "status": "constructed",
                    "pe_construction": text,
                    "computed_at": computed_at,
                    "run_id": RUN_ID,
                    "annotations": anns,
                    "external_claim_match": {
                        "source": "tax_foundation",
                        "metric": metric,
                        "period": period,
                        "conditions": match_cond,
                    },
                }
            )
    meta = {
        "family": STEM,
        "provenance": prov,
        "run_id": RUN_ID,
        "current_law_check": current_law,
        "indexed_2036_check": applied,
        "reproduction_check": {
            "family": "tpc_t25_0209_t26_0029",
            "row": "CTC option 1, CY2026",
            "staged_us_6_2_1": REPRO_TARGET,
            "this_environment": repro,
            "rel_diff": repro_rel,
        },
        "uprating": uprating,
        "indexed_schedules": schedules,
        "revenue_unrounded": revenue,
        "revenue_totals": {w: sum(r.values()) for w, r in revenue.items()},
        "distribution_pct": distribution,
        "jobs": [{k: x for k, x in r.items()} for r in results.values()],
        "rows": [
            {"pe_value": r["pe_value"], "match": r["external_claim_match"]}
            for r in rows
        ],
    }
    return rows, meta


def _q(label: str) -> int:
    return next(k for k, v in QUINTILES.items() if v == label)


def _constructions(results: dict) -> dict[str, str]:
    """Each option's construction text, with the values the run applied."""

    def applied(world: str, y: int, path: str) -> float:
        return results[f"{world}@{y}"]["values"][f"param|{path}"]

    def money(x: float) -> str:
        return f"{x:,.0f}"

    arpa = (
        f"{CTC}.amount.arpa[0].amount 0 -> 3600 and {CTC}.amount.arpa[1].amount "
        f"0 -> 3000; {CTC}.phase_out.arpa.in_effect false -> true (first-tier "
        "thresholds kept: 75,000 single and separate, 112,500 head of "
        "household, 150,000 joint and surviving spouse); "
        f"{CTC}.refundable.fully_refundable false -> true; "
        f"{CTC}.child_ssn_requirement_applies and "
        f"{CTC}.adult_ssn_requirement_applies true -> false; "
        f"{CTC}.amount.base[1].threshold kept at 17; from 2027"
    )
    y = DIST_YEAR
    indexed = (
        f"{arpa}; the ARPA amounts and {CTC}.phase_out.arpa.threshold.* set year "
        "by year from 2028 on gov.irs.uprating scaled to Table 4's 2036 base "
        f"(2036: {money(applied('arpa_indexed', y, f'{CTC}.amount.arpa[0].amount'))}"
        f" under 6 / {money(applied('arpa_indexed', y, f'{CTC}.amount.arpa[1].amount'))}"
        ", thresholds "
        f"{money(applied('arpa_indexed', y, f'{CTC}.phase_out.arpa.threshold.SINGLE'))}"
        " single, "
        f"{money(applied('arpa_indexed', y, f'{CTC}.phase_out.arpa.threshold.HEAD_OF_HOUSEHOLD'))}"
        " head of household, "
        f"{money(applied('arpa_indexed', y, f'{CTC}.phase_out.arpa.threshold.JOINT'))}"
        " joint)"
    )
    cap = (
        f"{CTC}.refundable.individual_max -> {CTC}.amount.base[0].amount each "
        f"year from 2027 ({money(applied('baseline', START, f'{CTC}.refundable.individual_max'))}"
        f" -> {money(applied('cap_removed', START, f'{CTC}.refundable.individual_max'))}"
        f" in 2027; {money(applied('baseline', y, f'{CTC}.refundable.individual_max'))}"
        f" -> {money(applied('cap_removed', y, f'{CTC}.refundable.individual_max'))}"
        " in 2036)"
    )
    first = f"{CTC}.refundable.phase_in.threshold 2,500 -> 0 from 2027"
    return {
        "arpa": arpa,
        "arpa_indexed": indexed,
        "fully_refundable": f"{CTC}.refundable.fully_refundable false -> true "
        "from 2027",
        "first_dollar": first,
        "cap_removed": cap,
        "first_dollar_cap_removed": f"{first}; {cap}",
    }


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
    for w, total in meta["revenue_totals"].items():
        log(f"{w}: 2027-2036 {total / 1e9:,.1f}B")
    for w, d in meta["distribution_pct"].items():
        log(f"{w}: 2036 bottom quintile {d['q1']:+.2f}%, total {d['total']:+.2f}%")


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

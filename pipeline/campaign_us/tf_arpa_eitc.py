"""Family ``tf_arpa_eitc`` (34 rows, run_id campaign-20261215-tf-arpa-eitc).

Tax Foundation, "Restoring the 2021 Earned Income Tax Credit Expansion Could
Cost $80 to $140 Billion" (Andrew Lautz and Garrett Watson, 15 December
2026; sources/tax-foundation-arpa-eitc/): two childless EITC options, each
from 1 January 2027. Table 1 gives the conventional revenue effect for each
year 2027-2036 and the ten-year total; Table 3 the 2036 percent change in
after-tax income by quintile. The claims are staged by that source's adapter
and ingested by scorecard_db/ingest_tax_foundation.py.

Revenue change of an option in a year = weighted sum of federal
``income_tax`` (liability net of refundable credits) under the option minus
under current law (enacted P.L. 119-21), calendar year, rounded to whole
dollars, as in the tf_ctc_expansion family. The 2027-2036 row is the sum of
the ten unrounded years.

Reforms (parameter paths under ``gov.irs.credits.eitc``, bracket 0 = no
qualifying children only; the brackets for one or more children are never
touched, and assemble() checks their read-backs equal current law's):

* ``phase_in_rate[0]`` and ``phase_out.rate[0]`` 0.0765 -> 0.153 from 2027
  (Table 4).
* ``max[0]``, ``phase_out.start[0]`` and ``phase_out.joint_bonus[0]`` set
  year by year. 2027 is Table 4's: earned income amount (Table 4's "Earnings
  at Which Maximum Credit is Reached") 9,820 / 12,310, maximum credit 15.3%
  of it to the dollar (1,502 / 1,883), single threshold 11,610 / 14,560 and
  joint bonus 7,460 (Table 4's joint threshold 19,070 / 22,020 minus the
  single one; PE's current-law bonus is 7,410, so it is set to reach Table
  4's joint thresholds). From 2028 ("Both options increase the size of the
  credit with inflation from 2028 onward, as under current law") each
  amount grows on the engine's chained CPI-U index ``gov.irs.uprating``
  relative to 2027, the index PE's current-law maximum credit grows on: the
  earned income amount, the threshold and the joint bonus are rounded to the
  nearest $10 (IRC 32(j)(2)) and the maximum credit is 15.3% of the earned
  income amount, to the dollar. Nothing is scaled to Table 4's 2036 row:
  the run log records PE's implied 2036 values beside it.
* Ages: each option restores ARPA's 2021 childless EITC, and ARPA's
  expansion also changed the age limits (IRC 32(n)(1)); Table 4 lists the
  amounts and rates only. The attached worlds ``*_arpa_ages`` apply ARPA's
  2021 rules as policyengine-us 2.2.1 encodes them for 2021:
  ``eligibility.age.min`` 25 -> 19, ``eligibility.age.min_student`` 25 ->
  24, and ``eligibility.age.max`` 64 -> ``NO_UPPER_AGE`` (the engine's 2021
  value is infinite; a finite value above every age in the data is used
  because the reform read-back check compares finite numbers, and
  assemble() checks the data's oldest person is younger). The age-18 rule
  for former foster and homeless youth is not in the engine. The worlds
  named by the option key alone keep current law's ages (25 to 64 without a
  qualifying child): a sensitivity, quoted in the ``tf-eitc-ages``
  annotation.

Distribution (2036, Table 3): as in tf_ctc_expansion, tax units are ranked
by a PE construction of Tax Foundation's market income
(``adjusted_gross_income`` + ``tax_exempt_interest_income`` + non-taxable
Social Security + employer Social Security and Medicare tax) into weighted
quintiles with microdf's ``quintile_rank``. After-tax income = that market
income - ``income_tax`` - employee and employer Social Security and Medicare
tax - ``additional_medicare_tax`` - ``self_employment_tax``. A quintile's
percent change = 100 x -(reform income_tax - baseline income_tax) / baseline
after-tax income. Market income does not depend on the EITC, so each
world's own ranking is the baseline's (assemble() checks it).

Jobs: one fresh simulation per (world, year): current law, the two options
with ARPA's ages (attached) and with current law's ages (sensitivity) for each
year 2027-2036, 50 jobs. The
current-law jobs are the tf_ctc_expansion family's current-law jobs
(same bundle, same measure of income_tax), so assemble() requires each
year's income_tax to reproduce that family's run log. They run on Modal, one
container per job (pipeline/campaign_us/modal_run.py), never locally:

    caffeinate -i -s modal run --detach pipeline/campaign_us/modal_run.py \\
        --family tf_arpa_eitc

which writes sources/campaign-20261215/us/tf_arpa_eitc.jsonl and the run log
pipeline/campaign_us/runs/tf_arpa_eitc__<bundle_id>.json. From a saved
results file (the Modal Volume keeps one per run):

    python3 pipeline/campaign_us/tf_arpa_eitc.py --results <results.json> \\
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

from common import FAR_END, REPO, log, provenance

STEM = "tf_arpa_eitc"
RUN_ID = "campaign-20261215-tf-arpa-eitc"
OUT_DIR = REPO / "sources" / "campaign-20261215" / "us"
SOURCE_DIR = REPO / "sources" / "tax-foundation-arpa-eitc"
EXTRACT = REPO / "data" / "externals" / "tax-foundation-arpa-eitc.json"
# The tf_ctc_expansion family's run log: its current-law jobs are this
# family's, so the reproduction check reads them.
REPRO_LOG = HERE / "runs" / "tf_ctc_expansion__us-6.2.1.json"
REPRO_TOL = 1e-9
YEARS = tuple(range(2027, 2037))
DIST_YEAR = 2036
START = YEARS[0]
EITC = "gov.irs.credits.eitc"
MAX = f"{EITC}.max[0].amount"
PHASE_IN = f"{EITC}.phase_in_rate[0].amount"
PHASE_OUT_START = f"{EITC}.phase_out.start[0].amount"
JOINT_BONUS = f"{EITC}.phase_out.joint_bonus[0].amount"
PHASE_OUT = f"{EITC}.phase_out.rate[0].amount"
AGE_MIN = f"{EITC}.eligibility.age.min"
AGE_MIN_STUDENT = f"{EITC}.eligibility.age.min_student"
AGE_MAX = f"{EITC}.eligibility.age.max"

# Table order: option key -> Tax Foundation's label (verbatim; the
# ingest maps the label to the claim's policy).
OPTIONS = {
    "arpa_nominal": "ARPA childless EITC expansion, 2021 dollar amounts, "
    "indexed after 2027",
    "arpa_indexed": "ARPA childless EITC expansion, amounts indexed from 2021",
}
# Each option with ARPA's 2021 age rules: the attached worlds. The option
# key alone keeps current law's ages (the sensitivity).
AGE_SUFFIX = "_arpa_ages"
AGE_VARIANTS = {f"{o}{AGE_SUFFIX}": o for o in OPTIONS}
ATTACHED = {o: f"{o}{AGE_SUFFIX}" for o in OPTIONS}
WORLDS = ("baseline", *OPTIONS, *AGE_VARIANTS)

# Table 4 (sources/tax-foundation-arpa-eitc/adapter.py parse_spec; tests
# check these against the page).
RATE = 0.153
TABLE_4_2027 = {
    "arpa_nominal": {
        "earned_income_amount": 9820,
        "max": 1502,
        "single": 11610,
        "joint": 19070,
    },
    "arpa_indexed": {
        "earned_income_amount": 12310,
        "max": 1883,
        "single": 14560,
        "joint": 22020,
    },
}
TABLE_4_2036 = {
    "arpa_nominal": {
        "earned_income_amount": 11770,
        "max": 1801,
        "single": 13910,
        "joint": 22850,
    },
    "arpa_indexed": {
        "earned_income_amount": 14750,
        "max": 2257,
        "single": 17450,
        "joint": 26390,
    },
}
AMOUNT_ROUNDING = 10  # IRC 32(j)(2): indexed amounts to the nearest $10
# ARPA's 2021 childless age rules, as policyengine-us 2.2.1 holds them for
# 2021 (the upper limit there is infinite; see the module docstring).
ARPA_AGES = {AGE_MIN: 19, AGE_MIN_STUDENT: 24}
NO_UPPER_AGE = 150
# Tax Foundation's current-law reference (Table 4) and the 2026 values the
# page's prose states. PE's are read back from the baseline jobs; the 2026
# values must match (assemble() stops otherwise), the 2027 and 2036 ones are
# recorded beside Tax Foundation's.
TF_CURRENT_LAW = {
    2027: {"max": 681, "earned_income_amount": 8900, "single": 11140, "joint": 18600},
    2036: {"max": 816, "earned_income_amount": 10670, "single": 13350, "joint": 22290},
}
PAGE_2026 = {MAX: 664, PHASE_IN: 0.0765, PHASE_OUT_START: 10860, PHASE_OUT: 0.0765}
PAGE_2026_JOINT = 18140
CHILD_PATHS = tuple(
    f"{EITC}.{p}[{k}].amount"
    for k in (1, 2, 3)
    for p in ("max", "phase_in_rate", "phase_out.start", "phase_out.rate")
) + (f"{EITC}.phase_out.joint_bonus[1].amount",)
READBACK = (
    MAX,
    PHASE_IN,
    PHASE_OUT_START,
    JOINT_BONUS,
    PHASE_OUT,
    AGE_MIN,
    AGE_MIN_STUDENT,
    *CHILD_PATHS,
    "gov.irs.uprating",
)
QUINTILES = {1: "0%-20%", 2: "20%-40%", 3: "40%-60%", 4: "60%-80%", 5: "80%-100%"}


# ---------------------------------------------------------------------------
# reforms
# ---------------------------------------------------------------------------


def round_half_up(x: float, step: int) -> int:
    return int(math.floor(x / step + 0.5) * step)


def schedule(uprating: dict[int, float], option: str) -> dict[int, dict]:
    """The option's childless amounts by year: Table 4's 2027 values grown
    on factor(y) = uprating(y) / uprating(2027). The earned income amount,
    single threshold and joint bonus round to the nearest $10; the maximum
    credit is 15.3% of the earned income amount, to the dollar."""
    base = TABLE_4_2027[option]
    bonus = base["joint"] - base["single"]
    out = {}
    for y in YEARS:
        f = uprating[y] / uprating[START]
        eia = round_half_up(base["earned_income_amount"] * f, AMOUNT_ROUNDING)
        single = round_half_up(base["single"] * f, AMOUNT_ROUNDING)
        joint_bonus = round_half_up(bonus * f, AMOUNT_ROUNDING)
        out[y] = {
            "factor": f,
            "earned_income_amount": eia,
            "max": round_half_up(RATE * eia, 1),
            "single": single,
            "joint_bonus": joint_bonus,
            "joint": single + joint_bonus,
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


def _engine_values(path: str) -> dict[int, float]:
    """A current-law parameter's value at 1 January of each year, read from
    the engine in the simulation process."""
    from policyengine_core.parameters import get_parameter
    from policyengine_us.system import system

    node = get_parameter(system.parameters, path)
    return {y: float(node(f"{y}-01-01")) for y in YEARS}


def reform_from_schedule(option: str, sched: dict[int, dict]) -> dict:
    """The reform dict for an option (or its age-rule sensitivity), given
    its schedule."""
    if option not in OPTIONS and option not in AGE_VARIANTS:
        raise ValueError(f"unknown option {option!r}")
    out = {
        PHASE_IN: _from_start(RATE),
        PHASE_OUT: _from_start(RATE),
        MAX: _by_year({y: s["max"] for y, s in sched.items()}),
        PHASE_OUT_START: _by_year({y: s["single"] for y, s in sched.items()}),
        JOINT_BONUS: _by_year({y: s["joint_bonus"] for y, s in sched.items()}),
    }
    if option in AGE_VARIANTS:
        out.update({p: _from_start(v) for p, v in ARPA_AGES.items()})
        out[AGE_MAX] = _from_start(NO_UPPER_AGE)
    return out


def reform(option: str) -> dict:
    """The option's reform dict, built in the simulation process from the
    engine's uprating index."""
    base = AGE_VARIANTS.get(option, option)
    if base not in OPTIONS:
        raise ValueError(f"unknown option {option!r}")
    return reform_from_schedule(
        option, schedule(_engine_values("gov.irs.uprating"), base)
    )


# ---------------------------------------------------------------------------
# measures (simulation process)
# ---------------------------------------------------------------------------


def measures(sim, year: int, distribution: bool = False) -> dict:
    """Totals for one calendar year in one world, the parameter read-backs
    (and in 2027 the 2026 and 2021 ones), the childless EITC counts, and
    (distribution=True) the market-income quintile sums."""
    import numpy as np
    from policyengine_core.parameters import get_parameter

    y = year
    out = {}
    params = sim.tax_benefit_system.parameters
    for path in READBACK:
        out[f"param|{path}"] = float(get_parameter(params, path)(f"{y}-01-01"))
    age_max = float(get_parameter(params, AGE_MAX)(f"{y}-01-01"))
    out["param_is_inf|" + AGE_MAX] = float(math.isinf(age_max))
    out["param|" + AGE_MAX] = age_max if math.isfinite(age_max) else -1.0
    if y == START:
        for path in (MAX, PHASE_IN, PHASE_OUT_START, JOINT_BONUS, PHASE_OUT):
            out[f"param2026|{path}"] = float(get_parameter(params, path)("2026-01-01"))
        for path in (AGE_MIN, AGE_MIN_STUDENT):
            out[f"param2021|{path}"] = float(get_parameter(params, path)("2021-01-01"))
        out[f"param2021_is_inf|{AGE_MAX}"] = float(
            math.isinf(float(get_parameter(params, AGE_MAX)("2021-01-01")))
        )
    tax = sim.calculate("income_tax", y)
    eitc = sim.calculate("eitc", y)
    out["income_tax"] = tax.sum()
    out["eitc"] = eitc.sum()
    childless = sim.calculate("eitc_child_count", y).values == 0
    eligible = sim.calculate("eitc_eligible", y).values.astype(bool)
    phased_in = sim.calculate("eitc_phased_in", y).values
    maximum = sim.calculate("eitc_maximum", y).values
    reduction = sim.calculate("eitc_reduction", y).values
    entitled = eligible & (
        np.minimum(phased_in, np.maximum(0, maximum - reduction)) > 0
    )
    takes_up = sim.calculate("takes_up_eitc", y).values.astype(bool)
    paid = eitc.values > 0
    out["eitc_childless"] = eitc[childless].sum()
    out["childless_paid_units"] = eitc[childless & paid].weights.sum()
    out["childless_entitled_units"] = eitc[childless & entitled].weights.sum()
    out["childless_entitled_flag_off_units"] = eitc[
        childless & entitled & ~takes_up
    ].weights.sum()
    out["max_age"] = float(np.max(sim.calculate("age", y).values))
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
        out[f"{name}|eitc"] = eitc[mask].sum()
    return out


# ---------------------------------------------------------------------------
# jobs
# ---------------------------------------------------------------------------


def jobs() -> list[dict]:
    """50 jobs, each one fresh simulation (see the module docstring)."""
    out = []
    for world in WORLDS:
        for y in YEARS:
            job = {
                "key": f"{world}@{y}",
                "label": f"tf eitc {world} CY{y}",
                "measure": f"{STEM}:measures",
                "measure_args": {"year": y, "distribution": y == DIST_YEAR},
            }
            if world != "baseline":
                job["reform_builder"] = f"{STEM}:reform"
                job["reform_builder_args"] = {"option": world}
            out.append(job)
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


def _applies(a: dict, option: str, metric: str, bound: bool, period: int) -> bool:
    if a["options"] != "all" and option not in a["options"]:
        return False
    if metric not in a["metrics"]:
        return False
    if a.get("periods") and period not in a["periods"]:
        return False
    return a.get("rows") != "bound" or bound


def _billions(x: float) -> str:
    return f"{'-' if x < 0 else ''}${abs(x) / 1e9:,.1f}B"


def _money(x: float) -> str:
    return f"${x:,.0f}"


def _current_law(results: dict) -> dict:
    """PE's current law from the baseline jobs' read-backs: the 2026 values
    must be the page's (a mismatch stops the run); 2027 and 2036 are
    recorded beside Tax Foundation's Table 4 reference."""

    def got(y: int, path: str, prefix: str = "param") -> float:
        return results[f"baseline@{y}"]["values"][f"{prefix}|{path}"]

    for path, value in PAGE_2026.items():
        engine = got(START, path, "param2026")
        if abs(engine - value) > 1e-9:
            raise RuntimeError(f"current law {path} at 2026 = {engine}, page {value}")
    joint_2026 = got(START, PHASE_OUT_START, "param2026") + got(
        START, JOINT_BONUS, "param2026"
    )
    if joint_2026 != PAGE_2026_JOINT:
        raise RuntimeError(f"current law 2026 joint threshold {joint_2026}")
    out = {"2026_matches_page": {**PAGE_2026, "joint": PAGE_2026_JOINT}}
    for y, tf in TF_CURRENT_LAW.items():
        single = got(y, PHASE_OUT_START)
        out[str(y)] = {
            "pe": {
                "max": got(y, MAX),
                "earned_income_amount_implied": got(y, MAX) / got(y, PHASE_IN),
                "single": single,
                "joint": single + got(y, JOINT_BONUS),
                "phase_in_rate": got(y, PHASE_IN),
                "phase_out_rate": got(y, PHASE_OUT),
            },
            "tax_foundation": tf,
        }
    return out


def _check_applied(results: dict, schedules: dict) -> dict:
    """Every world's read-backs: the childless values are the schedule's
    (current law's in the baseline), the brackets with children are current
    law's, and the ages are current law's except in the ARPA-ages worlds."""
    for key, r in results.items():
        world, y = key.split("@")
        y = int(y)
        got = r["values"]
        base = results[f"baseline@{y}"]["values"]
        for path in CHILD_PATHS:
            if got[f"param|{path}"] != base[f"param|{path}"]:
                raise RuntimeError(f"{key}: {path} changed")
        if world == "baseline":
            continue
        option = AGE_VARIANTS.get(world, world)
        s = schedules[option][y]
        want = {
            MAX: s["max"],
            PHASE_OUT_START: s["single"],
            JOINT_BONUS: s["joint_bonus"],
            PHASE_IN: RATE,
            PHASE_OUT: RATE,
        }
        if world in AGE_VARIANTS:
            want.update(ARPA_AGES)
            want[AGE_MAX] = NO_UPPER_AGE
            if got["max_age"] >= NO_UPPER_AGE:
                raise RuntimeError(f"{key}: data max age {got['max_age']}")
        else:
            for path in (AGE_MIN, AGE_MIN_STUDENT, AGE_MAX):
                want[path] = base[f"param|{path}"]
        for path, value in want.items():
            if abs(got[f"param|{path}"] - value) > 1e-9:
                raise RuntimeError(f"{key}: {path} = {got[f'param|{path}']}, {value}")
    engine_2021 = results[f"baseline@{START}"]["values"]
    for path, value in ARPA_AGES.items():
        if engine_2021[f"param2021|{path}"] != value:
            raise RuntimeError(f"engine 2021 {path} != ARPA {value}")
    if engine_2021[f"param2021_is_inf|{AGE_MAX}"] != 1.0:
        raise RuntimeError("engine 2021 EITC age maximum is not unlimited")
    return {
        option: {
            "pe_2036": {k: s[DIST_YEAR][k] for k in TABLE_4_2036[option]},
            "table_4_2036": TABLE_4_2036[option],
            "pe_2027": {k: s[START][k] for k in TABLE_4_2027[option]},
            "table_4_2027": TABLE_4_2027[option],
        }
        for option, s in schedules.items()
    }


def _reproduce(results: dict) -> dict:
    """The current-law jobs against tf_ctc_expansion's (same bundle and
    measure): income_tax each year and the 2036 quintile after-tax income."""
    theirs = {j["key"]: j["values"] for j in json.loads(REPRO_LOG.read_text())["jobs"]}
    worst = 0.0
    keys = [(f"baseline@{y}", "income_tax") for y in YEARS] + [
        (f"baseline@{DIST_YEAR}", f"{g}|after_tax_income")
        for g in (*(f"q{k}" for k in QUINTILES), "total")
    ]
    for key, field in keys:
        mine, ref = results[key]["values"][field], theirs[key][field]
        rel = abs(mine - ref) / abs(ref)
        worst = max(worst, rel)
        if rel > REPRO_TOL:
            raise RuntimeError(f"{key} {field}: {mine} vs tf_ctc_expansion {ref}")
    return {
        "family": "tf_ctc_expansion",
        "compared": [f"{k} {f}" for k, f in keys],
        "max_rel_diff": worst,
    }


def assemble(results: dict[str, dict]) -> tuple[list[dict], dict]:
    """Rows in the campaign JSONL schema and the run log, from job results
    keyed as jobs() keys them."""
    missing = sorted({j["key"] for j in jobs()} - set(results))
    if missing:
        raise RuntimeError(f"jobs missing from results: {missing}")
    ordered = [results[j["key"]] for j in jobs()]
    unfinished = [r["key"] for r in ordered if not r.get("finished_at")]
    if unfinished:
        raise RuntimeError(f"jobs with no finish time: {unfinished}")
    prov = provenance(ordered)
    current_law = _current_law(results)
    uprating = {
        y: results[f"baseline@{y}"]["values"]["param|gov.irs.uprating"] for y in YEARS
    }
    schedules = {o: schedule(uprating, o) for o in OPTIONS}
    applied = _check_applied(results, schedules)
    repro = _reproduce(results)

    def v(world: str, y: int, key: str) -> float:
        return results[f"{world}@{y}"]["values"][key]

    scored = (*OPTIONS, *AGE_VARIANTS)
    revenue = {
        w: {y: v(w, y, "income_tax") - v("baseline", y, "income_tax") for y in YEARS}
        for w in scored
    }
    groups = [*(f"q{k}" for k in QUINTILES), "total"]
    for w in scored:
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
        for w in scored
    }
    counts = {
        w: {
            y: {
                k: v(w, y, k)
                for k in (
                    "eitc",
                    "eitc_childless",
                    "childless_paid_units",
                    "childless_entitled_units",
                    "childless_entitled_flag_off_units",
                )
            }
            for y in (START, DIST_YEAR)
        }
        for w in WORLDS
    }

    externals = json.loads(EXTRACT.read_text())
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

    cl = current_law
    pe_cl_2027, pe_cl_2036 = cl["2027"]["pe"], cl["2036"]["pe"]

    def tf_year(option: str, y: int) -> float:
        return by_cell[(OPTIONS[option], "revenue_change", y, None, None)]["value"]

    def measured(option: str) -> dict:
        s27, s36 = schedules[option][START], schedules[option][DIST_YEAR]
        t36 = TABLE_4_2036[option]
        attached = ATTACHED[option]
        base = counts["baseline"][START]
        opt = counts[attached][START]
        sens = counts[option][START]  # current law's ages
        return {
            "factor_2036": f"{s36['factor']:.4f}",
            "max_2027": _money(s27["max"]),
            "eia_2027": _money(s27["earned_income_amount"]),
            "single_2027": _money(s27["single"]),
            "joint_2027": _money(s27["joint"]),
            "max_2036": _money(s36["max"]),
            "eia_2036": _money(s36["earned_income_amount"]),
            "single_2036": _money(s36["single"]),
            "joint_2036": _money(s36["joint"]),
            "tf_max_2036": _money(t36["max"]),
            "tf_eia_2036": _money(t36["earned_income_amount"]),
            "tf_single_2036": _money(t36["single"]),
            "tf_joint_2036": _money(t36["joint"]),
            "tf_factor_2036": (
                f"{t36['earned_income_amount'] / TABLE_4_2027[option]['earned_income_amount']:.4f}"
            ),
            "pe_cl_bonus_2027": _money(pe_cl_2027["joint"] - pe_cl_2027["single"]),
            "bonus_shift_2027": _money(
                TABLE_4_2027[option]["joint"]
                - TABLE_4_2027[option]["single"]
                - (pe_cl_2027["joint"] - pe_cl_2027["single"])
            ),
            "pe_cl_max_2027": _money(pe_cl_2027["max"]),
            "pe_cl_single_2027": _money(pe_cl_2027["single"]),
            "pe_cl_joint_2027": _money(pe_cl_2027["joint"]),
            "pe_cl_max_2036": _money(pe_cl_2036["max"]),
            "pe_cl_single_2036": _money(pe_cl_2036["single"]),
            "pe_cl_joint_2036": _money(pe_cl_2036["joint"]),
            "paid_base_2027": f"{base['childless_paid_units'] / 1e6:,.1f} million",
            "paid_2027": f"{opt['childless_paid_units'] / 1e6:,.1f} million",
            "entitled_2027": f"{opt['childless_entitled_units'] / 1e6:,.1f} million",
            "takeup_2027": (
                f"{100 * opt['childless_paid_units'] / opt['childless_entitled_units']:.0f}%"
            ),
            "paid_cl_ages_2027": f"{sens['childless_paid_units'] / 1e6:,.1f} million",
            "cl_ages_total": _billions(sum(revenue[option].values())),
            "pe_first": _billions(revenue[attached][START]),
            "pe_last": _billions(revenue[attached][DIST_YEAR]),
            "tf_first": _billions(1e9 * tf_year(option, START)),
            "tf_last": _billions(1e9 * tf_year(option, DIST_YEAR)),
            "cpi_factor": f"{uprating[DIST_YEAR] / uprating[START]:.4f}",
            "cl_threshold_factor": (
                f"{pe_cl_2036['single'] / pe_cl_2027['single']:.2f}"
            ),
            "entitled_base_2027": (
                f"{counts['baseline'][START]['childless_entitled_units'] / 1e6:,.1f} million"
            ),
            "entitled_base_2036": (
                f"{counts['baseline'][DIST_YEAR]['childless_entitled_units'] / 1e6:,.1f} million"
            ),
            "total": _billions(sum(revenue[attached].values())),
        }

    construction = _constructions(results, schedules)
    notes = _annotations()
    computed_at = max(r["finished_at"] for r in ordered)
    rows = []
    for option, label in OPTIONS.items():
        fields = measured(option)
        attached = ATTACHED[option]
        cells = [(y, None, None) for y in YEARS]
        cells.append((YEARS[-1], "2027-2036", None))
        cells += [(DIST_YEAR, None, q) for q in (*QUINTILES.values(), "Total")]
        for period, window, group in cells:
            metric = "pct_change_after_tax_income" if group else "revenue_change"
            ext = by_cell[(label, metric, period, window, group)]
            bound = ext["status"] == "suppressed"
            if group:
                g = "total" if group == "Total" else f"q{_q(group)}"
                # + 0.0: a quintile with no change is 0.0, not -0.0
                value = round(distribution[attached][g], 6) + 0.0
                variant = f"{distribution[option][g] + 0.0:+.3f}%"
            elif window:
                value = float(round(sum(revenue[attached].values())))
                variant = _billions(sum(revenue[option].values()))
            else:
                value = float(round(revenue[attached][period]))
                variant = _billions(revenue[option][period])
            extra = dict(fields, cl_ages_variant=variant)
            if bound:
                verbatim = ext["value_verbatim"]
                inside = 0 < value < 0.05
                where = "inside" if inside else "outside"
                if value == 0:  # rounds to zero at the staged precision
                    where = "at the zero edge of"
                extra.update(verbatim=verbatim, pe=value, inside=where)
            anns = [
                a["text"].format(**extra)
                for a in notes
                if _applies(a, option, metric, bound, period)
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
        "current_law": current_law,
        "schedule_check": applied,
        "reproduction_check": repro,
        "uprating": uprating,
        "schedules": schedules,
        "revenue_unrounded": revenue,
        "revenue_totals": {w: sum(r.values()) for w, r in revenue.items()},
        "distribution_pct": distribution,
        "childless_counts": counts,
        "max_age": {w: max(v(w, y, "max_age") for y in YEARS) for w in WORLDS},
        "jobs": [{k: x for k, x in r.items()} for r in ordered],
        "rows": [
            {"pe_value": r["pe_value"], "match": r["external_claim_match"]}
            for r in rows
        ],
    }
    return rows, meta


def _q(label: str) -> int:
    return next(k for k, v in QUINTILES.items() if v == label)


def _constructions(results: dict, schedules: dict) -> dict[str, str]:
    """Each option's construction text, with the values the run applied."""

    def applied(world: str, y: int, path: str) -> float:
        return results[f"{world}@{y}"]["values"][f"param|{path}"]

    def money(x: float) -> str:
        return f"{x:,.0f}"

    out = {}
    for option, world in ATTACHED.items():
        s27, s36 = schedules[option][START], schedules[option][DIST_YEAR]
        out[option] = (
            f"{PHASE_IN} and {PHASE_OUT} 0.0765 -> 0.153 from 2027; {MAX}, "
            f"{PHASE_OUT_START} and {JOINT_BONUS} set year by year from Table "
            f"4's 2027 values grown from 2028 on gov.irs.uprating relative to "
            f"2027 (2027: max {money(applied('baseline', START, MAX))} -> "
            f"{money(applied(world, START, MAX))}, earned income amount "
            f"{money(s27['earned_income_amount'])}, thresholds "
            f"{money(applied('baseline', START, PHASE_OUT_START))} -> "
            f"{money(applied(world, START, PHASE_OUT_START))} single, joint "
            f"bonus {money(applied('baseline', START, JOINT_BONUS))} -> "
            f"{money(applied(world, START, JOINT_BONUS))}; 2036: max "
            f"{money(applied('baseline', DIST_YEAR, MAX))} -> "
            f"{money(applied(world, DIST_YEAR, MAX))}, earned income amount "
            f"{money(s36['earned_income_amount'])}, thresholds "
            f"{money(applied('baseline', DIST_YEAR, PHASE_OUT_START))} -> "
            f"{money(applied(world, DIST_YEAR, PHASE_OUT_START))} single, joint "
            f"bonus {money(applied('baseline', DIST_YEAR, JOINT_BONUS))} -> "
            f"{money(applied(world, DIST_YEAR, JOINT_BONUS))}); ARPA's 2021 "
            f"age rules: {AGE_MIN} {money(applied('baseline', START, AGE_MIN))} "
            f"-> {money(applied(world, START, AGE_MIN))}, {AGE_MIN_STUDENT} "
            f"{money(applied('baseline', START, AGE_MIN_STUDENT))} -> "
            f"{money(applied(world, START, AGE_MIN_STUDENT))}, {AGE_MAX} 64 -> "
            "no limit; brackets with qualifying children unchanged"
        )
    return out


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

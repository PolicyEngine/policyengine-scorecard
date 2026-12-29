"""PolicyEngine counterparts for the Autumn Budget 2025 measures (#136, tranche 3).

For every registry measure in `data/uk/ab2025_measures.json` the certified
engine can express (a `pe_reform_delta`, a `pe_baseline_modifier`, or a
package of such measures), run the managed policyengine-uk simulation on the
certified populace-uk bundle and write one artifact per (measure, year) with
the two worlds' aggregates: head variables, government tax and spending,
household net income, the income distribution by decile and vigintile
(person-weighted, fixed in the baseline world), poverty counts on the
moving relative line, the fixed relative line and the absolute line, and
the affected population. Values are weighted COUNTS and GBP SUMS; every
rate, mean and share is derived downstream (stage_uk_ab2025) from these.

Worlds. A measure the certified world already contains (`construction:
reversal_on_certified_world`) is scored as current law MINUS the
pre-Budget world PE executes by applying `pe_baseline_modifier`; a
measure or option not in the certified world is scored as current law
PLUS `pe_reform_delta` MINUS current law. `effect = reform - baseline`
in both cases, so a positive effect on a tax head is a yield and a
positive effect on a benefit head is a cost. A package
(`package_of_registry_measures`) composes its components' modifiers or
deltas into one world.

Offline and pinned. Hugging Face offline mode is forced before the
engine is imported; the cached artifact is hashed against
`data/uk/certified_bundle.json` before any simulation and again after
every one; the installed engine must be the bundle's declared version.
No digest, no run.

    PYTHONPATH=. .venv-pe289m/bin/python pipeline/compute_uk_ab2025.py --dry-run
    PYTHONPATH=. .venv-pe289m/bin/python pipeline/compute_uk_ab2025.py \\
        --measures ab2025__uc_child_element_remove_two_child_limit --years 2026
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.metadata
import importlib.util
import json
import os
import re
import sys
import time
from functools import lru_cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = ROOT / "data" / "uk" / "ab2025_measures.json"
CERTIFIED = ROOT / "data" / "uk" / "certified_bundle.json"
OUTPUT_DIR = ROOT / "results" / "uk" / "ab2025"
YEARS = (2026, 2027, 2028, 2029, 2030)
WINDOW_END = "2035-12-31"
# The distribution block: person-weighted groups of the BASELINE world's
# equivalised HBAI household net income, held fixed for the reform world.
INCOME_AXES = {
    "bhc": "equiv_hbai_household_net_income",
    "ahc": "equiv_hbai_household_net_income_ahc",
}
POVERTY_FLAGS = {
    "relative_60_median_moving": {
        "ahc": "in_relative_poverty_ahc",
        "bhc": "in_relative_poverty_bhc",
    },
    "absolute": {"ahc": "in_poverty_ahc", "bhc": "in_poverty_bhc"},
}
THRESHOLDS = (0.0, 0.01, 0.05)


def configure_offline() -> None:
    for k in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE"):
        os.environ[k] = "1"
    # The certified artifact is opened read-only by every simulation; HDF5's
    # advisory file lock makes a concurrent reader (a hash, a copy, another
    # run's preflight) abort this one with errno 35, which killed a run
    # after 12 measures. The artifact's integrity is asserted by sha256
    # before and after every simulation, not by the lock.
    os.environ.setdefault("HDF5_USE_FILE_LOCKING", "FALSE")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_registry() -> dict[str, dict]:
    reg = json.loads(REGISTRY.read_text())
    return {m["measure_key"]: m for m in reg["measures"]}


# --- reform dictionaries -------------------------------------------------------


def _windows(
    value, *, years: list[int] | tuple[int, ...] | None = None
) -> list[tuple[str, object]]:
    """A registry value -> [(period, value)]. Scalars cover the whole run
    window; year-keyed maps cover each calendar year; date-keyed maps run
    from each date to the day before the next."""
    years = YEARS if years is None else years
    if not isinstance(value, dict):
        return [(f"{years[0]}-01-01.{WINDOW_END}", value)]
    keys = sorted(value)
    out = []
    for i, k in enumerate(keys):
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.\d{4}-\d{2}-\d{2}", k):
            start, end = k.split(".")
            if dt.date.fromisoformat(start) > dt.date.fromisoformat(end):
                raise ValueError(f"reversed period window {k!r}")
            out.append((k, value[k]))
        elif re.fullmatch(r"\d{4}", k):
            out.append((f"{k}-01-01.{k}-12-31", value[k]))
        elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", k):
            if i + 1 < len(keys):
                nxt = dt.date.fromisoformat(keys[i + 1]) - dt.timedelta(days=1)
                end = nxt.isoformat()
            else:
                end = WINDOW_END
            out.append((f"{k}.{end}", value[k]))
        else:
            raise ValueError(f"unparseable period key {k!r}")
    return out


# A registry null means "no limit" (the pre-Budget salary-sacrifice cap, the
# two-child limit's child count under current law). policyengine-core has no
# infinity in a reform dict, so a null executes as this finite sentinel, and
# every artifact records where it was used.
NO_LIMIT = 1e100


def reform_dict(
    spec: dict, *, years: list[int] | tuple[int, ...] | None = None
) -> tuple[dict, list[str]]:
    """(policyengine-core reform dict, paths where a null executed as
    NO_LIMIT) from a registry parameter map."""
    out: dict = {}
    sentinels: list[str] = []
    for path, value in spec.items():
        windows = _windows(value, years=years)
        if any(v is None for _, v in windows):
            sentinels.append(path)
        out[path] = {period: (NO_LIMIT if v is None else v) for period, v in windows}
    return out, sentinels


class NotExecutable(Exception):
    """A registry entry with nothing to execute BY DESIGN (a partial measure
    whose expressible leg is not a parameter, a package with no executable
    component): listed, never confused with a malformed entry, which raises
    ValueError."""


def _merge_reform(into: dict, add: dict, key: str, what: str) -> None:
    for path, periods in add.items():
        if path in into and into[path] != periods:
            raise ValueError(
                f"{key}: component {what} sets {path} differently from another component"
            )
        into[path] = periods


# From 2.146.1 policyengine-uk holds these National Insurance values as brackets
# of marginal-rate scales. The registries keep the path they were written with:
# results are bound to a registry's SHA-256, and earlier engines, which have no
# scales, run the same registries.
_NATIONAL_INSURANCE = "gov.hmrc.national_insurance."
NATIONAL_INSURANCE_SCALE_PATHS = {
    _NATIONAL_INSURANCE + registry_path: _NATIONAL_INSURANCE + scale_path
    for registry_path, scale_path in {
        "class_1.rates.employee.main": "class_1.employee_scale[1].rate",
        "class_1.rates.employee.additional": "class_1.employee_scale[2].rate",
        "class_1.thresholds.primary_threshold": "class_1.employee_scale[1].threshold",
        "class_1.thresholds.upper_earnings_limit": "class_1.employee_scale[2].threshold",
        "class_1.rates.employer": "class_1.employer_scale[1].rate",
        "class_1.thresholds.secondary_threshold": "class_1.employer_scale[1].threshold",
        "class_4.rates.main": "class_4.contribution_scale[1].rate",
        "class_4.rates.additional": "class_4.contribution_scale[2].rate",
        "class_4.thresholds.lower_profits_limit": "class_4.contribution_scale[1].threshold",
        "class_4.thresholds.upper_profits_limit": "class_4.contribution_scale[2].threshold",
    }.items()
}


@lru_cache(maxsize=1)
def engine_has_national_insurance_scales() -> bool:
    """Whether the installed policyengine-uk holds the scales: looks for a
    scale's file, without importing the engine or comparing version strings."""
    engine = importlib.util.find_spec("policyengine_uk")
    if engine is None:
        return False
    scale_file = "parameters/gov/hmrc/national_insurance/class_1/employee_scale.yaml"
    return any(
        (Path(package) / scale_file).is_file()
        for package in engine.submodule_search_locations or ()
    )


def engine_parameter_path(path: str) -> str:
    """The path at which the installed engine holds a registry's parameter."""
    scale_path = NATIONAL_INSURANCE_SCALE_PATHS.get(path)
    if scale_path is None or not engine_has_national_insurance_scales():
        return path
    return scale_path


def _resolve_parameter(params, path: str):
    path = engine_parameter_path(path)
    node = params
    for part in path.split("."):
        m = re.fullmatch(r"(.+)\[(\d+)\]", part)
        node = (
            getattr(node, m.group(1)).brackets[int(m.group(2))]
            if m
            else getattr(node, part)
        )
    return node


def engine_resolver():
    """path, date -> the certified engine's parameter value (None: no such path)."""
    import policyengine_uk

    params = policyengine_uk.CountryTaxBenefitSystem().parameters

    def resolve(path: str, date: str):
        try:
            node = _resolve_parameter(params, path)
        except AttributeError:
            return None
        return node(date)

    return resolve


def _candidate_dates(
    period: str, *, years: list[int] | tuple[int, ...] | None = None
) -> list[str]:
    """The dates within a delta window, clipped to the run's years, at which
    a restatement of current law is looked for: 1 January, 6 April and
    31 December of each year the window touches."""
    start, end = period.split(".")
    out = []
    for y in YEARS if years is None else years:
        for d in (f"{y}-01-01", f"{y}-04-06", f"{y}-12-31"):
            if start <= d <= end:
                out.append(d)
    return out


def world_coverage_gaps(
    index: dict[str, dict], *, years: list[int] | tuple[int, ...] | None = None
) -> list[str]:
    """The mirror of reversal_delta_mismatches, and engine-free: a year-keyed
    pe_baseline_modifier (or a mixed construction's year-keyed delta) that
    stops before the run ends makes that world revert to current law in the
    later years, so the two worlds coincide there and a zero is asserted for
    a measure whose effect may persist (the plan-2 student loan freeze ended in
    2029 while its effect runs on). Every year-keyed path of an executed world
    must cover each run year from its first covered year to the last, unless
    the registry records the effect's end (``effect_ends_fy``)."""
    years = YEARS if years is None else years
    runnable = {
        k for k, w in computable(index, years=years).items() if "alias_of" not in w
    }
    keys = set(runnable)
    for k in runnable:
        if index[k].get("construction") == "package_of_registry_measures":
            keys |= set(index[k]["package_of"])
    out = []
    for key in sorted(keys):
        m = index[key]
        fields = ["pe_baseline_modifier"]
        if (
            m.get("pe_baseline_modifier")
            and m.get("construction") != "reversal_on_certified_world"
        ):
            fields.append(
                "pe_reform_delta"
            )  # a mixed construction executes its delta too
        ends = m.get("effect_ends_fy")
        last = int(ends[:4]) if ends else years[-1]
        for field in fields:
            for path, value in (m.get(field) or {}).items():
                covered = set()
                for period, _ in _windows(value, years=years):
                    start, end = period.split(".")
                    covered |= set(range(int(start[:4]), int(end[:4]) + 1))
                run = [y for y in years if y in covered]
                if not run:
                    continue
                missing = [y for y in years if run[0] <= y <= last and y not in covered]
                if missing:
                    out.append(
                        f"{key}: {field} {path} stops before the run ends (no value for "
                        f"{missing}): that world reverts to current law there and would "
                        "assert a zero; extend it, or record effect_ends_fy"
                    )
    return out


def reversal_delta_mismatches(
    index: dict[str, dict], resolve, *, years: list[int] | tuple[int, ...] | None = None
) -> list[str]:
    """A reversal executes its pe_baseline_modifier as the baseline world and
    current law as the reform world, so a pe_reform_delta on a reversal is
    documentation of the announced values and MUST restate current law: at
    some date of each delta window within the run, the certified engine must
    hold the delta's value. "Some date", deliberately, not every date: a
    delta records the announced level at commencement, and current law may
    uprate it later in the same window (the surcharge's band amounts rise by
    CPI from April 2029 while the delta records the 2028 schedule), which is
    a restatement, not a dropped leg. A delta the engine never holds is a reform leg
    the reversal would drop silently — a measure mislabelled
    reversal_on_certified_world — so it is refused before any simulation.
    `resolve(path, date)` is the engine (or a stub); None: no such path."""
    out = []
    for key, m in sorted(index.items()):
        if m.get("construction") != "reversal_on_certified_world":
            continue
        for path, value in (m.get("pe_reform_delta") or {}).items():
            for period, v in _windows(value, years=years):
                want = float("inf") if v is None else v
                seen = []
                for d in _candidate_dates(period, years=years):
                    live = resolve(path, d)
                    if live is None:
                        seen = None
                        break
                    if isinstance(want, bool) or not isinstance(want, (int, float)):
                        same = live == want
                    else:
                        lv = float(live)
                        same = lv == float(want) or abs(lv - float(want)) <= 1e-9 * max(
                            1.0, abs(float(want))
                        )
                    if same:
                        break
                    seen.append(f"{d}: {live}")
                else:
                    out.append(
                        f"{key}: reversal delta {path} = {v} is not current law at any "
                        f"date of {period} ({'; '.join(seen)}): a reform leg would be "
                        "dropped silently"
                    )
                    continue
                if seen is None:
                    out.append(f"{key}: reversal delta path {path} does not resolve")
    return out


def worlds_for(
    measure: dict,
    index: dict[str, dict],
    *,
    years: list[int] | tuple[int, ...] | None = None,
) -> dict:
    """{'construction', 'baseline_reform', 'reform_reform', 'components'}:
    the reform dicts the baseline and reform worlds execute (None = the
    certified world as served)."""
    key = measure["measure_key"]
    construction = str(measure.get("construction") or "")
    if construction.startswith("same_lever_as_"):
        target = construction.removeprefix("same_lever_as_")
        return {"alias_of": target}
    if construction == "package_of_registry_measures":
        comps = measure.get("package_of")
        if isinstance(comps, str):
            # the Budget's totals describe their composition in words (every
            # announced measure), not as registry keys: nothing to execute
            raise NotExecutable(
                f"{key}: package_of is a description, not a list of measure keys"
            )
        if not isinstance(comps, list) or not comps:
            raise ValueError(f"{key}: package_of is not a list of measure keys")
        merged_mod: dict = {}
        merged_delta: dict = {}
        sentinels: list[str] = []
        for c in comps:
            if c not in index:
                raise ValueError(f"{key}: package_of names an unknown measure {c!r}")
            w = worlds_for(index[c], index, years=years)
            if "alias_of" in w:
                w = worlds_for(index[w["alias_of"]], index, years=years)
            if w.get("baseline_reform"):
                _merge_reform(merged_mod, w["baseline_reform"], key, c)
            if w.get("reform_reform"):
                _merge_reform(merged_delta, w["reform_reform"], key, c)
            sentinels += w.get("sentinels", [])
        # a package whose components reverse (modifier) AND apply (delta)
        # executes two modified worlds: the reversed baseline and the applied
        # reform, so its effect is the sum of both sides (run_measure's mixed
        # path); nothing is merged into one world
        if not merged_mod and not merged_delta:
            raise NotExecutable(f"{key}: no component has an executable leg")
        return {
            "construction": construction,
            "baseline_reform": merged_mod or None,
            "reform_reform": merged_delta or None,
            "components": comps,
            "sentinels": sorted(set(sentinels)),
        }
    modifier = measure.get("pe_baseline_modifier")
    delta = measure.get("pe_reform_delta")
    if construction == "reversal_on_certified_world":
        if not modifier:
            raise ValueError(f"{key}: reversal without pe_baseline_modifier")
        # a delta here is NOT executed: the reform world of a reversal is
        # current law, which already contains the announced values; that the
        # delta restates them is checked against the engine before any run
        # (reversal_delta_mismatches), never assumed
        rd, sent = reform_dict(modifier, years=years)
        return {
            "construction": construction,
            "baseline_reform": rd,
            "reform_reform": None,
            "components": [key],
            "sentinels": sent,
        }
    if modifier and delta:
        # a variant scored against a modified pre-Budget path (the two-year
        # threshold freeze): the modifier is the BASELINE world and the delta
        # the REFORM world, both executed on the certified world; neither is
        # current law, so both are simulated
        mod, s1 = reform_dict(modifier, years=years)
        rd, s2 = reform_dict(delta, years=years)
        return {
            "construction": construction or "delta_on_modified_baseline",
            "baseline_reform": mod,
            "reform_reform": rd,
            "components": [key],
            "sentinels": sorted(set(s1) | set(s2)),
        }
    if delta:
        rd, sent = reform_dict(delta, years=years)
        return {
            "construction": construction or "forward_delta_on_certified_world",
            "baseline_reform": None,
            "reform_reform": rd,
            "components": [key],
            "sentinels": sent,
        }
    if measure["computability"] in ("expressible", "partial"):
        raise NotExecutable(f"{key}: no pe_reform_delta or pe_baseline_modifier")
    raise ValueError(f"{key}: not expressible")


def computable(
    index: dict[str, dict], *, years: list[int] | tuple[int, ...] | None = None
) -> dict[str, dict]:
    """Executable worlds for every expressible or partial measure. A measure
    with nothing to execute by design is left out (see not_computable); a
    malformed entry raises — the two are never one list."""
    out = {}
    for key, m in index.items():
        if m["computability"] not in ("expressible", "partial"):
            continue
        try:
            out[key] = worlds_for(m, index, years=years)
        except NotExecutable:
            continue
    return out


def not_computable(
    index: dict[str, dict], *, years: list[int] | tuple[int, ...] | None = None
) -> dict[str, str]:
    """measure -> why it has nothing to execute (by design)."""
    out = {}
    for key, m in index.items():
        if m["computability"] not in ("expressible", "partial"):
            continue
        try:
            worlds_for(m, index, years=years)
        except NotExecutable as e:
            out[key] = str(e).split(": ", 1)[1]
    return out


# --- the certified world -------------------------------------------------------


def preflight() -> dict:
    configure_offline()
    import policyengine as pe
    from huggingface_hub import hf_hub_download

    cert = json.loads(CERTIFIED.read_text())
    bundle = dict(pe.uk.uk_latest.release_bundle)
    if bundle.get("certified_data_build_id") != cert["revision"]:
        raise SystemExit(
            f"managed harness serves {bundle.get('certified_data_build_id')}, the "
            f"certified bundle is {cert['revision']} — not the same world"
        )
    installed = importlib.metadata.version("policyengine-uk")
    want = next(
        s["specifier"].lstrip("=")
        for s in cert["compatible_model_packages"]
        if s["name"] == "policyengine-uk"
    )
    if installed != want:
        raise SystemExit(
            f"policyengine-uk {installed} installed; the bundle declares =={want}"
        )
    cached = Path(
        hf_hub_download(
            repo_id=cert["repo_id"],
            repo_type="dataset",
            filename=cert["artifact"],
            revision=cert["revision"],
            local_files_only=True,
        )
    )
    digest = sha256_file(cached)
    if digest != cert["sha256"]:
        raise SystemExit(
            f"cached artifact sha256 {digest} != certified {cert['sha256']}"
        )
    return {
        "artifact": cached,
        "sha256": digest,
        "revision": cert["revision"],
        "repo_id": cert["repo_id"],
        "engine_version": installed,
    }


def build_sim(reform: dict | None):
    import policyengine as pe

    return (
        pe.uk.managed_microsimulation()
        if reform is None
        else pe.uk.managed_microsimulation(reform=reform)
    )


# --- aggregates -----------------------------------------------------------------


def _arr(series) -> np.ndarray:
    return np.asarray(getattr(series, "values", series), dtype=float)


def _weighted_quantile_groups(x: np.ndarray, w: np.ndarray, n: int) -> np.ndarray:
    """Group index 1..n by weighted quantiles of x (weights w)."""
    order = np.argsort(x, kind="stable")
    cw = np.cumsum(w[order])
    cw = cw / cw[-1]
    ranks = np.minimum((cw * n).astype(int) + 1, n)
    groups = np.empty_like(ranks)
    groups[order] = ranks
    return groups


def _weighted_median(x: np.ndarray, w: np.ndarray) -> float:
    order = np.argsort(x, kind="stable")
    cw = np.cumsum(w[order])
    return float(x[order][np.searchsorted(cw, cw[-1] / 2.0)])


def household_frame(sim, year: int, head_variables: list[str]) -> dict:
    """Everything the distribution and poverty blocks need, at household
    level, for one world and year."""
    hni = sim.calculate("household_net_income", year, map_to="household")
    w = np.asarray(hni.weights, dtype=float)
    frame = {
        "weight": w,
        "people": _arr(
            sim.calculate("household_count_people", year, map_to="household")
        ),
        "children": _arr(sim.calculate("is_child", year, map_to="household")),
        "hni": _arr(hni),
        "equiv_bhc": _arr(sim.calculate(INCOME_AXES["bhc"], year, map_to="household")),
        "equiv_ahc": _arr(sim.calculate(INCOME_AXES["ahc"], year, map_to="household")),
        "gov_tax": _arr(sim.calculate("gov_tax", year, map_to="household")),
        "gov_spending": _arr(sim.calculate("gov_spending", year, map_to="household")),
        "heads": {
            v: _arr(sim.calculate(v, year, map_to="household")) for v in head_variables
        },
        "poverty": {},
    }
    for line, by_basis in POVERTY_FLAGS.items():
        for basis, var in by_basis.items():
            frame["poverty"][f"{line}_{basis}"] = _arr(
                sim.calculate(var, year, map_to="household")
            ).astype(bool)
    return frame


def totals(frame: dict) -> dict:
    w = frame["weight"]
    out = {
        "households": float(w.sum()),
        "people": float((w * frame["people"]).sum()),
        "children": float((w * frame["children"]).sum()),
        "household_net_income": float((w * frame["hni"]).sum()),
        "gov_tax": float((w * frame["gov_tax"]).sum()),
        "gov_spending": float((w * frame["gov_spending"]).sum()),
        "heads": {v: float((w * a).sum()) for v, a in frame["heads"].items()},
    }
    return out


def poverty_block(base: dict, ref: dict) -> dict:
    """Weighted persons and children in poverty in each world, on the
    moving relative line (the engine's flags), the absolute line, and a
    relative line FIXED at 60% of the baseline world's person-weighted
    median equivalised income (the fixed-line convention UKMOD, IPPR and
    the campaign's two-child runs use)."""
    out = {}
    for key in base["poverty"]:
        for name, fr in (("baseline", base), ("reform", ref)):
            m = fr["poverty"][key]
            out[f"{key}__{name}"] = {
                "people": float((fr["weight"] * fr["people"])[m].sum()),
                "children": float((fr["weight"] * fr["children"])[m].sum()),
            }
    for basis in ("bhc", "ahc"):
        x = base[f"equiv_{basis}"]
        pw = base["weight"] * base["people"]
        line = 0.6 * _weighted_median(x, pw)
        for name, fr in (("baseline", base), ("reform", ref)):
            m = fr[f"equiv_{basis}"] < line
            out[f"relative_60_median_fixed_at_baseline_{basis}__{name}"] = {
                "people": float((fr["weight"] * fr["people"])[m].sum()),
                "children": float((fr["weight"] * fr["children"])[m].sum()),
                "line_gbp_year": line,
            }
    return out


def distribution_block(base: dict, ref: dict) -> dict:
    """Per income group (baseline-world, person-weighted): weighted
    households and people, the sum of household net income in each
    world, and the weighted count of households gaining / losing more
    than each threshold of their baseline household net income."""
    out = {}
    d_hni = ref["hni"] - base["hni"]
    rel = np.divide(
        d_hni, np.abs(base["hni"]), out=np.zeros_like(d_hni), where=base["hni"] != 0
    )
    undefined = base["hni"] == 0  # no baseline income: relative change undefined
    for basis in ("bhc", "ahc"):
        for n, label in ((10, "decile"), (20, "vigintile")):
            groups = _weighted_quantile_groups(
                base[f"equiv_{basis}"], base["weight"] * base["people"], n
            )
            rows = []
            for g in range(1, n + 1):
                m = groups == g
                w = base["weight"][m]
                row = {
                    "group": g,
                    "households": float(w.sum()),
                    "people": float((w * base["people"][m]).sum()),
                    "hni_baseline": float((w * base["hni"][m]).sum()),
                    "hni_reform": float((w * ref["hni"][m]).sum()),
                }
                for t in THRESHOLDS:
                    row[f"gaining_over_{t:g}"] = float(w[rel[m] > t].sum())
                    row[f"losing_over_{t:g}"] = float(w[rel[m] < -t].sum())
                row["undefined_change"] = float(w[undefined[m]].sum())
                rows.append(row)
            out[f"{basis}_{label}"] = rows
    all_w = base["weight"]
    out["all"] = {
        "households": float(all_w.sum()),
        "people": float((all_w * base["people"]).sum()),
        "hni_baseline": float((all_w * base["hni"]).sum()),
        "hni_reform": float((all_w * ref["hni"]).sum()),
        **{f"gaining_over_{t:g}": float(all_w[rel > t].sum()) for t in THRESHOLDS},
        **{f"losing_over_{t:g}": float(all_w[rel < -t].sum()) for t in THRESHOLDS},
        "undefined_change": float(all_w[undefined].sum()),
    }
    return out


def affected_block(base: dict, ref: dict) -> dict | None:
    if not base["heads"]:
        return None  # no head variables: an affected population is undefined
    changed = np.zeros(len(base["weight"]), dtype=bool)
    for v in base["heads"]:
        changed |= ~np.isclose(base["heads"][v], ref["heads"][v], rtol=0, atol=0.5)
    return {
        "households": float(base["weight"][changed].sum()),
        "people": float((base["weight"] * base["people"])[changed].sum()),
        "children": float((base["weight"] * base["children"])[changed].sum()),
    }


# --- the run --------------------------------------------------------------------


def run_measure(
    key: str,
    worlds: dict,
    measure: dict,
    years: list[int],
    base_frames: dict,
    pre: dict,
    run_id: str,
    out_dir: Path,
) -> list[Path]:
    import psutil

    proc = psutil.Process()
    heads = list(measure.get("head_variables") or [])
    written = []
    mixed = (
        worlds["baseline_reform"] is not None and worlds["reform_reform"] is not None
    )
    alt_reform = (
        worlds["baseline_reform"]
        if worlds["baseline_reform"]
        else worlds["reform_reform"]
    )
    alt_is_baseline = worlds["baseline_reform"] is not None
    t0 = time.perf_counter()
    before = sha256_file(pre["artifact"])
    mod_frames: dict[int, dict] = {}
    if mixed:
        # both worlds are modified: the modified baseline is simulated first
        # (one simulation alive at a time), its frames kept, then the reform
        mod = build_sim(worlds["baseline_reform"])
        for year in years:
            mod_frames[year] = household_frame(mod, year, heads)
        del mod
        alt = build_sim(worlds["reform_reform"])
    else:
        alt = build_sim(alt_reform)
    for year in years:
        fb = base_frames[year]
        if any(v not in fb["heads"] for v in heads):
            raise SystemExit(f"{key}: baseline frame for {year} lacks heads {heads}")
        fb = {**fb, "heads": {v: fb["heads"][v] for v in heads}}
        fa = household_frame(alt, year, heads)
        if mixed:
            base_frame, ref_frame = mod_frames[year], fa
        else:
            base_frame, ref_frame = (fa, fb) if alt_is_baseline else (fb, fa)
        artifact = {
            "measure_key": key,
            "year": year,
            "fy_proxy": f"{year}-{(year + 1) % 100:02d}",
            "construction": worlds["construction"],
            "components": worlds["components"],
            "baseline_world": {
                "executed": "certified world with pe_baseline_modifier"
                if alt_is_baseline
                else "certified world as served (current law)",
                "reform_dict": worlds["baseline_reform"],
            },
            "reform_world": {
                "executed": "certified world as served (current law)"
                if alt_is_baseline and not mixed
                else "certified world with pe_reform_delta",
                "reform_dict": worlds["reform_reform"],
            },
            "head_variables": heads,
            "null_executed_as_no_limit": worlds.get("sentinels", []),
            "totals": {"baseline": totals(base_frame), "reform": totals(ref_frame)},
            "poverty": poverty_block(base_frame, ref_frame),
            "distribution": distribution_block(base_frame, ref_frame),
            "affected": affected_block(base_frame, ref_frame),
            "income_group_rule": "person-weighted quantiles of the BASELINE world's equivalised HBAI household net income (bhc: equiv_hbai_household_net_income; ahc: equiv_hbai_household_net_income_ahc), held fixed for the reform world; gaining/losing thresholds are shares of the household's baseline household_net_income",
            "engine_version": pre["engine_version"],
            "data_bundle": pre["revision"],
            "dataset_sha256_before": before,
            "run_id": run_id,
            "computed_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        }
        after = sha256_file(pre["artifact"])
        if after != before:
            raise SystemExit("the certified artifact changed during the run")
        artifact["dataset_sha256_after"] = after
        artifact["peak_rss_gib"] = round(proc.memory_info().rss / 2**30, 2)
        path = out_dir / f"{key}_{year}.json"
        path.write_text(json.dumps(artifact, indent=1, sort_keys=True) + "\n")
        written.append(path)
        eff = (
            artifact["totals"]["reform"]["gov_tax"]
            - artifact["totals"]["baseline"]["gov_tax"]
        )
        print(
            f"[{year}] {key}: gov_tax effect {eff / 1e9:+.3f}bn; heads "
            + ", ".join(
                f"{v}={(artifact['totals']['reform']['heads'][v] - artifact['totals']['baseline']['heads'][v]) / 1e9:+.3f}bn"
                for v in heads
            ),
            flush=True,
        )
    del alt
    print(f"{key}: {len(years)} years in {time.perf_counter() - t0:.0f}s", flush=True)
    return written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--measures", nargs="*")
    ap.add_argument("--years", nargs="*", type=int, default=list(YEARS))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument(
        "--guards",
        action="store_true",
        help="run the world-coverage and reversal-delta guards against the installed engine and exit (fails if the engine is absent)",
    )
    ap.add_argument("--run-id", default=f"campaign-{dt.date.today():%Y%m%d}-uk-ab2025")
    ap.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    ap.add_argument(
        "--resume",
        action="store_true",
        help="skip measures whose artifacts for every requested year already exist under this run id",
    )
    args = ap.parse_args(argv)
    # the manifest records artifact paths relative to the repository, so the
    # output directory is resolved once here (a relative --output-dir broke
    # the manifest step after a completed run)
    args.output_dir = args.output_dir.resolve()

    index = load_registry()
    comp = computable(index)
    aliases = {k: w["alias_of"] for k, w in comp.items() if "alias_of" in w}
    runnable = {k: w for k, w in comp.items() if "alias_of" not in w}
    selected = list(runnable) if not args.measures else args.measures
    unknown = [k for k in selected if k not in runnable]
    if unknown:
        raise SystemExit(f"not computable (no executable spec or an alias): {unknown}")
    summary = {
        "selected": selected,
        "aliases": aliases,
        "not_computable": not_computable(index),
        "years": args.years,
    }
    gaps = world_coverage_gaps(index)
    if gaps:
        raise SystemExit(
            "executed worlds that stop before the run ends:\n  " + "\n  ".join(gaps)
        )
    if args.guards:
        # CI (the baseline-probe workflow): both guards, the engine REQUIRED
        bad = reversal_delta_mismatches(index, engine_resolver())
        if bad:
            raise SystemExit(
                "reversal deltas that do not restate current law:\n  "
                + "\n  ".join(bad)
            )
        print(
            "guards: every executed world covers the run; every reversal's delta "
            "restates current law at the pinned engine"
        )
        return 0
    if args.dry_run:
        try:
            resolve = engine_resolver()
        except ImportError:
            print("reversal-delta guard skipped: policyengine-uk not importable")
        else:
            bad = reversal_delta_mismatches(index, resolve)
            if bad:
                raise SystemExit(
                    "reversal deltas that do not restate current law:\n  "
                    + "\n  ".join(bad)
                )
            print("reversal-delta guard: every reversal's delta restates current law")
        for k in selected:
            w = runnable[k]
            print(
                k,
                w["construction"],
                "baseline_reform" if w["baseline_reform"] else "",
                "reform_reform" if w["reform_reform"] else "",
            )
        print(
            json.dumps({k: v for k, v in summary.items() if k != "selected"}, indent=1)
        )
        print(
            f"dry run: {len(selected)} measures would run for {args.years}; no simulation constructed"
        )
        return 0

    pre = preflight()
    print(
        f"certified artifact {pre['revision']} sha256 verified; engine {pre['engine_version']}",
        flush=True,
    )
    bad = reversal_delta_mismatches(index, engine_resolver())
    if bad:
        raise SystemExit(
            "reversal deltas that do not restate current law:\n  " + "\n  ".join(bad)
        )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    # One simulation alive at a time: each year's baseline FRAME is
    # extracted once (every head variable any selected measure names) and
    # the baseline simulation discarded before the next is built.
    all_heads = sorted(
        {v for k in selected for v in (index[k].get("head_variables") or [])}
    )
    base_frames = {}
    baseline_hashes = {}
    for year in args.years:
        t0 = time.perf_counter()
        before = sha256_file(pre["artifact"])
        base = build_sim(None)
        base_frames[year] = household_frame(base, year, all_heads)
        del base
        after = sha256_file(pre["artifact"])
        if after != before or before != pre["sha256"]:
            raise SystemExit(
                "the certified artifact changed during a baseline simulation"
            )
        baseline_hashes[str(year)] = {"before": before, "after": after}
        print(
            f"[{year}] baseline frame extracted ({len(all_heads)} heads) in "
            f"{time.perf_counter() - t0:.0f}s",
            flush=True,
        )
    written = []
    done = []
    if args.resume:
        for k in list(selected):
            paths = [args.output_dir / f"{k}_{y}.json" for y in args.years]
            if all(
                p.exists() and json.loads(p.read_text()).get("run_id") == args.run_id
                for p in paths
            ):
                done.append(k)
                written += paths
        selected = [k for k in selected if k not in done]
        print(
            f"resume: {len(done)} measures already complete, {len(selected)} to run",
            flush=True,
        )
    for k in selected:
        written += run_measure(
            k,
            runnable[k],
            index[k],
            args.years,
            base_frames,
            pre,
            args.run_id,
            args.output_dir,
        )
    manifest = {
        "run_id": args.run_id,
        "engine_version": pre["engine_version"],
        "data_bundle": pre["revision"],
        "certified_dataset_sha256": pre["sha256"],
        "baseline_dataset_sha256": baseline_hashes,
        "years": args.years,
        "measures": done + selected,
        "resumed_measures": done,
        "aliases": aliases,
        "not_computable": summary["not_computable"],
        "artifacts": {str(p.relative_to(ROOT)): sha256_file(p) for p in written},
    }
    (args.output_dir / "RUN_MANIFEST.json").write_text(
        json.dumps(manifest, indent=1, sort_keys=True) + "\n"
    )
    print(f"wrote {len(written)} artifacts and RUN_MANIFEST.json to {args.output_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

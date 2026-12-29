"""Family ``tracker_state_bills``: PolicyEngine counterparts for the 73 state
bills PolicyEngine's state legislative tracker scored in 2026
(sources/tracker-state-bills/, lane tracker-state-bills).

Each bill's stored reform (``reform_impacts.reform_params``, against
``baseline_params`` where the tracker set them) is re-scored on the
scorecard's pinned US engine and on the data a state report runs on: each
state's slice of the ACS local-area release
populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z, the files
pipeline/produce_acs_local_state_reforms.py scored the registry's state
reforms on (#278), read from the ``cpid-populace-slices`` Modal Volume. The
engine is the us-6.2.1 environment (requirements-us-6.2.1.txt:
policyengine-us 2.2.1, the release's own engine), and each simulation is
``policyengine_us.Microsimulation`` on the state's slice
(``common._dataset_simulation``). A state's income tax is defined only for
its residents, so its total on the slice is its total on the national-scope
file.

Worlds: the reform is current law with the stored ``reform_params``. The
baseline is current law with those stored ``baseline_params`` entries that
differ from current law at their own start date (``baseline_world``, run in
the simulation process): for an enacted bill they hold prior law. The
others restate the engine's current-law value; the tracker backfilled
them, as one range to 2100, after it scored most bills, so applied they
would freeze the engine's own later schedule (Mississippi's 3.75% in 2027
pinned through 2030, where the law reaches 3%) where the tracker's own
runs followed it. The stored paths are carried over as written except for
the bracket form policyengine-core reads (``x.brackets[i].rate`` ->
``x[i].rate``) and the bill-level translations the curation records with
their basis (curation.json ``reform_translation``).
``common._check_reform_applied`` reads every value back before anything is
measured. A bill that turns on a contributed reform starting after 1
January 2024 runs both worlds with ``start_instant`` at that start, as
policyengine-us asks for structural reforms.

Measures, per tax year: the weighted total of the state's own income tax
(``<st>_income_tax``, the State government's tax; the claims' counterpart),
of ``state_income_tax`` (the tracker's own measure, which also holds
Maryland's county tax and New York City's tax), and of any extra variable a
claim needs (Maryland's county tax for the Department of Legislative
Services' local line). The change is reform minus baseline. Each job also
records how many structural (contributed) reforms are active, that every
household on the slice is in the state, and the slice's SHA-256, which
assemble() checks against the digests #278 recorded; a reform that turns a
contributed reform on must add one over its baseline.

Jobs: one fresh simulation per (bill, world, tax year) for the years the
bill's claims need and the tracker's analysis year, plus two reproduction
checks: current law's 2026 Georgia and Kansas income tax on their slices,
which #278's artifact records as each state's baseline total. Bills whose
stored reform cannot be simulated on policyengine-us 2.2.1 (curation
``pe_override.run`` false) have no jobs. They run on Modal, one container
per job, never locally:

    caffeinate -i -s modal run --detach pipeline/campaign_us/modal_run.py \\
        --family tracker_state_bills

which writes sources/tracker-state-bills/pe/us-6.2.1-acs-local.json and the
run log pipeline/campaign_us/runs/tracker_state_bills__us-6.2.1-acs-local.json.
From a saved results file (the Modal Volume keeps one per run):

    python3 pipeline/campaign_us/tracker_state_bills.py --results <results.json> \\
        [--modal-call <id> --modal-tag <tag>]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from common import REPO, log, now_utc, provenance

STEM = "tracker_state_bills"
RUN_ID = "tracker-state-bills-20261204"
SOURCE_DIR = REPO / "sources" / "tracker-state-bills"
RAW = SOURCE_DIR / "raw" / "tracker-state-bills-20261204.json"
CURATION = SOURCE_DIR / "curation.json"
OUT = SOURCE_DIR / "pe" / "us-6.2.1-acs-local.json"
RELEASE_ID = "populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z"
BUNDLE_ID = "us-6.2.1-acs-local"
ENGINE = "2.2.1"
SLICE_DIR = "/slices/766b7c7"
# #278's artifact: the slices' SHA-256 and each scored state's baseline total.
ACS_ARTIFACT = (
    REPO / "sources" / "populace-reform-validation" / "raw" / f"{RELEASE_ID}.json"
)
REPRO = {"GA": 2026, "KS": 2026}
REPRO_TOL = 1e-9
BRACKET = re.compile(r"\.brackets\[(\d+)\]")
CONTRIB_SWITCH = re.compile(r"^gov\.contrib\..*\.in_effect$")


# ---------------------------------------------------------------------------
# inputs (parent side, standard library only)
# ---------------------------------------------------------------------------


def load() -> tuple[dict, dict]:
    """(snapshot tables keyed by bill id, curation bills)."""
    raw = json.loads(RAW.read_text())
    tables = {
        name: {row["id"]: row for row in raw[name]}
        for name in ("research", "reform_impacts", "validation_metadata")
    }
    curation = json.loads(CURATION.read_text())["bills"]
    if set(curation) != set(tables["research"]):
        raise ValueError("curation and snapshot disagree on the bills")
    return tables, curation


def model_notes(impact: dict) -> dict:
    """The stored model_notes as a dict ({} for free text)."""
    try:
        notes = json.loads(impact.get("model_notes") or "{}")
    except json.JSONDecodeError:
        return {}
    return notes if isinstance(notes, dict) else {}


def headline_year(bill: str, impact: dict, curated: dict) -> int:
    """The tracker's analysis year, or the curated year where it stored none."""
    year = model_notes(impact).get("analysis_year")
    if year is None:
        year = curated.get("headline_year")
    elif "headline_year" in curated:
        raise ValueError(f"{bill}: curated headline_year beside a stored one")
    if year is None:
        raise ValueError(f"{bill}: no analysis year")
    return int(year)


def stored_estimates(impact: dict) -> dict[int, float]:
    """The tracker's stored stateRevenueImpact by tax year: every year of
    impacts_by_year, and the headline budgetary_impact for analysis_year."""
    notes = model_notes(impact)
    out = {}
    for year, block in (notes.get("impacts_by_year") or {}).items():
        budget = block.get("budgetaryImpact") or block.get("budgetary_impact") or {}
        if budget.get("stateRevenueImpact") is not None:
            out[int(year)] = float(budget["stateRevenueImpact"])
    headline = (impact.get("budgetary_impact") or {}).get("stateRevenueImpact")
    year = notes.get("analysis_year")
    if headline is not None and year is not None:
        year = int(year)
        if year in out and abs(out[year] - headline) > 1e-6 * max(1.0, abs(headline)):
            raise ValueError("impacts_by_year disagrees with budgetary_impact")
        out[year] = float(headline)
    return out


def translate(
    params: dict | None, translation: dict | None, world: str = "reform"
) -> dict:
    """A stored parameter dict in the form policyengine-us 2.2.1 reads; a
    translation's added parameters go into the reform world only."""
    params = dict(params or {})
    translation = translation or {}
    for key in translation.get("drop", []):
        params.pop(key, None)
    internal = sorted(k for k in params if k.startswith("_"))
    if internal:
        raise ValueError(f"untranslated tracker keys {internal}")
    out = {}
    expand = translation.get("expand", {})
    for path, periods in params.items():
        if path in expand:
            for child in expand[path]:
                out[f"{path}.{child}"] = dict(periods)
            continue
        out[BRACKET.sub(r"[\1]", path)] = dict(periods)
    for path, periods in (
        translation.get("add", {}) if world == "reform" else {}
    ).items():
        if path in out:
            raise ValueError(f"translation adds {path}, which the reform sets")
        out[path] = dict(periods)
    return out


def start_instant(reform: dict) -> str | None:
    """The earliest start of a contributed-reform switch the reform turns on,
    when it is after policyengine-us 2.2.1's default 2024-01-01."""
    starts = sorted(
        key.split(".")[0]
        for path in contrib_switches(reform)
        for key, value in reform[path].items()
        if value is True
    )
    return starts[0] if starts and starts[0] > "2024-01-01" else None


def contrib_switches(reform: dict) -> list[str]:
    """The contributed-reform switches a world turns on."""
    return sorted(
        path
        for path, periods in reform.items()
        if CONTRIB_SWITCH.match(path) and any(v is True for v in periods.values())
    )


def plan() -> dict[str, dict]:
    """Every bill's worlds, years, measures and stored estimates."""
    tables, curation = load()
    out = {}
    for bill in sorted(curation):
        curated = curation[bill]
        impact = tables["reform_impacts"][bill]
        state = tables["research"][bill]["state"]
        override = curated.get("pe_override") or {}
        headline = headline_year(bill, impact, curated)
        years = {headline}
        extra = set()
        for e in curated["estimates"]:
            years.update(e["pe_years"])
            if e.get("measure"):
                extra.add(e["measure"])
        translation = curated.get("reform_translation")
        reform = translate(impact["reform_params"], translation)
        out[bill] = {
            "state": state,
            "run": override.get("run", True),
            "override": bool(override),
            "start_instant": start_instant(reform),
            "headline_year": headline,
            "years": sorted(years),
            "measure": f"{state.lower()}_income_tax",
            "extra": sorted(extra),
            "reform": reform,
            "baseline": translate(impact["baseline_params"], translation, "baseline"),
            "translation": translation,
            "stored": stored_estimates(impact),
            "stored_engine": impact.get("policyengine_us_version"),
            "stored_dataset": (
                f"{impact['dataset_name']} {impact['dataset_version']}"
                if impact.get("dataset_name")
                else None
            ),
            "stored_computed_at": impact.get("computed_at"),
        }
    return out


# ---------------------------------------------------------------------------
# measures (simulation process)
# ---------------------------------------------------------------------------


def baseline_world(params: dict) -> dict:
    """The stored baseline_params entries that differ from current law at
    their own start date (see the module docstring)."""
    from policyengine_core.parameters import get_parameter
    from policyengine_us.system import system

    kept = {}
    for path, periods in params.items():
        node = get_parameter(system.parameters, path)
        for key, value in periods.items():
            current = node(key.split(".")[0])
            same = (
                bool(current) == value
                if isinstance(value, bool)
                else abs(float(current) - float(value))
                <= 1e-9 * max(1.0, abs(float(value)))
            )
            if not same:
                kept.setdefault(path, {})[key] = value
    return kept


def measures(
    sim, year: int, state: str, measure: str, extra=(), start_instant=None
) -> dict:
    """Weighted totals for one tax year on one state's slice."""
    from policyengine_us.reforms import create_structural_reforms_from_parameters
    from policyengine_us.system import DEFAULT_START_DATE

    out = {
        "state_tax": sim.calculate(measure, year).sum(),
        "state_income_tax": sim.calculate("state_income_tax", year).sum(),
    }
    for variable in extra:
        out[f"extra|{variable}"] = sim.calculate(variable, year).sum()
    codes = sim.calculate("state_code_str", year).values
    out["households"] = float(len(codes))
    out["households_outside_state"] = float((codes != state).sum())
    out["household_weight"] = float(
        sim.calculate("household_weight", year).values.sum()
    )
    agi = sim.calculate("adjusted_gross_income", year)
    out["tax_units_agi_over_1m"] = (agi > 1e6).sum()
    out["tax_units_agi_over_5m"] = (agi > 5e6).sum()
    # policyengine-us 2.2.1 always returns a combined reform class; the
    # reforms it applies are the tuple its apply() closes over.
    combined = create_structural_reforms_from_parameters(
        sim.tax_benefit_system.parameters, start_instant or DEFAULT_START_DATE
    )
    active = [
        cell.cell_contents
        for cell in combined.apply.__closure__ or ()
        if isinstance(cell.cell_contents, tuple)
    ]
    if len(active) != 1:
        raise RuntimeError("cannot read the active structural reforms")
    out["structural_reforms"] = float(len(active[0]))
    return out


# ---------------------------------------------------------------------------
# jobs
# ---------------------------------------------------------------------------


def _job(
    key: str,
    label: str,
    state: str,
    year: int,
    measure: str,
    extra,
    reform,
    builder=None,
    start=None,
):
    job = {
        "key": key,
        "label": label,
        "measure": f"{STEM}:measures",
        "measure_args": {
            "year": year,
            "state": state,
            "measure": measure,
            "extra": list(extra),
            "start_instant": start,
        },
        "dataset": f"{SLICE_DIR}/{state}.h5",
        "data_bundle": RELEASE_ID,
        "bundle_id": BUNDLE_ID,
    }
    if builder:
        job["reform_builder"] = f"{STEM}:{builder}"
        job["reform_builder_args"] = {"params": reform}
    elif reform:
        job["reform"] = reform
    if start:
        job["start_instant"] = start
    return job


def jobs() -> list[dict]:
    """One fresh simulation per (bill, world, year), plus the reproduction
    checks (see the module docstring)."""
    out = []
    for bill, p in plan().items():
        if not p["run"]:
            continue
        for year in p["years"]:
            for world in ("baseline", "reform"):
                out.append(
                    _job(
                        f"{bill}.{world}@{year}",
                        f"tracker {bill} {world} TY{year}",
                        p["state"],
                        year,
                        p["measure"],
                        p["extra"],
                        p[world],
                        builder="baseline_world"
                        if world == "baseline" and p["baseline"]
                        else None,
                        start=p["start_instant"],
                    )
                )
    for state, year in REPRO.items():
        out.append(
            _job(
                f"repro.{state.lower()}@{year}",
                f"repro current law {state} TY{year}",
                state,
                year,
                f"{state.lower()}_income_tax",
                (),
                None,
            )
        )
    return out


# ---------------------------------------------------------------------------
# assembly (parent side, standard library only)
# ---------------------------------------------------------------------------


def _checks(results: dict, plans: dict) -> dict:
    """Slices as #278 recorded them, every household in its state, the
    reproduction totals, and each contributed reform switched on only in
    its reform world. Any failure stops the run."""
    artifact = json.loads(ACS_ARTIFACT.read_text())
    if artifact["release_id"] != RELEASE_ID:
        raise RuntimeError("the #278 artifact is for another release")
    digests = {}
    for key, r in results.items():
        state = r["label"].split()[-2] if key.startswith("repro") else None
        state = state or plans[key.split(".")[0]]["state"]
        recorded = artifact["_slices"][state]
        if r["bundle"]["dataset_sha256"] != recorded["sha256"]:
            raise RuntimeError(f"{key}: slice digest differs from #278's {state}")
        v = r["values"]
        if v["households_outside_state"] != 0:
            raise RuntimeError(f"{key}: households outside {state} on its slice")
        if int(v["households"]) != recorded["households"]:
            raise RuntimeError(f"{key}: {v['households']} households on {state}")
        digests[state] = recorded["sha256"]
    repro = {}
    for state, year in REPRO.items():
        got = results[f"repro.{state.lower()}@{year}"]["values"]["state_tax"]
        rows = [
            row
            for row in artifact["reforms"]
            if row["id"].split(".")[1] == state.lower()
            and row["microcosm"]["period"] == year
        ]
        want = rows[0]["microcosm"]["baseline_total"]
        rel = (got - want) / want
        if abs(rel) > REPRO_TOL:
            raise RuntimeError(
                f"{state} {year} current law {got:,.2f}, #278 {want:,.2f}"
            )
        repro[state] = {"year": year, "this_run": got, "pr_278": want, "rel_diff": rel}
    default = {
        results[f"repro.{s.lower()}@{y}"]["values"]["structural_reforms"]
        for s, y in REPRO.items()
    }
    if len(default) != 1:
        raise RuntimeError(f"current law applies {default} structural reforms")
    structural = {}
    for bill, p in plans.items():
        if not p["run"]:
            continue
        switched = bool(contrib_switches(p["reform"]))
        for year in p["years"]:
            base_v, ref_v = (
                results[f"{bill}.{world}@{year}"]["values"]
                for world in ("baseline", "reform")
            )
            base, ref = base_v["structural_reforms"], ref_v["structural_reforms"]
            moved = ref_v["state_tax"] != base_v["state_tax"]
            if switched:
                structural[f"{bill}@{year}"] = {
                    "baseline": base,
                    "reform": ref,
                    "state_tax_moved": moved,
                }
            # a switch must add a structural reform, or move the tax through
            # one current law always applies (mi_surtax gates itself on its
            # switch); a bill with a curated override is recorded, not failed
            if p["override"]:
                continue
            if switched and not (ref > base or moved):
                raise RuntimeError(
                    f"{bill} {year}: its contributed reform is not applied"
                )
            if not switched and ref != base:
                raise RuntimeError(f"{bill} {year}: structural reforms {base} -> {ref}")
    return {
        "slices": digests,
        "reproduction": repro,
        "structural_reforms_current_law": default.pop(),
        "structural_reforms_switched": structural,
    }


def assemble(results: dict[str, dict]) -> tuple[dict, dict]:
    """The staged counterparts and the run log, from job results keyed as
    jobs() keys them."""
    missing = sorted({j["key"] for j in jobs()} - set(results))
    if missing:
        raise RuntimeError(f"jobs missing from results: {missing}")
    plans = plan()
    prov = provenance(list(results.values()))
    if prov["engine_version"] != ENGINE or prov["data_bundle"] != RELEASE_ID:
        raise RuntimeError(
            f"ran on {prov}, not policyengine-us {ENGINE} + {RELEASE_ID}"
        )
    cores = {r["bundle"]["core_version"] for r in results.values()}
    if len(cores) != 1:
        raise RuntimeError(f"mixed policyengine-core versions {cores}")
    prov["core_version"] = cores.pop()
    checks = _checks(results, plans)
    bills = {}
    for bill, p in plans.items():
        executed = {}
        if p["run"]:
            executed = results[f"{bill}.baseline@{p['years'][0]}"].get("reform") or {}
            for year in p["years"]:
                if (results[f"{bill}.baseline@{year}"].get("reform") or {}) != executed:
                    raise RuntimeError(f"{bill}: baseline worlds differ across years")
        entry = {
            "state": p["state"],
            "run": p["run"],
            "headline_year": p["headline_year"],
            "measure": p["measure"],
            "start_instant": p["start_instant"],
            "reform": p["reform"],
            "baseline_stored": p["baseline"],
            "baseline_executed": executed,
            "contrib_switches": contrib_switches(p["reform"]),
            "translation": p["translation"],
            "stored": {str(y): v for y, v in sorted(p["stored"].items())},
            "stored_engine": p["stored_engine"],
            "stored_dataset": p["stored_dataset"],
            "stored_computed_at": p["stored_computed_at"],
            "years": {},
        }
        if p["run"]:
            for year in p["years"]:
                base = results[f"{bill}.baseline@{year}"]["values"]
                ref = results[f"{bill}.reform@{year}"]["values"]
                cell = {
                    "baseline": base["state_tax"],
                    "reform": ref["state_tax"],
                    "change": ref["state_tax"] - base["state_tax"],
                    "state_income_tax_change": ref["state_income_tax"]
                    - base["state_income_tax"],
                    "tax_units_agi_over_1m": base["tax_units_agi_over_1m"],
                    "tax_units_agi_over_5m": base["tax_units_agi_over_5m"],
                }
                for variable in p["extra"]:
                    k = f"extra|{variable}"
                    cell[f"{variable}_change"] = ref[k] - base[k]
                entry["years"][str(year)] = cell
        bills[bill] = entry
    computed_at = max(
        (r["finished_at"] for r in results.values() if r.get("finished_at")),
        default=now_utc(),
    )
    staged = {
        "family": STEM,
        "run_id": RUN_ID,
        "computed_at": computed_at,
        "provenance": prov,
        "release_id": RELEASE_ID,
        "checks": checks,
        "pe_construction": (
            "reform_delta:<st>_income_tax — the weighted total of the state's own "
            "income tax with the tracker's stored reform_params applied, minus the "
            "total with those of its stored baseline_params that differ from "
            "current law, per tax year, on the state's slice of the ACS local-area "
            "release (static, no behavioural response)."
        ),
        "bills": bills,
    }
    meta = {
        "family": STEM,
        "provenance": prov,
        "run_id": RUN_ID,
        "checks": checks,
        "jobs": [
            {k: x for k, x in r.items() if k not in ("reform", "reform_checked")}
            for r in results.values()
        ],
    }
    return staged, meta


def write(staged: dict, meta: dict) -> Path:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(staged, indent=1, sort_keys=True) + "\n")
    runs = HERE / "runs"
    runs.mkdir(exist_ok=True)
    (runs / f"{STEM}__{BUNDLE_ID}.json").write_text(json.dumps(meta, indent=1) + "\n")
    return OUT


def summary(meta: dict) -> None:
    for state, r in meta["checks"]["reproduction"].items():
        log(
            f"repro {state} {r['year']}: {r['this_run']:,.0f} vs #278 {r['pr_278']:,.0f}"
        )
    log(f"{len(meta['jobs'])} jobs on {meta['provenance']}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--results", type=Path, required=True)
    ap.add_argument("--modal-call", help="the Modal call id that ran the jobs")
    ap.add_argument("--modal-tag", help="the run tag on the Modal Volume")
    args = ap.parse_args()
    results = json.loads(args.results.read_text())
    staged, meta = assemble(results)
    if args.modal_call or args.modal_tag:
        meta["modal"] = {
            "app": "scorecard-campaign-us",
            "call": args.modal_call,
            "tag": args.modal_tag,
        }
    out = write(staged, meta)
    summary(meta)
    log(f"wrote {out}")


if __name__ == "__main__":
    main()

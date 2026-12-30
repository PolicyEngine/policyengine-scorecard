"""Attach the optional paired UK compute outputs to single-year baseline claims."""

import json
import math
from contextlib import closing
from datetime import datetime

from pipeline.compute_uk_counterparts import OUT, ROW_IDENTITY, run_provenance

from .db import ScorecardDB
from .models import BASELINE, PEResult


def _index(rows, meta):
    runs = {}
    for name in ("baseline", "fullpart"):
        record = meta["runs"][name]
        provenance = run_provenance(record)
        if (
            record.get("data_bundle") != provenance["data_bundle"]
            or record["year"] != meta["year"]
            or not record["run_id"].endswith(f"-{name}")
            or datetime.fromisoformat(record["computed_at"]).tzinfo is None
        ):
            raise ValueError(f"Invalid UK run metadata for {name}")
        runs[name] = provenance
    if (
        runs["baseline"]["run_id"].rsplit("-", 1)[0]
        != runs["fullpart"]["run_id"].rsplit("-", 1)[0]
    ):
        raise ValueError("UK runs are from different batches")

    index = {}
    for row in rows:
        run = row["run"]
        if run not in runs or any(row.get(k) != v for k, v in runs[run].items()):
            raise ValueError("Missing or inconsistent UK row provenance")
        program, metric = row["program"], row["metric"]
        lane = (row["source"], row["unit_concept"])
        if row["country"] != "UK" or ROW_IDENTITY.get((program, metric)) != lane:
            raise ValueError("Invalid UK row identity")
        if row["status"] == "pe_gap":
            if (
                row["value"] is not None
                or not row["gap_rationale"]
                or not row["action_link"]
            ):
                raise ValueError("Invalid UK gap")
        elif row["status"] != "ok" or not math.isfinite(row["value"]):
            raise ValueError("Invalid UK value")
        key = (run, row["source"], program, row["geography"], row["subgroup"], metric)
        if key in index:
            raise ValueError(f"Duplicate UK row {key}")
        index[key] = row
    return index


def _recipe(source, metric, unit, cond):
    """Consume only conditions that the computation actually represents."""
    if (
        source == "uk_hmrc"
        and cond.pop("income_group", "all_ranges") == "all_ranges"
        and (metric, unit) in (("tax_liability", "gbp"), ("taxpayer_count", "persons"))
    ):
        return (metric,)
    if source == "ukmod" and (metric, unit) == ("caseload", "families"):
        return ("recipient_count",)
    if (
        source == "obr"
        and (metric, unit) == ("benefit_cost", "gbp")
        and cond.pop("basis", None) == "forecast"
        and cond.pop("aggregate_level", None) == "component"
    ):
        cond.pop("parent", None)
        cond.pop("welfare_cap", None)
        return ("benefit_spending",)
    if source == "dwp_takeup" and (metric, unit) == ("participation_rate", "share"):
        basis = cond.pop("basis", None)
        if basis in ("caseload", "expenditure"):
            measure = "recipient_count" if basis == "caseload" else "benefit_spending"
            return measure, measure
    if source == "dwp_hbai" and cond.pop("poverty_line", None) == "relative_60_median":
        hc = cond.pop("housing_costs", None)
        scale = {"bhc": "modified_oecd", "ahc": "modified_oecd_companion_ahc"}
        if hc in scale and cond.pop("equivalisation", None) == scale[hc]:
            if (metric, unit) == ("poverty_count", "persons"):
                return (f"poverty_count_{hc}",)
            if (metric, unit) == ("poverty_rate", "share"):
                return f"poverty_count_{hc}", f"population_{hc}"


def _result(claim, index, year):
    cond = json.loads(claim["conditions"])
    source = claim["source"]
    if cond.pop("country", None) != "UK":
        return
    if source == "ukmod":
        if claim["time_basis"] != "annual" or claim["period"] != year:
            return
    elif (
        claim["time_basis"] != "fiscal_year"
        or claim["period"] != year + 1
        or cond.pop("fy", None) != f"{year}-{str(year + 1)[-2:]}"
    ):
        return
    program = "hbai_low_income" if source == "dwp_hbai" else cond.pop("program", None)
    subgroup = cond.pop("subgroup", "total")
    if source == "uk_hmrc" and subgroup == "all_bands":
        subgroup = "total"
    identity = (source, program, cond.pop("geography", None), subgroup)
    recipe = _recipe(source, claim["metric"], claim["unit_concept"], cond)
    if not recipe or cond:
        return
    inputs = []
    for i, metric in enumerate(recipe):
        run = "fullpart" if i and source == "dwp_takeup" else "baseline"
        row = index.get((run, *identity, metric))
        if row is None:
            return
        inputs.append(row)
    gaps = [r for r in inputs if r["status"] == "pe_gap"]
    value = None
    if not gaps:
        value = inputs[0]["value"]
        if len(inputs) == 2:
            if inputs[1]["value"] <= 0:
                return
            value /= inputs[1]["value"]
    last = inputs[-1]
    status = "constructed" if len(inputs) == 2 else "comparable"
    return PEResult(
        claim_id=claim["claim_id"],
        computed_value=value,
        status="pe_gap" if gaps else status,
        engine_version=last["engine_version"],
        data_bundle=last["data_bundle"],
        computed_at=last["computed_at"],
        run_id=last["run_id"],
        baseline_key=BASELINE.baseline_key(),
        pe_construction=" / ".join(f"{r['run_id']}:{r['metric']}" for r in inputs),
        annotations=[f"{r['gap_rationale']} {r['action_link']}" for r in gaps],
    )


def produce(db_path, directory=OUT):
    metrics = directory / "pe_uk_metrics.json"
    metadata = directory / "pe_uk_meta.json"
    if not metrics.exists() and not metadata.exists():
        return 0
    if not metrics.exists() or not metadata.exists():
        raise ValueError("UK metrics and metadata must be supplied together")
    meta = json.loads(metadata.read_text())
    index = _index(json.loads(metrics.read_text()), meta)
    with closing(ScorecardDB(db_path)) as db:
        claims = db.conn.execute(
            """SELECT * FROM external_scores WHERE reform_key = ?
               AND period_start IS NULL AND status = 'ok'
               AND source IN ('uk_hmrc','dwp_takeup','dwp_hbai','ukmod','obr')
               ORDER BY claim_id""",
            (BASELINE.key(),),
        )
        return db.add_results(
            result
            for claim in claims
            if (result := _result(claim, index, meta["year"]))
        )

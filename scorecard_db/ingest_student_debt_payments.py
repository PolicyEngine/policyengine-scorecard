"""Publish held-out monthly payment examples through the comparisons feed."""

import json
import math
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from pipeline import compute_student_debt_payments as run

from .case_diffs import ORACLE_BENCHMARK, Oracle
from .db import DIAGNOSES_SQL, LANE_SQL, RESULTS_SQL, SCORES_SQL, ScorecardDB
from .harvest import REPO, finish, policy_ref, require_fields
from .models import (
    BASELINE,
    ComparisonStatus,
    DiagnosisClass,
    ExternalScore,
    Metric,
    PEResult,
    TimeBasis,
    UnitConcept,
)

LANE = "student-debt-payments"
SOURCE = "student_debt_payments"
FIELDS = frozenset(
    [
        "id",
        "publisher",
        "date",
        "url",
        "title",
        "reuse_terms",
        "source",
        "program",
        "metric",
        "unit_concept",
        "geography",
        "period",
        "variant",
        "subgroup",
        "source_column",
        "value",
        "printed",
        "precision",
        "status",
        "comparison",
        "inputs",
        "assumptions",
        "plan_rules",
        "authority",
        "guideline_url",
    ]
)
PUBLICATION = [
    "publisher",
    "date",
    "url",
    "title",
    "reuse_terms",
    "printed",
    "precision",
    "inputs",
    "assumptions",
    "plan_rules",
    "authority",
    "guideline_url",
]
CLASSES = {
    "MARRIED-004": DiagnosisClass.CONCEPT_MISMATCH,
    "TCF26-004": DiagnosisClass.CONCEPT_MISMATCH,
    "EDSLIDES-003": DiagnosisClass.METHODOLOGICAL_DIFFERENCE,
    "EDPAY-012": DiagnosisClass.METHODOLOGICAL_DIFFERENCE,
}


def _claim(row):
    require_fields(row, FIELDS, LANE)
    benchmark, relationship, _ = ORACLE_BENCHMARK[Oracle.PUBLISHED_WORKED_EXAMPLE]
    x = row["inputs"]
    plan = row["variant"]
    if plan == "SAVE":
        plan = "SAVE (2023 rule, since vacated)"
    if x["agi"] is None:
        case = f"${x['balance']:,} at {x['apr_pct']}%"
    else:
        case = f"${x['agi']:,} AGI, {x['filing']}, {x['dependents']} dependents"
    return ExternalScore(
        source=SOURCE,
        source_model="arithmetic",
        metric=Metric(row["metric"]),
        unit_concept=UnitConcept(row["unit_concept"]),
        period=int(row["period"][:4]),
        time_basis=TimeBasis.POINT_IN_TIME,
        value=row["value"],
        conditions={
            "geography": row["geography"],
            "program": row["program"],
            "scenario": row["id"],
            "subgroup": row["subgroup"],
            "variant": plan,
            "month": row["period"],
            "benchmark_class": benchmark,
            "publisher": row["publisher"],
        },
        # SAVE is explicitly a counterfactual against the current-law baseline.
        reform=policy_ref("save_as_codified_2023")
        if row["variant"] == "SAVE"
        else BASELINE,
        calibration_relationship=relationship,
        source_column=f"{row['id']} · {row['source_column']}",
        publication={
            **{k: row[k] for k in PUBLICATION},
            "name": f"{row['publisher']} · {plan} · {case} · {x['scope']}",
            "window": f"{row['date']} · monthly USD",
        },
        value_kind="usd",
        status=row["status"],
    )


def _result(row, score, artifact, notes):
    key, x = row["id"], row["inputs"]
    cell = artifact["cases"][key]
    if cell["inputs_sha256"] != run.input_digest(x):
        raise ValueError(f"{key}: payment inputs changed")
    values = cell["payments"]
    if len(values) != x["borrowers"] or not all(
        type(v) in (float, int) and math.isfinite(v) and v >= 0 for v in values
    ):
        raise ValueError(f"{key}: invalid payment vector")
    # Compare once at the source's precision, before rounding for dollar display.
    amount = sum(Decimal(str(v)) for v in values)
    printed = Decimal(row["printed"])
    differs = amount.quantize(printed, rounding=ROUND_HALF_UP) != printed
    if differs != (key in notes):
        raise ValueError(f"{key}: review changed difference at printed precision")
    cents = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    versions = artifact["versions"]
    variable = artifact["variables"][row["variant"]]
    stamp = artifact["computed_at"]
    annotations = [
        f"Published ${printed} per month. PolicyEngine ${cents} per month.",
        row["plan_rules"],
        row["assumptions"],
    ]
    if key in notes:
        annotations.append(notes[key])
    if row["variant"].startswith("IBR"):
        annotations.append(f"PolicyEngine standard cap ${cell['standard_cap']:.2f}.")
    return PEResult(
        claim_id=score.claim_id(),
        computed_value=float(cents),
        status=ComparisonStatus(row["comparison"]),
        engine_version=versions["policyengine-us"],
        data_bundle="households-student-loans",
        pe_construction=json.dumps(
            {"variable": variable, "versions": versions, "inputs": x}, sort_keys=True
        ),
        run_id=f"{LANE}-{stamp}",
        computed_at=stamp,
        annotations=annotations,
        baseline_key=BASELINE.baseline_key(),
        policyengine_variables=[variable],
    )


def stage():
    rows = run.adapter.read()
    artifact = json.loads(run.OUT.read_text())
    notes = json.loads((run.adapter.HERE / "annotations.json").read_text())
    ids = {r["id"] for r in rows}
    if ids != artifact["cases"].keys() or not notes.keys() <= ids:
        raise ValueError("unpaired payment, example or annotation")
    if artifact["variables"] != run.VARIABLES:
        raise ValueError("payment variable mapping changed")
    if not all(
        artifact["versions"][k]
        for k in ("policyengine-us", "policyengine-core", "numpy")
    ):
        raise ValueError("missing package version")
    stamp = datetime.fromisoformat(artifact["computed_at"])
    scores = finish([_claim(r) for r in rows], SOURCE)
    results, diagnoses = [], []
    for row, score in zip(rows, scores, strict=True):
        results.append(_result(row, score, artifact, notes))
        key = row["id"]
        if key in notes:
            diagnoses.append(
                ScorecardDB.diagnosis_row(
                    score.claim_id(),
                    CLASSES.get(key, DiagnosisClass.UNDIAGNOSED).value,
                    notes[key],
                    row["url"],
                )
            )
    return scores, results, diagnoses, stamp.date().isoformat()


def write(db, scores, results, diagnoses, updated):
    """Called in the same transaction as the baseline registration gate."""
    for table in ("diagnoses", "pe_results"):
        db.conn.execute(
            f"DELETE FROM {table} WHERE claim_id IN "
            "(SELECT claim_id FROM external_scores WHERE source = ?)",
            (SOURCE,),
        )
    db.conn.execute("DELETE FROM external_scores WHERE source = ?", (SOURCE,))
    db.conn.executemany(SCORES_SQL, map(db.score_row, scores))
    db.conn.executemany(RESULTS_SQL, map(db.result_row, results))
    db.conn.executemany(DIAGNOSES_SQL, diagnoses)
    detail = (
        f"{len(results)} scheduled monthly household bills, "
        f"{len(diagnoses)} differences at published precision. "
        "SAVE uses the 2023 rule, since vacated."
    )
    db.conn.execute(LANE_SQL, (LANE, "computed", detail, updated))


def ingest(db_path: Path):
    from .baselines import register_baselines_txn
    from .ingest_harvest import sync_lane_feed

    scores, results, diagnoses, updated = stage()
    db = ScorecardDB(db_path)
    try:
        with db.conn:
            write(db, scores, results, diagnoses, updated)
            register_baselines_txn(db)
        sync_lane_feed(
            db,
            REPO / "data" / "lanes.json",
            updated,
            lanes={
                LANE: {
                    "source": "Student loan illustrations",
                    "area": "Monthly payments",
                    "mode": 3,
                    "country": "US",
                }
            },
        )
    finally:
        db.close()
    return {
        "claims": len(scores),
        "results": len(results),
        "differences": len(diagnoses),
    }


def difference_report():
    """Render the review table from the same inputs and payments as the feed."""
    scores, results, diagnoses, updated = stage()
    causes = {cid: reason for cid, _, reason, _ in diagnoses}
    lines = [
        "# Monthly differences in USD",
        "",
        (
            f"PolicyEngine US {results[0].engine_version}, run {updated}. "
            "Each case links to its publication. SAVE uses the 2023 rule, since vacated."
        ),
        "",
        "| Case | Plan | Published | PolicyEngine | Explanation |",
        "|---|---|---:|---:|---|",
    ]
    for score, result in zip(scores, results, strict=True):
        if result.claim_id in causes:
            pub = score.publication
            key = score.conditions["scenario"]
            lines.append(
                f"| [{key}]({pub['url']}) | {pub['inputs']['plan']} | "
                f"{pub['printed']} | {result.computed_value:.2f} | {causes[result.claim_id]} |"
            )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(difference_report(), end="")

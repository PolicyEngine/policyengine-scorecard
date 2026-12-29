"""Ingest every comparables record (docs/COMPARABLES.md).

Each ``sources/analysis-<country>-<slug>/`` directory records the external
estimates found for one PolicyEngine analysis and the analysis's own
published estimates. This ingest puts them on the scorecard:

- every staged claim the database can hold becomes a claim, held out
  (another producer's estimate of the analysis's world is a comparator,
  never a calibration target: Max, 2026-08-02), with
  ``conditions.analysis`` naming the analysis so its claims are retrievable
  together and never collide with a producer-level source staging the same
  publication;
- a compared claim gets the analysis's own figure recorded in analysis.json
  with a pin to its results file, and the status its annotation gives
  (``comparable``, or ``constructed`` across two worlds, when none does; a
  gap still pending on its issue keeps that status and says so);
- an uncompared claim set beside its nearest estimate gets that figure as
  its result, labelled with the mismatch its annotation states, so the
  number is never hidden;
- earlier figures of the same estimate (``superseded_estimates``) are kept
  as older results on the same claim: history, not state;
- a claim with no PolicyEngine figure near it is published without a
  result, and ``conditions.pe_missing`` says why.

Rows the database cannot hold are tallied, not dropped silently: a claim
with a proposed metric or unit (harvest rule 2) waits for its vocabulary
decision, and a restated government figure is dropped under the #86 rule
(the producer did not compute it). Both stay in the directory and in the
published index.

Same contract as every ingest here: the directory is validated first
(scorecard_db/comparables.py), the replacement is one transaction keyed on
``publication.registry``, and an invalid directory fails the build.

    PYTHONPATH=. python -m scorecard_db.ingest_analysis_comparables data/scorecard.db
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from . import comparables as cmp
from .baselines import BASELINES
from .db import LANE_SQL, RESULTS_SQL, SCORES_SQL, ScorecardDB
from .harvest import REPO, finish, parse_window, policy_ref, with_baseline_condition
from .models import (
    CURRENT_LAW_DESCRIPTOR,
    ComparisonStatus,
    ExternalScore,
    Metric,
    PEResult,
    ReformRef,
    TimeBasis,
    UnitConcept,
    baseline_key,
)

REGISTRY = "analysis_comparables"
# One mission-control lane per country: the app files a lane under one country.
LANES = {
    "UK": "analysis-comparables-uk",
    "US": "analysis-comparables-us",
}
LANE_FEED_META = {
    lane: {
        "source": "Pre-publish comparables",
        "area": "external estimates logged in comparables searches for PolicyEngine analyses",
        "mode": 2,
        "country": country,
    }
    for country, lane in LANES.items()
}
FIRST_SEARCH_DATE = "2026-10-21"


def _value_kind(unit: str) -> str:
    """ExternalScore.value_kind for a unit concept (count | share | percent |
    index | usd | gbp | eur | nzd), as the other ingests set it."""
    if unit.startswith("gbp"):
        return "gbp"
    if unit.startswith("usd"):
        return "usd"
    if unit in ("eur", "nzd", "share"):
        return unit
    if unit.startswith("percent"):
        return "percent"
    if unit == "index_0_1":
        return "index"
    return "count"


_PLURALS = {"analysis": "analyses"}


def _plural(n: int, word: str) -> str:
    return f"{n} {word if n == 1 else _PLURALS.get(word, word + 's')}"


def _baseline_descriptor(label: str | None) -> dict | None:
    if label is None:
        return None
    for descriptor, registered, *_ in BASELINES:
        if registered == label:
            return None if descriptor == CURRENT_LAW_DESCRIPTOR else descriptor
    raise ValueError(f"baseline {label!r} is not registered")


def _reform(
    record: cmp.AnalysisRecord, world: str, baseline_label: str | None
) -> ReformRef:
    if world == cmp.BASELINE_WORLD:
        return ReformRef()
    policy = record.analysis["worlds"][world]["policy"]
    return policy_ref(policy, baseline=_baseline_descriptor(baseline_label))


def _engine_version(estimate: dict) -> str:
    engine = estimate["provenance"]["engine"]
    return " ".join(f"{name}=={version}" for name, version in sorted(engine.items()))


def _dated(row: dict) -> str:
    """The year or years a figure covers, and whether it is their total or average."""
    window = cmp._condition(row, "window")
    years = "{:04d}-{:04d}".format(*window) if window else row["period"]
    kind = cmp._condition(row, "window_kind")
    return " ".join(str(p) for p in (years, row["time_basis"], kind) if p)


def stage(root: Path = cmp.SOURCES) -> tuple[list[ExternalScore], list[PEResult], dict]:
    producers, policy = cmp.load_producers(), cmp.load_policy()
    scores: list[ExternalScore] = []
    results: list[PEResult] = []
    tally = {
        country: {
            "analyses": 0,
            "claims": 0,
            "results": 0,
            "not_compared": 0,
            "skipped": {},
        }
        for country in LANES
    }
    for directory in cmp.analysis_dirs(root):
        record = cmp.load_analysis(directory)
        errors = cmp.validate(record, producers, policy)
        if errors:
            raise ValueError(
                f"{directory.name} is not a complete record:\n  " + "\n  ".join(errors)
            )
        a = record.analysis
        if a["country"] not in LANES:
            raise ValueError(
                f"{directory.name}: no mission-control lane for {a['country']}"
            )
        t = tally[a["country"]]
        t["analyses"] += 1
        estimates = {e["key"]: e for e in a.get("pe_estimates") or []}
        evaluation = {row["key"]: row for row in cmp.evaluate(record, policy)}
        notes = {}
        for note in record.annotations:
            for key in note["claims"]:
                notes[key] = note
        for c in record.claims:
            if c["attribution"] == "restated":
                t["skipped"]["restated"] = t["skipped"].get("restated", 0) + 1
                continue
            if c.get("metric") is None or c.get("unit_concept") is None:
                t["skipped"]["proposed_vocabulary"] = (
                    t["skipped"].get("proposed_vocabulary", 0) + 1
                )
                continue
            reform = _reform(record, c["world"], c.get("baseline_policy"))
            conditions = {
                **c["conditions"],
                # the app files a row under conditions.country (US when absent)
                "country": a["country"],
                "analysis": a["id"],
                "analysis_claim": c["key"],
                "benchmark_class": c["benchmark_class"],
                "value_verbatim": c["value_raw"],
            }
            # only the claim's own kind says whether it is a bound or a total
            conditions.pop("estimate_kind", None)
            if c["value_kind"] != "point":
                conditions["estimate_kind"] = c["value_kind"]
            with_baseline_condition(conditions, reform)
            row = evaluation[c["key"]]
            if not c.get("compare_to"):
                conditions["pe_missing"] = c["pe_missing"]
            publication = {
                **{
                    k: c["publication"][k]
                    for k in ("title", "url", "date", "publisher", "locator")
                },
                "primary_sha256": c["publication"]["primary_sha256"],
                "table": c["source_table"],
                "quote": c["quote"],
                "registry": REGISTRY,
                "country": a["country"],
                "analysis_url": a["url"],
            }
            if "reading" in c:
                publication["reading"] = c["reading"]
            if not row["estimate"] and not row["nearest"]:
                publication["publish_without_result"] = True
            period_start = period_end = None
            window = conditions.get("window")
            if window is not None:
                publication["window"] = window
                period_start, period_end = parse_window(window)
                # Keep the public claim ID stable across equivalent spellings.
                conditions["window"] = f"{period_start:04d}-{period_end:04d}"
            score = ExternalScore(
                source=c["source"],
                metric=Metric(c["metric"]),
                unit_concept=UnitConcept(c["unit_concept"]),
                period=c["period"],
                period_start=period_start,
                period_end=period_end,
                time_basis=TimeBasis(c["time_basis"]),
                value=float(c["value"]),
                conditions=conditions,
                reform=reform,
                calibration_relationship="held_out",
                source_model=c.get("source_model"),
                source_column=c["source_column"],
                publication=publication,
                value_kind=_value_kind(c["unit_concept"]),
                status="ok",
            )
            scores.append(score)
            t["claims"] += 1
            if not row["estimate"] and not row["nearest"]:
                t["not_compared"] += 1
                continue
            # A compared claim carries the analysis's figure with its record's
            # status; an uncompared claim on the same quantity carries its
            # nearest estimate, labelled with the mismatch its annotation states.
            est = estimates[row["estimate"] or row["nearest"]]
            note = notes.get(c["key"])
            status = row["status"]
            if not row["estimate"]:
                t["not_compared"] += 1
            annotations = []
            if note:
                annotations.append(f"{note['id']}: {note['cause']}")
                if status == "pending":
                    # The index keeps the pending promotion hold. The
                    # database describes the pairing itself.
                    if not row["estimate"]:
                        status = ComparisonStatus.CONCEPT_MISMATCH.value
                    elif cmp._world_definition(c, a["worlds"]) != cmp._world_definition(
                        est, a["worlds"]
                    ):
                        status = ComparisonStatus.CONSTRUCTED.value
                    else:
                        status = ComparisonStatus.COMPARABLE.value
                    annotations.append(
                        f"difference unresolved, tracked at {note['tracking_issue']}"
                    )
            # A publication PolicyEngine took down keeps its figures as that
            # publication's, and each result says so.
            withdrawn = (
                {"withdrawn_on": a["withdrawn"]["on"]} if a.get("withdrawn") else {}
            )
            world_baseline = a["worlds"].get(est["world"], {}).get("baseline")
            executed = _baseline_descriptor(world_baseline) or CURRENT_LAW_DESCRIPTOR
            history = [
                e for e in a.get("superseded_estimates") or [] if e["key"] == est["key"]
            ]
            for version in [est, *history]:
                prov = version["provenance"]
                details = {}
                if version["unit_concept"] != c["unit_concept"]:
                    details["unit_concept"] = version["unit_concept"]
                dated = [_dated(r) for r in (version, c)]
                if dated[0] != dated[1]:
                    details["period"] = dated[0]
                if place := version["conditions"].get("geography"):
                    details["geography"] = place
                computed_at = cmp.computed_at_utc(prov["computed_at"])
                assert computed_at is not None  # validated before staging
                results.append(
                    PEResult(
                        claim_id=score.claim_id(),
                        computed_value=float(version["value"]),
                        status=ComparisonStatus(status),
                        engine_version=_engine_version(version),
                        data_bundle=prov["dataset"],
                        pe_construction=json.dumps(
                            {
                                "analysis": a["id"],
                                "estimate": version["key"],
                                "repo": prov["repo"],
                                "commit": prov["commit"],
                                "path": prov["path"],
                                "sha256": prov["sha256"],
                                "field": prov["field"],
                                "relation": row["relation"],
                                "compared": bool(row["estimate"]),
                                "superseded_on": version.get("superseded_on"),
                                **withdrawn,
                                **details,
                            },
                            sort_keys=True,
                        ),
                        run_id=f"analysis:{a['id']}@{prov['commit'][:7]}",
                        computed_at=computed_at.isoformat(),
                        annotations=annotations,
                        baseline_key=baseline_key(executed),
                    )
                )
                t["results"] += 1
    return finish(scores, REGISTRY), results, tally


def ingest(db_path: Path) -> dict:
    scores, results, tally = stage()
    db = ScorecardDB(db_path)
    from .baselines import register_baselines_txn
    from .ingest_harvest import sync_lane_feed

    with db.conn:
        existing = [
            r[0]
            for r in db.conn.execute(
                "SELECT claim_id FROM external_scores"
                " WHERE json_extract(publication, '$.registry') = ?",
                (REGISTRY,),
            )
        ]
        db.conn.executemany(
            "DELETE FROM pe_results WHERE claim_id = ?", [(c,) for c in existing]
        )
        db.conn.executemany(
            "DELETE FROM external_scores WHERE claim_id = ?", [(c,) for c in existing]
        )
        collisions = [
            s.claim_id()
            for s in scores
            if db.conn.execute(
                "SELECT 1 FROM external_scores WHERE claim_id = ?", (s.claim_id(),)
            ).fetchone()
        ]
        if collisions:
            raise ValueError(
                f"analysis claims collide with existing claims: {collisions[:3]}"
            )
        db.conn.executemany(SCORES_SQL, [ScorecardDB.score_row(s) for s in scores])
        db.conn.executemany(RESULTS_SQL, [ScorecardDB.result_row(r) for r in results])
        register_baselines_txn(db)
        updated = max(
            (
                s["date"]
                for d in cmp.analysis_dirs()
                for s in cmp.load_analysis(d).search_log.get("searches", [])
            ),
            default=FIRST_SEARCH_DATE,
        )
        for country, lane in LANES.items():
            t = tally[country]
            stage_name = (
                "computed"
                if t["results"]
                else ("ingested" if t["claims"] else "registered")
            )
            detail = (
                f"{_plural(t['analyses'], 'analysis')} searched, "
                f"{_plural(t['claims'], 'claim')}, "
                f"{_plural(t['results'], 'PolicyEngine result')} beside them"
            )
            db.conn.execute(LANE_SQL, (lane, stage_name, detail, updated))
    sync_lane_feed(db, REPO / "data" / "lanes.json", updated, lanes=LANE_FEED_META)
    db.close()
    return tally


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/scorecard.db")
    print(json.dumps(ingest(out), indent=1))

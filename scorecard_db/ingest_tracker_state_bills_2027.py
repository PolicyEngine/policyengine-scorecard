"""Ingest the state bills PolicyEngine's state legislative tracker approved
from the 2027 sessions on (lane tracker-state-bills-2027).

The lane grows by a daily pull request (.github/workflows/
tracker-state-bills-pr.yml): every bill the tracker has approved (its review
PR merged, so research.status = 'published' and approved_at is set) and
scored, except the bills lane tracker-state-bills holds from its 4 December
2026 snapshot. Inputs:

    data/externals/tracker-state-bills-2027.json  the adapter's claim rows
        (sources/tracker-state-bills-2027/adapter.py, from the pinned
        snapshots in raw/)
    sources/tracker-state-bills-2027/annotations.json  lane-wide notes, each
        with a basis

Claims: each comparison row the tracker stores (validation_metadata.
comparisons; its contract's section 3), with its tier, kind and source, and
a fiscal-note claim without a value (suppressed) for a bill with no
fiscal-note row. ``program`` is the state's own income tax
(``<st>_income_tax``), as in lane tracker-state-bills, so App v3 links a
State's reform only to that State's claims. Every claim is marked
publication["registry"] = "state_legislative_tracker_2027" and replaced
wholesale; the 2026 lane's rows (registry "state_legislative_tracker") are
never touched.

Results: PolicyEngine's value is the estimate the tracker published, the
figure the bill's App v3 report shows (reform_impacts.budgetary_impact.
stateRevenueImpact for model_notes.analysis_year), recorded with the engine
(policyengine_us_version) and dataset the tracker stored, as lane
tracker-state-bills keeps the tracker's stored estimate as an earlier
result. Each scoring run the snapshots hold is one result, so a re-scored
bill keeps its earlier figure in the claim's history. The result is
``constructed`` when its year is the claim's (a fiscal year's counterpart is
the tax year filed in it), ``concept_mismatch`` when it is for another year,
and ``not_computed`` without a value for a multi-year row, which the
tracker's contract does not compare. A result on an ACS local-area release
that ingest_reform_validation lists is marked dataset "acs_local".

    PYTHONPATH=. python -m scorecard_db.ingest_tracker_state_bills_2027 data/scorecard.db
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .db import LANE_SQL, LOCAL_AREA_DATASET, RESULTS_SQL, SCORES_SQL, ScorecardDB
from .harvest import REPO, finish, policy_ref, require_fields
from .ingest_reform_validation import COUNTRIES
from .models import (
    BASELINE,
    STANDARD_CONDITIONS,
    ComparisonStatus,
    ExternalScore,
    Metric,
    PEResult,
    TimeBasis,
    UnitConcept,
)
from .relationships import us_source_relationship

LANE_ID = "tracker-state-bills-2027"
EXTERNALS = REPO / "data" / "externals" / f"{LANE_ID}.json"
SOURCE_DIR = REPO / "sources" / LANE_ID
REGISTRY_MARK = "state_legislative_tracker_2027"
SOURCE_MODEL = "as_compared_by_state_legislative_tracker"
RUN_PREFIX = "tracker-published-"
# The lane's first day; afterwards its newest snapshot's date.
REGISTERED = "2026-12-30"
LANE_FEED_META = {
    "source": "PolicyEngine state legislative tracker",
    "area": "Approved state bills from 2027: fiscal notes + outside analyses",
    "mode": 2,
    "country": "US",
}

_KNOWN_FIELDS = frozenset(
    {
        "analysis_year",
        "app_report_url",
        "approved_at",
        "bill",
        "claim_source",
        "estimate",
        "fy",
        "kind",
        "multi_year",
        "note",
        "pe_results",
        "period",
        "period_basis",
        "period_end",
        "period_start",
        "program",
        "review_pr_url",
        "session_year",
        "source_column",
        "source_name",
        "source_row_id",
        "state",
        "status",
        "tax_year",
        "tier",
        "time_basis",
        "title",
        "tracker_band",
        "tracker_pe_estimate",
        "tracker_ratio",
        "tracker_url",
        "url",
        "value",
        "window",
        "window_kind",
    }
)


def _load(path: Path = EXTERNALS) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(
            f"{path} missing — run python3 sources/{LANE_ID}/adapter.py"
        )
    rows = json.loads(path.read_text())
    for row in rows:
        require_fields(row, _KNOWN_FIELDS, LANE_ID)
    return rows


def policy_slug(bill: str) -> str:
    """'ga-hb12-2027' -> 'state.ga.hb12-2027' (the registry's form)."""
    state, rest = bill.split("-", 1)
    return f"state.{state}.{rest}"


def _window(row: dict) -> str:
    basis = row["period_basis"]
    if basis == "no_estimate":
        return f"no fiscal note compared (tax year {row['period']})"
    if basis == "state_fiscal_year":
        return f"FY {row['fy']}"
    if basis in ("fiscal_years_total", "window_total"):
        fy = "FY " if basis == "fiscal_years_total" else ""
        return f"{fy}{row['period_start']}-{row['period_end']} total"
    if basis == "tax_year":
        return f"tax year {row['period']}"
    if basis == "multi_year_unstated":
        return f"multi-year ({row['window']})"
    if basis == "window_unread":
        return f"{row['window']} (read as tax year {row['period']})"
    return f"year unstated (tax year {row['period']}, the tracker's analysis year)"


def _claim(row: dict) -> ExternalScore:
    conditions = {
        "geography": row["state"],
        "program": row["program"],
        "measure": row["bill"],
        "period_basis": row["period_basis"],
        "benchmark_class": "different_model",
    }
    if row["estimate"] == "comparison":
        # the source as the tracker names it: two estimators the lane files
        # under one slug stay two claims
        conditions["line_item"] = row["source_name"]
    for key in ("fy", "window_kind", "source_row_id"):
        if row.get(key):
            conditions[key] = row[key]
    unknown = set(conditions) - STANDARD_CONDITIONS
    if unknown:
        raise ValueError(f"conditions outside STANDARD_CONDITIONS: {sorted(unknown)}")
    relationship, _ = us_source_relationship(
        row["claim_source"], row["program"], Metric.REVENUE_CHANGE
    )
    absent = row["estimate"] == "fiscal_note_absent"
    publication = {
        "registry": REGISTRY_MARK,
        "title": (
            "Fiscal note: not compared by PolicyEngine's state legislative tracker"
            if absent
            else f"{row['source_name']}, as compared by PolicyEngine's state "
            "legislative tracker"
        ),
        "name": f"{row['state']} — {row['title']} (tracker {row['bill']})",
        "url": row["url"] or row["tracker_url"] or "",
        "window": _window(row),
        "estimator": "" if absent else row["source_name"],
        "tier": row["tier"],
        "kind": row["kind"],
        "tracker_id": row["bill"],
        "tracker_status": "published",
        "tracker_url": row["tracker_url"] or "",
        "approved_at": row["approved_at"],
        "review_pr_url": row["review_pr_url"] or "",
        "app_report_url": row["app_report_url"] or "",
    }
    if row["session_year"] is not None:
        publication["session_year"] = row["session_year"]
    if row["tracker_band"] or row["multi_year"]:
        publication["tracker_band"] = (
            "multi-year window, not compared"
            if row["multi_year"]
            else row["tracker_band"]
        )
    return ExternalScore(
        source=row["claim_source"],
        source_model=SOURCE_MODEL,
        metric=Metric.REVENUE_CHANGE,
        unit_concept=UnitConcept.USD,
        period=row["period"],
        time_basis=TimeBasis(row["time_basis"]),
        value=row["value"],
        conditions=conditions,
        reform=policy_ref(policy_slug(row["bill"])),
        calibration_relationship=relationship,
        source_column=row["source_column"],
        publication=publication,
        value_kind="usd",
        status=row["status"],
        period_start=row.get("period_start"),
        period_end=row.get("period_end"),
    )


def stage(rows: list[dict] | None = None) -> list[ExternalScore]:
    rows = _load() if rows is None else rows
    return finish([_claim(row) for row in rows], LANE_ID)


def _annotations(row: dict) -> list[str]:
    spec = json.loads((SOURCE_DIR / "annotations.json").read_text())
    out = []
    for a in spec["annotations"]:
        if not a.get("basis"):
            raise ValueError(f"annotation {a['id']} has no basis")
        if "period_basis" in a and row["period_basis"] not in a["period_basis"]:
            continue
        if a.get("no_estimate") and row["estimate"] != "fiscal_note_absent":
            continue
        if a.get("multi_year") and not row["multi_year"]:
            continue
        out.append(a["text"])
    return out


def _millions(x: float) -> str:
    return f"{'-' if x < 0 else ''}${abs(x) / 1e6:,.1f}M"


def _bundle(pe: dict) -> tuple[str, str | None]:
    """(data_bundle, dataset): a listed ACS local-area release is the
    release itself on dataset acs_local (never recognized by name)."""
    name, version = pe["dataset_name"], pe["dataset_version"]
    if version in COUNTRIES["US"]["local_area_releases"]:
        return version, LOCAL_AREA_DATASET
    named = "@".join(str(x) for x in (name, version) if x)
    return named or "unrecorded", None


_SCORED_VIA = {
    "public_api": "through API v1 (the economy result's state_tax_revenue_impact)",
    "api_v2": "through API v2 (the economy report's state tax revenue impact)",
}


def results(scores: list[ExternalScore], rows: list[dict]) -> list[PEResult]:
    out = []
    for score, row in zip(scores, rows):
        lane_notes = _annotations(row)
        for pe in row["pe_results"]:
            bundle, dataset = _bundle(pe)
            year = pe["analysis_year"]
            notes = []
            if row["multi_year"]:
                status, value = ComparisonStatus.NOT_COMPUTED, None
                notes.append(
                    f"Not compared: the estimate covers {row['window'] or 'more than one year'}; "
                    f"the tracker's published estimate, {_millions(pe['value'])}, "
                    f"is for tax year {year}."
                )
            else:
                value = pe["value"]
                if row["tax_year"] == year:
                    status = ComparisonStatus.CONSTRUCTED
                else:
                    status = ComparisonStatus.CONCEPT_MISMATCH
                    notes.append(
                        f"The tracker's published estimate is for tax year {year}; "
                        f"this estimate's year is tax year {row['tax_year']}."
                    )
            if row["note"]:
                notes.append(f"The tracker's note on this row: {row['note']}")
            stored = row["tracker_pe_estimate"]
            if (
                pe is row["pe_results"][-1]
                and isinstance(stored, (int, float))
                and abs(stored - pe["value"]) > 0.5
            ):
                notes.append(
                    f"The tracker compared this row with {_millions(stored)}; its "
                    f"published estimate is now {_millions(pe['value'])}."
                )
            if pe["app_report_url"]:
                notes.append(f"The bill's App v3 report: {pe['app_report_url']}")
            via = _SCORED_VIA.get(
                pe["scored_via"],
                "by the tracker's own run (state_income_tax summed over tax units)",
            )
            digest = hashlib.sha256(
                json.dumps(pe, sort_keys=True).encode()
            ).hexdigest()[:12]
            out.append(
                PEResult(
                    claim_id=score.claim_id(),
                    computed_value=value,
                    status=status,
                    engine_version=pe["engine_version"],
                    data_bundle=bundle,
                    pe_construction=(
                        "reform_delta:state tax revenue as the tracker published it "
                        "(reform_impacts.budgetary_impact.stateRevenueImpact), "
                        f"policyengine-us {pe['engine_version']} on "
                        f"{bundle}, tax year {year}, scored {via}; "
                        f"snapshot raw/{pe['snapshot']}."
                    ),
                    run_id=f"{RUN_PREFIX}{row['bill']}-{digest}",
                    computed_at=pe["computed_at"],
                    annotations=lane_notes + notes,
                    baseline_key=BASELINE.baseline_key(),
                    policyengine_variables=["state_income_tax"],
                    dataset=dataset,
                )
            )
    return out


def updated(rows: list[dict]) -> str:
    """The lane's date: its newest snapshot's, else its first day."""
    dates = [pe["snapshot"] for row in rows for pe in row["pe_results"]]
    if not dates:
        return REGISTERED
    stamp = max(dates).removeprefix(f"{LANE_ID}-")[:8]
    return f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"


def ingest(db_path: Path, externals: Path = EXTERNALS) -> dict:
    rows = _load(externals)
    scores = stage(rows)
    pe = results(scores, rows)
    expected = sum(len(row["pe_results"]) for row in rows)
    counts = {"claims": len(scores), "results": len(pe)}
    if len(pe) != expected or any(not row["pe_results"] for row in rows):
        raise ValueError(f"result accounting drifted: {counts}, want {expected}")
    db = ScorecardDB(db_path)

    from .baselines import register_baselines_txn
    from .ingest_harvest import sync_lane_feed

    marked = (
        "SELECT claim_id FROM external_scores"
        " WHERE json_extract(publication, '$.registry') = ?"
    )
    bills = len({row["bill"] for row in rows})
    date = updated(rows)
    with db.conn:
        db.conn.execute(
            f"DELETE FROM pe_results WHERE claim_id IN ({marked})", (REGISTRY_MARK,)
        )
        db.conn.execute(
            "DELETE FROM external_scores WHERE json_extract(publication, "
            "'$.registry') = ?",
            (REGISTRY_MARK,),
        )
        db.conn.executemany(SCORES_SQL, [ScorecardDB.score_row(s) for s in scores])
        db.conn.executemany(RESULTS_SQL, [ScorecardDB.result_row(r) for r in pe])
        register_baselines_txn(db)
        if rows:
            latest = {r.claim_id: r for r in pe}
            with_value = sum(r.computed_value is not None for r in latest.values())
            stage_name = "computed"
            detail = (
                f"{with_value} of {len(scores)} claims computed — {bills} state "
                "bills the tracker approved and scored since the 2026 snapshot: "
                "each comparison row it stores, and a fiscal-note claim without a "
                "value for each bill with none; PolicyEngine's value is the "
                "tracker's published estimate (multi-year rows not compared)"
            )
        else:
            stage_name = "registered"
            detail = (
                "No bill yet: a daily pull request adds each state bill the "
                "tracker approves and scores (approved_at set when its review PR "
                "merges), with the tracker's published estimate"
            )
        db.conn.execute(LANE_SQL, (LANE_ID, stage_name, detail, date))
    sync_lane_feed(
        db,
        REPO / "data" / "lanes.json",
        date,
        lanes={LANE_ID: LANE_FEED_META},
    )
    db.close()
    return counts


if __name__ == "__main__":
    import sys

    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/scorecard.db")
    print(json.dumps(ingest(out), indent=1))

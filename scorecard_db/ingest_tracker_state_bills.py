"""Ingest the 2026 state bills of PolicyEngine's state legislative tracker
with their PolicyEngine counterparts (lane tracker-state-bills).

Every state bill the tracker scored in 2026 (73: 45 published, 28 in
review), compared against each bill's fiscal note and outside analyses as
the tracker stores them. Inputs:

    data/externals/tracker-state-bills.json  the adapter's claim rows (QC'd
        there against raw/tracker-state-bills-20261204.json and
        curation.json)
    sources/tracker-state-bills/pe/us-6.2.1-acs-local.json  the re-scores
        (pipeline/campaign_us/tracker_state_bills.py, on Modal: the stored
        reform against its stored baseline, policyengine-us 2.2.1, each
        state's slice of the ACS local-area release)
    sources/tracker-state-bills/curation.json  bill-level statuses
        (pe_override), notes and reform translations
    sources/tracker-state-bills/annotations.json  lane-wide concept deltas,
        each with a basis

Claims (112): 54 stored estimates — fiscal notes (``<st>_fiscal_note``),
executive (``<st>_executive``) and legislative (``<st>_legislature``)
figures, and think-tank analyses (one slug per organization) — and, for
each of the 58 bills whose fiscal note the tracker does not store, a
fiscal-note claim without a value (suppressed), so every bill appears.
``program`` is the state's own income tax (``<st>_income_tax``; Maryland's
county line is ``md_local_income_tax``), so App v3 links a State's reform
only to that State's claims. Every claim is marked
publication["registry"] = "state_legislative_tracker" (and source_model
"as_stored_by_state_legislative_tracker", which keeps it apart from other
lanes' rows for the same source) and replaced wholesale.

Results: every claim gets the re-score, its latest result, on the ACS
local-area dataset (``dataset: "acs_local"``): the sum over the claim's
tax years (``pe_years``) of reform-minus-baseline ``<st>_income_tax``.
Status is the curated one (``constructed``, or ``concept_mismatch`` where
the claim measures something else), or the bill's ``pe_override``
(``not_computed``, with its reason and the stored reform's measured effect)
where the stored reform no longer scores the bill on policyengine-us 2.2.1.
Where the tracker stored its own estimate for every one of those tax years,
that estimate is kept as an earlier result (engine and dataset as stored),
so the published figure stays in the claim's history.

    PYTHONPATH=. python -m scorecard_db.ingest_tracker_state_bills data/scorecard.db
"""

from __future__ import annotations

import json
from pathlib import Path

from .db import LANE_SQL, LOCAL_AREA_DATASET, RESULTS_SQL, SCORES_SQL, ScorecardDB
from .harvest import REPO, finish, policy_ref, require_fields
from .models import (
    BASELINE,
    STANDARD_CONDITIONS,
    ComparisonStatus,
    ExternalScore,
    Metric,
    PEResult,
    TimeBasis,
    UnitConcept,
    baseline_key,
)
from .relationships import us_source_relationship

EXTERNALS = REPO / "data" / "externals" / "tracker-state-bills.json"
SOURCE_DIR = REPO / "sources" / "tracker-state-bills"
STAGED = SOURCE_DIR / "pe" / "us-6.2.1-acs-local.json"
REGISTRY_MARK = "state_legislative_tracker"
SOURCE_MODEL = "as_stored_by_state_legislative_tracker"
RELEASE_ID = "populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z"
ENGINE = "2.2.1"
STORED_RUN_PREFIX = "tracker-stored-"

LANE_ID = "tracker-state-bills"
LANE_UPDATED = "2026-12-04"
FEED_UPDATED = "2026-12-04"
LANE_FEED_META = {
    "source": "PolicyEngine state legislative tracker",
    "area": "State bills: fiscal notes + outside analyses",
    "mode": 2,
    "country": "US",
}

_KNOWN_FIELDS = frozenset(
    {
        "bill",
        "claim_source",
        "country",
        "estimate",
        "fy",
        "geography",
        "headline_year",
        "metric",
        "notes",
        "pe_measure",
        "pe_status",
        "pe_years",
        "period",
        "period_basis",
        "period_end",
        "period_start",
        "program",
        "publisher",
        "source",
        "source_column",
        "state",
        "statistic",
        "status",
        "tier",
        "time_basis",
        "title",
        "tracker_status",
        "tracker_url",
        "unit_concept",
        "url",
        "value",
        "value_verbatim",
        "window_kind",
    }
)
_EXPECTED = {"claims": 112, "results": 112 + 97}


def _load() -> list[dict]:
    if not EXTERNALS.exists():
        raise FileNotFoundError(
            f"{EXTERNALS} missing — run python3 sources/tracker-state-bills/adapter.py"
        )
    rows = json.loads(EXTERNALS.read_text())
    for row in rows:
        require_fields(row, _KNOWN_FIELDS, LANE_ID)
    return rows


def policy_slug(bill: str) -> str:
    """'al-hb527' -> 'state.al.hb527' (the registry's state.<st>.<bill> form)."""
    state, rest = bill.split("-", 1)
    return f"state.{state}.{rest}"


def _window(row: dict) -> str:
    basis = row["period_basis"]
    if row.get("fy") and basis != "biennium":
        return f"FY {row['fy']}" + (" (partial)" if basis.endswith("partial") else "")
    if basis == "biennium":
        return f"{row['fy']} biennium"
    if basis == "window_total":
        return f"{row['period_start']}-{row['period_end']} total"
    if basis == "no_estimate":
        return f"no fiscal note stored (tax year {row['period']} re-scored)"
    if basis.endswith("_unstated"):
        return f"year unstated (tax year {row['period']}, the tracker's analysis year)"
    return f"{basis.replace('_', ' ')} {row['period']}"


def _claim(row: dict) -> ExternalScore:
    if row["metric"] != "revenue_change" or row["unit_concept"] != "usd":
        raise ValueError(f"{LANE_ID}: unexpected row {row}")
    conditions = {
        "geography": row["geography"],
        "program": row["program"],
        "measure": row["bill"],
        "period_basis": row["period_basis"],
        "value_verbatim": row["value_verbatim"],
        "benchmark_class": "different_model",
    }
    for key in ("fy", "window_kind", "statistic"):
        if row.get(key):
            conditions[key] = row[key]
    unknown = set(conditions) - STANDARD_CONDITIONS
    if unknown:
        raise ValueError(f"conditions outside STANDARD_CONDITIONS: {sorted(unknown)}")
    relationship, _ = us_source_relationship(
        row["claim_source"], row["program"], Metric.REVENUE_CHANGE
    )
    no_estimate = row["estimate"] == "fiscal_note_absent"
    return ExternalScore(
        source=row["claim_source"],
        # the estimators' models are rarely stated; this marks the claims as
        # the tracker's records beside other lanes' rows for the same source
        # (ca_fiscal_note also carries the registry's and lane
        # ca-fiscal-notes' claims)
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
        publication={
            "registry": REGISTRY_MARK,
            "title": (
                "Fiscal note: not stored by PolicyEngine's state legislative tracker"
                if no_estimate
                else f"{row['publisher']}, as stored by PolicyEngine's state "
                "legislative tracker"
            ),
            "name": f"{row['state']} — {row['title']} (tracker {row['bill']})",
            "url": row["url"] or row["tracker_url"] or "",
            "window": _window(row),
            "estimator": row["publisher"] or "",
            "tier": row["tier"],
            "tracker_id": row["bill"],
            "tracker_status": row["tracker_status"],
            "tracker_url": row["tracker_url"] or "",
        },
        value_kind="usd",
        status=row["status"],
        period_start=row.get("period_start"),
        period_end=row.get("period_end"),
    )


def stage() -> list[ExternalScore]:
    return finish([_claim(row) for row in _load()], LANE_ID)


def _annotations(kind: str, row: dict) -> list[str]:
    spec = json.loads((SOURCE_DIR / "annotations.json").read_text())
    out = []
    for a in spec["annotations"]:
        if not a.get("basis"):
            raise ValueError(f"annotation {a['id']} has no basis")
        if a["results"] not in ("all", kind):
            continue
        if "period_basis" in a and row["period_basis"] not in a["period_basis"]:
            continue
        if a.get("no_estimate") and row["estimate"] != "fiscal_note_absent":
            continue
        if a.get("statistic") and not row.get("statistic"):
            continue
        if "tracker_status" in a and row["tracker_status"] != a["tracker_status"]:
            continue
        out.append(a["text"])
    return out


def _millions(x: float) -> str:
    return f"{'-' if x < 0 else ''}${abs(x) / 1e6:,.1f}M"


def _iso(timestamp: str | None) -> str:
    """'2026-02-24 16:50:08.557244+00' -> ISO 8601 with a colon offset."""
    if not timestamp:
        return ""
    text = timestamp.replace(" ", "T", 1)
    if text.endswith(("+00", "-00")):
        text += ":00"
    return text


def executed_baseline(bill: str, params: dict) -> dict:
    if not params:
        return BASELINE.baseline_descriptor()
    return {"policy": "pre_" + bill.replace("-", "_"), "params": params}


def results(scores: list[ExternalScore], rows: list[dict]) -> list[PEResult]:
    staged = json.loads(STAGED.read_text())
    prov = staged["provenance"]
    if (prov["engine_version"], prov["data_bundle"]) != (ENGINE, RELEASE_ID):
        raise ValueError(f"staged PE file is {prov}, want {ENGINE} on {RELEASE_ID}")
    curation = json.loads((SOURCE_DIR / "curation.json").read_text())["bills"]
    out = []
    for score, row in zip(scores, rows):
        bill = row["bill"]
        pe = staged["bills"][bill]
        curated = curation[bill]
        override = curated.get("pe_override")
        years = row["pe_years"]
        key = (
            "change"
            if row["pe_measure"] == pe["measure"]
            else f"{row['pe_measure']}_change"
        )
        notes = list(row["notes"]) + list(curated.get("notes", []))
        translation = curated.get("reform_translation")
        if translation:
            notes.append(f"Reform translation: {translation['basis']}")
        cells = [pe["years"].get(str(y)) for y in years] if pe["run"] else []
        measured = sum(c[key] for c in cells) if pe["run"] else None
        if pe["run"]:
            line = (
                f"Measured: the re-score is {_millions(measured)} for tax year"
                f"{'s' if len(years) > 1 else ''} {', '.join(map(str, years))}"
            )
            if len(years) > 1:
                first, last = cells[0][key], cells[-1][key]
                line += (
                    f" ({years[0]}: {_millions(first)}; {years[-1]}: {_millions(last)})"
                )
            stored_n = sum(len(v) for v in pe["baseline_stored"].values())
            if stored_n:
                kept = sum(len(v) for v in pe["baseline_executed"].values())
                line += (
                    f"; the baseline applies {kept} of the {stored_n} stored "
                    "baseline_params entries (those that differ from current law)"
                )
            if curated.get("top_income"):
                cell = pe["years"][str(years[0])]
                line += (
                    f"; the slice has {cell['tax_units_agi_over_1m']:,.0f} tax units "
                    f"with AGI above $1 million and {cell['tax_units_agi_over_5m']:,.0f} "
                    f"above $5 million (weighted, tax year {years[0]})"
                )
            headline = pe["years"].get(str(pe["headline_year"]))
            stored = pe["stored"].get(str(pe["headline_year"]))
            if headline is not None and stored is not None:
                line += (
                    f"; for the tracker's analysis year {pe['headline_year']}, "
                    f"state_income_tax changes {_millions(headline['state_income_tax_change'])}"
                    f" against the {_millions(stored)} the tracker stored at "
                    f"policyengine-us {pe['stored_engine']}"
                )
            notes.append(line + ".")
        if override:
            status = ComparisonStatus(override["status"])
            value = None
            notes.insert(0, override["reason"])
        else:
            status = ComparisonStatus(row["pe_status"])
            value = float(measured)
            if value == 0.0 and row["value"] != 0.0:
                raise ValueError(f"{bill} {row['estimate']}: re-score is exactly zero")
        construction = (
            f"{staged['pe_construction']} Tax year"
            f"{'s' if len(years) > 1 else ''} {', '.join(map(str, years))}"
            + (" summed" if len(years) > 1 else "")
            + (f"; measure {row['pe_measure']}" if key != "change" else "")
            + "."
        )
        out.append(
            PEResult(
                claim_id=score.claim_id(),
                computed_value=value,
                status=status,
                engine_version=prov["engine_version"],
                data_bundle=prov["data_bundle"],
                pe_construction=construction,
                run_id=staged["run_id"],
                computed_at=staged["computed_at"],
                annotations=notes + _annotations("rescore", row),
                baseline_key=baseline_key(
                    executed_baseline(bill, pe["baseline_executed"])
                ),
                policyengine_variables=[row["pe_measure"]],
                dataset=LOCAL_AREA_DATASET,
            )
        )
        stored = pe["stored"]
        if (
            key == "change"
            and pe["stored_engine"]
            and all(str(y) in stored for y in years)
        ):
            dataset = pe["stored_dataset"] or "unrecorded"
            out.append(
                PEResult(
                    claim_id=score.claim_id(),
                    computed_value=float(sum(stored[str(y)] for y in years)),
                    status=ComparisonStatus(row["pe_status"]),
                    engine_version=pe["stored_engine"],
                    data_bundle=f"tracker-us-data-{dataset.rsplit(' ', 1)[-1]}",
                    pe_construction=(
                        "reform_delta:state_income_tax as the tracker stored it "
                        "(reform_impacts.budgetary_impact and model_notes."
                        f"impacts_by_year), policyengine-us {pe['stored_engine']} on "
                        f"{dataset} state files, tax year"
                        f"{'s' if len(years) > 1 else ''} "
                        f"{', '.join(map(str, years))}."
                    ),
                    run_id=f"{STORED_RUN_PREFIX}{bill}",
                    computed_at=_iso(pe["stored_computed_at"]),
                    annotations=list(row["notes"]) + _annotations("stored", row),
                    # The later re-score's overrides are not evidence about
                    # this earlier engine's run (tracker-state-bills/NOTES.md).
                    baseline_key=BASELINE.baseline_key(),
                    policyengine_variables=["state_income_tax"],
                )
            )
    return out


def ingest(db_path: Path) -> dict:
    rows = _load()
    scores = finish([_claim(row) for row in rows], LANE_ID)
    pe = results(scores, rows)
    counts = {"claims": len(scores), "results": len(pe)}
    if counts != _EXPECTED:
        raise ValueError(f"claim accounting drifted: {counts} != {_EXPECTED}")
    db = ScorecardDB(db_path)

    from .baselines import register_baselines_txn
    from .ingest_harvest import sync_lane_feed

    marked = (
        "SELECT claim_id FROM external_scores"
        " WHERE json_extract(publication, '$.registry') = ?"
    )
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
        with_value = sum(r.computed_value is not None for r in pe if r.dataset)
        curation = json.loads((SOURCE_DIR / "curation.json").read_text())["bills"]
        overridden = sum("pe_override" in b for b in curation.values())
        detail = (
            f"{with_value} of {len(scores)} claims computed — the tracker's 73 2026 "
            "state bills (45 published, 28 in review): 54 stored fiscal-note, "
            "executive, legislative and think-tank estimates, and a fiscal-note "
            "claim without a value for each of the 58 bills with none stored; "
            "re-scored on policyengine-us 2.2.1 and the ACS local-area state "
            f"slices; {overridden} bills not computed (the stored reform no "
            "longer scores the bill)"
        )
        db.conn.execute(LANE_SQL, (LANE_ID, "computed", detail, LANE_UPDATED))
    sync_lane_feed(
        db,
        REPO / "data" / "lanes.json",
        FEED_UPDATED,
        lanes={LANE_ID: LANE_FEED_META},
    )
    db.close()
    return counts


if __name__ == "__main__":
    import sys

    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/scorecard.db")
    print(json.dumps(ingest(out), indent=1))

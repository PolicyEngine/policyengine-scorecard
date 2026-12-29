"""Both consumers must select the same result without reordering the history."""

import json
from dataclasses import replace

import pytest

from scorecard_db import ExternalScore, PEResult, ScorecardDB, export_populations
from scorecard_db.db import LOCAL_AREA_DATASET

CLAIM = ExternalScore(
    source="test",
    metric="revenue_change",
    unit_concept="usd",
    period=2026,
    time_basis="fiscal_year",
    value=100,
    conditions={"geography": "KS"},
)


def _run(value, bundle, hour, run_id="campaign", dataset=None, construction=""):
    # Use the review's result numbers as values so both public outputs
    # identify the winner even when SQLite assigns IDs in reverse order.
    return PEResult(
        claim_id=CLAIM.claim_id(),
        computed_value=value,
        status="comparable",
        engine_version="1",
        data_bundle=bundle,
        run_id=run_id,
        computed_at=f"2026-10-20T{hour:02}:00:00",
        dataset=dataset,
        pe_construction=construction,
    )


GRID = _run(10, "B", 1, "platform-grid-2024")
CAMPAIGN = _run(20, "B", 2)
NEWER = _run(30, "C", 3)
OLD = _run(40, "B", 4, "analysis:old", construction='{"superseded_on":"2026-10-21"}')
CURRENT = _run(50, "B", 5, "analysis:current", construction="{}")
LOCAL_C = _run(60, "C", 6, dataset=LOCAL_AREA_DATASET)
LOCAL_D = _run(70, "D", 7, dataset=LOCAL_AREA_DATASET)
NATIONAL_C = _run(80, "C", 8)


@pytest.mark.parametrize(
    ("runs", "expected", "history"),
    [
        pytest.param([GRID, CAMPAIGN], 10, [10, 20], id="grid-before-campaign"),
        pytest.param([GRID, CAMPAIGN, NEWER], 30, [10, 20, 30], id="newer-bundle"),
        pytest.param([OLD, CURRENT], 50, [40, 50], id="same-day"),
        pytest.param([CURRENT, OLD], 50, [40, 50], id="reversed"),
        pytest.param(
            [CURRENT, replace(OLD, computed_at=CURRENT.computed_at)],
            50,
            [40, 50],
            id="tied-pins",
        ),
        pytest.param([LOCAL_C, LOCAL_D], 70, [60, 70], id="two-locals"),
        pytest.param(
            [LOCAL_C, LOCAL_D, NATIONAL_C],
            70,
            [60, 70, 80],
            id="national-on-first-bundle",
        ),
        pytest.param(
            [GRID, CAMPAIGN, NEWER, OLD, CURRENT, LOCAL_C, LOCAL_D, NATIONAL_C],
            70,
            # Superseded pins precede the time-ordered current results.
            [40, 10, 20, 30, 50, 60, 70, 80],
            id="mixed",
        ),
        pytest.param(
            [CURRENT, replace(OLD, data_bundle="A", computed_at=CURRENT.computed_at)],
            50,
            [40, 50],
            id="tied-pins-across-bundles",
        ),
        pytest.param(
            # The validator forbids a superseded pin newer than the current
            # one; if one gets through, it still must not pick the bundle.
            [
                CURRENT,
                replace(OLD, data_bundle="E", computed_at=NATIONAL_C.computed_at),
            ],
            50,
            [40, 50],
            id="newer-superseded-pin-in-another-bundle",
        ),
        pytest.param(
            [_run(90, "B", 9), CAMPAIGN], 90, [20, 90], id="timestamp-before-id"
        ),
        pytest.param(
            [CAMPAIGN, replace(CAMPAIGN, computed_value=90)],
            90,
            [20, 90],
            id="id-breaks-tie",
        ),
    ],
)
def test_view_and_export_select_latest_result(
    tmp_path, monkeypatch, runs, expected, history
):
    db = ScorecardDB(":memory:")
    db.upsert_scores([CLAIM])
    db.add_results(runs)
    (comparison,) = db.comparisons()

    monkeypatch.setattr(export_populations, "ScorecardDB", lambda path: db)
    monkeypatch.setattr(export_populations, "uk_measures", dict)
    out = tmp_path / "populations.json"
    export_populations.export(db.path, out)
    (row,) = json.loads(out.read_text())["rows"]
    assert (comparison["pe_value"], row["latest"]["value"]) == (expected, expected)
    assert [r["value"] for r in row["results"]] == history

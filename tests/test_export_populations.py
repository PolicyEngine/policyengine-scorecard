"""The populations export: Urban exclusion, uncomputed-claim retention,
per-release ordering, ratio guards, lane sync, and committed-DB integration."""

import json
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scorecard_db import ScorecardDB
from scorecard_db.export_populations import (
    PMD_REGISTRY,
    REPO,
    _compact_rows,
    analysis_release_label,
    export,
    release_label,
    uk_measures,
)
from scorecard_db.models import (
    BASELINE,
    ComparisonStatus,
    ExternalScore,
    Metric,
    PEResult,
    ReformRef,
    TimeBasis,
    UnitConcept,
)

COMMITTED_DB = REPO / "data" / "scorecard.db"
# Lane tracker-state-bills-2027 grows by a daily pull request; every claim it
# stages has a result, so each is a feed row.
TRACKER_2027 = len(
    json.loads(
        (REPO / "data" / "externals" / "tracker-state-bills-2027.json").read_text()
    )
)


def _expand_archive(payload):
    return [
        {
            **payload["common"],
            **row,
            "conditions": {**payload["common_conditions"], **row["conditions"]},
        }
        for row in payload["rows"]
    ]


def _all_rows(payload, directory):
    rows = list(payload["rows"])
    for archive in payload.get("event_archives", []):
        rows.extend(
            _expand_archive(
                json.loads(
                    (directory / archive["path"].removeprefix("data/")).read_text()
                )
            )
        )
    return rows


@given(
    st.lists(
        st.fixed_dictionaries(
            {
                "claim_id": st.text(),
                "external_value": st.one_of(st.none(), st.integers()),
                "conditions": st.dictionaries(
                    st.text(), st.one_of(st.text(), st.none()), max_size=5
                ),
            }
        ),
        min_size=1,
        max_size=12,
    )
)
def test_archive_factoring_preserves_every_value(rows):
    assert _expand_archive(_compact_rows(rows)) == rows


def _claim(source, column, value, **kw):
    return ExternalScore(
        source=source,
        metric=kw.get("metric", Metric.REVENUE_CHANGE),
        unit_concept=UnitConcept.USD,
        period=2026,
        time_basis=TimeBasis.FISCAL_YEAR,
        value=value,
        conditions=kw.get("conditions", {"geography": "US"}),
        reform=BASELINE,
        calibration_relationship=kw.get("relationship", "held_out"),
        source_column=column,
        publication={
            "name": kw.get("name", column),
            "window": "FY2026",
            **(
                {"publish_without_result": True}
                if kw.get("publish_without_result")
                else {}
            ),
        },
        value_kind="usd",
    )


def _result(
    cid,
    value,
    bundle,
    at,
    status=ComparisonStatus.CONSTRUCTED,
    annotations=(),
    dataset=None,
):
    return PEResult(
        claim_id=cid,
        computed_value=value,
        status=status,
        engine_version="1.764.6",
        data_bundle=bundle,
        pe_construction="reform_delta:test",
        run_id="test-run",
        computed_at=at,
        annotations=list(annotations),
        dataset=dataset,
    )


@pytest.fixture()
def memory_db(monkeypatch):
    db = ScorecardDB(":memory:")
    monkeypatch.setattr("scorecard_db.export_populations.ScorecardDB", lambda path: db)
    monkeypatch.setattr("scorecard_db.export_populations.uk_measures", dict)
    return db


@pytest.mark.parametrize(("bundle", "expected"), [("buildo-a", 0), ("buildo-b", 1)])
def test_release_counts_use_distinct_bundles(memory_db, tmp_path, bundle, expected):
    # Two histories of length two. Even distinct bundles can share a release label.
    claim = replace(
        _claim("cbo", "rerun", 100),
        publication={"registry": "analysis_comparables"},
    )
    archived = replace(
        _claim(
            "obr_pmd", "event", 100, conditions={"country": "UK", "fiscal_event": "x"}
        ),
        publication={"registry": PMD_REGISTRY},
    )
    memory_db.upsert_scores([claim, archived])
    memory_db.add_results(
        [
            replace(
                _result(claim.claim_id(), 85, "buildo-a", "2026-10-19"),
                run_id="analysis:old",
                pe_construction='{"compared":true,"superseded_on":"2026-10-20"}',
            ),
            replace(
                _result(claim.claim_id(), 95, bundle, "2026-10-20"),
                run_id="analysis:current",
                pe_construction='{"compared":true}',
            ),
            _result(archived.claim_id(), 85, "buildo-a", "2026-10-19"),
            _result(archived.claim_id(), 95, bundle, "2026-10-20"),
        ]
    )

    out = tmp_path / "populations.json"
    stats = export(memory_db.path, out)
    payload = json.loads(out.read_text())
    summary = payload["summary"]
    assert (
        stats["multi_release_claims"] == summary["multi_release_claims"] == 2 * expected
    )
    assert summary["by_country"]["US"]["multi_release_claims"] == expected
    assert summary["by_country"]["UK"]["multi_release_claims"] == expected
    assert payload["event_archives"][0]["multi_release_claims"] == expected
    assert [len(row["results"]) for row in _all_rows(payload, tmp_path)] == [2, 2]


def test_urban_alias_keeps_analysis_claims_outside_the_grid(memory_db, tmp_path):
    grid = _claim("urban_sotsn", "grid", 100)
    analysis = replace(
        _claim("urban_sotsn", "analysis", 100, conditions={"analysis": "us/example"}),
        publication={"registry": "analysis_comparables"},
    )
    pending = replace(
        analysis,
        conditions={**analysis.conditions, "analysis_claim": "pending"},
        publication={**analysis.publication, "publish_without_result": True},
    )
    memory_db.upsert_scores([grid, analysis, pending])
    memory_db.add_results(
        [
            replace(
                _result(grid.claim_id(), 90, "B", "2026-10-19"),
                run_id="platform-grid-2024",
            ),
            replace(
                _result(analysis.claim_id(), 95, "B", "2026-10-20"),
                run_id="analysis:example",
                pe_construction='{"compared":true}',
            ),
        ]
    )

    out = tmp_path / "populations.json"
    export(memory_db.path, out)
    payload = json.loads(out.read_text())
    assert {row["claim_id"]: row["latest"]["value"] for row in payload["rows"]} == {
        analysis.claim_id(): 95,
        pending.claim_id(): None,
    }
    assert payload["summary"]["by_source"] == {}
    assert payload["summary"]["by_source_in_comparables_records"] == {"urban_sotsn": 2}


@pytest.fixture()
def small_db(tmp_path):
    db = ScorecardDB(tmp_path / "s.db")
    multi = _claim("jct", "multi", 2000.0)
    zero = _claim("cbo", "zero_external", 0.0)
    urban = _claim("urban_sotsn", "urban_row", 5.0)
    uncomputed = _claim("obr", "no_results", 7.0, publish_without_result=True)
    hidden_uncomputed = _claim("tax_foundation", "hidden_no_results", 8.0)
    db.upsert_scores([multi, zero, urban, uncomputed, hidden_uncomputed])
    db.add_results(
        [
            _result(
                multi.claim_id(),
                1500.0,
                "populace-us-2024-buildo-x",
                "2026-07-22",
                annotations=["named axis: FY-vs-CY"],
            ),
            _result(
                multi.claim_id(),
                1000.0,
                "populace-us-2024-sparse-l0-refit-x",
                "2026-07-01",
            ),
            _result(zero.claim_id(), 10.0, "populace-us-2024-buildo-x", "2026-07-22"),
            _result(urban.claim_id(), 5.0, "populace-us-2024-buildo-x", "2026-07-22"),
        ]
    )
    db.diagnose(multi.claim_id(), "vintage", "test rationale", "issue-link")
    db.close()
    return tmp_path / "s.db", multi.claim_id()


def test_export_shape_and_guards(tmp_path, small_db):
    db_path, _ = small_db
    out = tmp_path / "populations.json"
    stats = export(db_path, out_path=out, built="2026-08-05")
    assert stats["rows"] == 3  # urban + unopted uncomputed claims excluded
    payload = json.loads(out.read_text())
    assert payload["built"] == "2026-08-05"
    by_col = {r["source_column"]: r for r in payload["rows"]}
    assert set(by_col) == {"multi", "zero_external", "no_results"}

    m = by_col["multi"]
    # Results ordered by computed_at; latest is the newest.
    assert [r["computed_at"] for r in m["results"]] == [
        "2026-07-01",
        "2026-07-22",
    ]
    assert m["latest"]["value"] == 1500.0
    assert m["latest"]["ratio"] == pytest.approx(0.75)
    assert m["latest"]["delta"] == pytest.approx(-500.0)
    # Result annotations survive the export (the campaign's named axes).
    assert m["latest"]["annotations"] == ["named axis: FY-vs-CY"]
    assert m["results"][0]["annotations"] == []
    assert m["diagnosis"] == {
        "class": "vintage",
        "rationale": "test rationale",
        "action_link": "issue-link",
    }
    assert payload["summary"]["multi_release_claims"] == 1
    assert [r["release"] for r in m["results"]] == ["l0-refit", "buildo"]
    # Only a result on an ACS local-area release names its dataset.
    assert all("dataset" not in r for r in m["results"])

    # Zero external value -> ratio is None, delta still computed.
    z = by_col["zero_external"]
    assert z["latest"]["ratio"] is None
    assert z["latest"]["delta"] == pytest.approx(10.0)
    assert z["diagnosis"] is None

    # Claims awaiting their first model run remain visible without inventing
    # a result-history entry.
    u = by_col["no_results"]
    assert u["results"] == []
    assert u["latest"] == {
        "value": None,
        "status": "not_computed",
        "engine_version": "",
        "data_bundle": "",
        "release": "",
        "construction": "",
        "policyengine_variables": [],
        "computed_at": "",
        "annotations": [],
        "baseline": None,
        "status_effective": "not_computed",
        "ratio": None,
        "delta": None,
    }
    assert payload["summary"]["by_latest_status"]["not_computed"] == 1


def test_pmd_events_are_reachable_without_inflating_initial_feed(tmp_path, small_db):
    db_path, _ = small_db
    db = ScorecardDB(db_path)
    claims = [
        _claim(
            "obr_pmd",
            f"historical_{index}",
            value,
            publish_without_result=True,
            conditions={
                "country": "UK",
                "fiscal_event": event,
                "measure_key": f"historical_measure_{index}",
                "measure": f"Historical measure {index}",
            },
        )
        for index, (event, value) in enumerate(
            [("budget_1970", 0), ("budget_1970", 12), ("spring_budget_2024", -4)]
        )
    ]
    claims = [
        replace(
            claim,
            publication={
                **{
                    key: value
                    for key, value in claim.publication.items()
                    if key != "name"
                },
                "registry": PMD_REGISTRY,
                "title": "Policy measures database (November 2025)",
                "fiscal_event_name": (
                    "Budget 1970"
                    if claim.conditions["fiscal_event"] == "budget_1970"
                    else "Spring Budget 2024"
                ),
            },
        )
        for claim in claims
    ]
    db.upsert_scores(claims)
    # A recorded gap history is visible but supplies no numerical counterpart.
    db.add_results(
        [
            _result(
                claims[2].claim_id(), None, "gap", "2026-10-11", ComparisonStatus.PE_GAP
            )
        ]
    )
    db.close()
    out = tmp_path / "populations.json"
    export(db_path, out_path=out, built="2026-10-11")
    first = out.read_bytes()
    payload = json.loads(first)
    assert len(payload["rows"]) == 3
    assert payload["summary"]["claims"] == 6
    assert payload["summary"]["by_country"]["UK"] == {
        "claims": 3,
        "with_result": 1,
        "with_value": 0,
        "without_result": 2,
        "multi_release_claims": 0,
    }
    assert {archive["label"] for archive in payload["event_archives"]} == {
        "Budget 1970",
        "Spring Budget 2024",
    }
    rows = _all_rows(payload, tmp_path)
    assert len({row["claim_id"] for row in rows}) == len(rows) == 6
    pmd = [row for row in rows if row["source"] == "obr_pmd"]
    assert sorted(row["name"] for row in pmd) == [
        "Historical measure 0",
        "Historical measure 1",
        "Historical measure 2",
    ]
    assert sorted(row["external_value"] for row in pmd) == [-4, 0, 12]
    assert all(row["latest"]["value"] is None for row in pmd)
    shard_bytes = {
        archive["path"]: (tmp_path / archive["path"].removeprefix("data/")).read_bytes()
        for archive in payload["event_archives"]
    }
    export(db_path, out_path=out, built="2026-10-11")
    assert out.read_bytes() == first
    assert all(
        (tmp_path / path.removeprefix("data/")).read_bytes() == content
        for path, content in shard_bytes.items()
    )


def test_lane_sync_merges_without_touching_other_lanes(tmp_path, small_db):
    db_path, _ = small_db
    db = ScorecardDB(db_path)
    db.set_lane("populace-reform-validation", "ingested", "205 claims", "2026-08-04")
    # The UK lane is written by build_db's uk_reform_validation step —
    # as ingested rows, or as an explicit awaiting-artifact row.
    db.set_lane(
        "populace-uk-reform-validation",
        "registered",
        "0 claims — awaiting issue #79's artifact",
        "2026-08-17",
    )
    db.close()
    feed = tmp_path / "lanes.json"
    feed.write_text(
        json.dumps(
            {
                "updated": "old",
                "lanes": [
                    {
                        "id": "other-lane",
                        "source": "X",
                        "area": "y",
                        "mode": 1,
                        "stage": "computed",
                        "running": False,
                        "updated": "old",
                        "note": "untouched",
                    },
                ],
            }
        )
    )
    stats = export(
        db_path, out_path=tmp_path / "p.json", lanes_path=feed, built="2026-08-05"
    )
    assert stats["lanes_synced"] == 2
    out = json.loads(feed.read_text())
    lanes = {lane["id"]: lane for lane in out["lanes"]}
    assert lanes["other-lane"]["note"] == "untouched"
    rv = lanes["populace-reform-validation"]
    assert rv["stage"] == "ingested"
    assert rv["source"] == "Microcosm releases"
    assert out["updated"] == "2026-08-05"
    # The UK lane reaches mission control too, filed under UK — the feed
    # used to list only the US lane, so both the tracked-feed count and
    # the UK page silently lost it.
    uk = lanes["populace-uk-reform-validation"]
    assert uk["country"] == "UK"
    assert uk["stage"] == "registered"

    # An independently pinned older lane sync cannot make the feed look older.
    export(
        db_path,
        out_path=tmp_path / "p-older.json",
        lanes_path=feed,
        built="2026-08-04",
    )
    assert json.loads(feed.read_text())["updated"] == "2026-08-05"


def test_a_state_claims_latest_is_its_newest_acs_local_result(tmp_path):
    """A state report runs on the ACS local-area release, so a state claim's
    latest result is its newest local-area one, even when a national
    release ran later; the history keeps every result in time order."""
    db = ScorecardDB(tmp_path / "s.db")
    ks = _claim(
        "ks_fiscal_note", "state.ks.hb2620", -5e6, conditions={"geography": "KS"}
    )
    db.upsert_scores([ks])
    local = "populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z"
    db.add_results(
        [
            _result(
                ks.claim_id(), -4.8e6, "populace-us-2024-spm-20260915", "2026-09-15"
            ),
            _result(
                ks.claim_id(), -5.1e6, local, "2026-10-17T03:03:17", dataset="acs_local"
            ),
            _result(ks.claim_id(), -4.9e6, "populace-us-2024-3b3de63-x", "2026-11-27"),
        ]
    )
    db.close()
    out = tmp_path / "populations.json"
    export(tmp_path / "s.db", out_path=out, built="2026-12-01")
    row = json.loads(out.read_text())["rows"][0]
    assert [r.get("dataset") for r in row["results"]] == [None, "acs_local", None]
    assert row["latest"]["value"] == -5.1e6
    assert row["latest"]["data_bundle"] == local
    assert row["latest"]["dataset"] == "acs_local"
    assert row["latest"]["release"] == "buildo-acs-local"


def test_release_label():
    assert release_label("populace-us-2024-buildo-sparse-x") == "buildo"
    assert (
        release_label("populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z")
        == "buildo-acs-local"
    )
    assert release_label("populace-us-2024-sparse-l0-refit-57k-x") == "l0-refit"
    assert release_label("populace-us-2024-f0af251-703bd81a565c-x") == "f0af251"
    assert release_label("populace-us-2024-spm-20260915") == "spm-20260915"
    assert release_label("stated-households") == "stated-households"
    assert (
        release_label("microcosm_be_v05h_corrected@f138697423c7") == "microcosm_be_v05h"
    )


@pytest.mark.parametrize(
    ("bundle", "label"),
    [
        (
            "microcosm_uk_2024_25@a6299504 (runtime sha256 b96a8cd625b645a4)",
            "microcosm_uk_2024_25@a6299504",
        ),
        (
            "enhanced_frs_2024_25 policyengine-uk-data-1.56.16 (bundle uk-5.3.0)",
            "enhanced_frs_2024_25 policyengine-uk-data-1.56.16",
        ),
        (
            "enhanced_frs_2024_25@7b0a06f0f08bec4bdb81c5d0fdb4057fe4e7fd1a",
            "enhanced_frs_2024_25@7b0a06f0",
        ),
        (
            "hf://policyengine/policyengine-us-data/states/CA.h5 (per-state file)",
            "policyengine/policyengine-us-data/states/CA.h5",
        ),
        (
            "microcosm-uk-2024-25-national-20261002T230158Z-5c6b3f68",
            "microcosm-uk-2024-25-national-20261002T230158Z-5c6b3f68",
        ),
        ("populace-us-2024-spm-20260915", "spm-20260915"),
    ],
)
def test_an_analysis_release_label_names_its_dataset(bundle, label):
    assert analysis_release_label(bundle) == label


@pytest.fixture()
def analysis_rows(memory_db, tmp_path):
    db = memory_db
    for compared in (True, False):
        key = "comparison" if compared else "context"
        score = _claim(
            "cbo",
            key,
            100.0,
            conditions={
                "analysis": "us/2025-supplemental-poverty-measure",
                "analysis_claim": key,
                "geography": "US",
            },
        )
        score = replace(
            score, publication={**score.publication, "registry": "analysis_comparables"}
        )
        db.upsert_scores([score])
        results = []
        for year in (2025, 2026):
            result = _result(
                score.claim_id(),
                95.0,
                f"{year} CPS ASEC public-use file, March release",
                f"{year}-10-01",
                status=ComparisonStatus.COMPARABLE
                if compared
                else ComparisonStatus.CONCEPT_MISMATCH,
            )
            results.append(
                replace(
                    result,
                    pe_construction=json.dumps(
                        {"compared": compared, "estimate": "test_estimate"}
                    ),
                )
            )
        db.add_results(results)
    path = tmp_path / "populations.json"
    export(db.path, path, built="2026-10-21")
    return json.loads(path.read_text())["rows"]


def test_only_compared_analysis_results_export_gaps(analysis_rows):
    assert {r["conditions"]["analysis_claim"] for r in analysis_rows} == {
        "comparison",
        "context",
    }
    for row in analysis_rows:
        latest = row["latest"]
        for result in [*row["results"], latest]:
            assert result["compared"] is json.loads(result["construction"])["compared"]
        if row["conditions"]["analysis_claim"] == "comparison":
            assert latest["compared"] is True
            assert latest["ratio"] == pytest.approx(0.95)
            assert latest["delta"] == pytest.approx(-5.0)
        else:
            assert latest["status"] == "concept_mismatch"
            assert latest["compared"] is False
            assert latest["value"] == 95.0
            assert json.loads(latest["construction"])["estimate"] == "test_estimate"
            # The feed omits both null gaps for a side-by-side result.
            assert not {"ratio", "delta"} & latest.keys()


def test_spm_releases_use_the_complete_bundle_identifier(analysis_rows):
    for row in analysis_rows:
        assert len(row["results"]) == 2
        for result in [*row["results"], row["latest"]]:
            assert result["release"] == result["data_bundle"]
            assert "CPS ASEC public-use file" in result["release"]


@pytest.fixture(scope="module")
def deployed_analysis_rows():
    feed = json.loads((REPO / "app/public/data/populations.json").read_text())
    return [row for row in feed["rows"] if "analysis_claim" in row["conditions"]]


def test_only_compared_deployed_results_carry_gaps(deployed_analysis_rows):
    compared = side_by_side = 0
    for row in deployed_analysis_rows:
        if not row["results"]:
            continue
        latest = row["latest"]
        for result in [*row["results"], latest]:
            assert result["compared"] is json.loads(result["construction"])["compared"]
        if latest["compared"]:
            assert {"ratio", "delta"} <= latest.keys()
            compared += 1
        else:
            assert not {"ratio", "delta"} & latest.keys()
            side_by_side += 1
    assert compared > 0
    assert side_by_side > 0


def test_futa_totals_keep_their_full_windows(deployed_analysis_rows):
    totals = {
        row["conditions"]["analysis_claim"]: row
        for row in deployed_analysis_rows
        if row["conditions"]["analysis"] == "us/futa-wage-base-dashboard"
        and row["conditions"].get("estimate_kind") == "cumulative"
    }
    assert {
        key: (row["window"], row["period_start"], row["period_end"], row["time_basis"])
        for key, row in totals.items()
    } == {
        "budget_lab_base_14000_cpi_indexed_cy2026_2035": (
            "2026-2035",
            2026,
            2035,
            "annual",
        ),
        "budget_lab_base_14000_no_index_cy2026_2035": (
            "2026-2035",
            2026,
            2035,
            "annual",
        ),
        "budget_lab_base_14000_wage_indexed_cy2026_2035": (
            "2026-2035",
            2026,
            2035,
            "annual",
        ),
        "budget_lab_baseline_futa_revenue_cy2026_2035": (
            "2026-2035",
            2026,
            2035,
            "annual",
        ),
        "cbo_option_2016_futa_base_fy2017_2026": (
            "2017-2026",
            2017,
            2026,
            "fiscal_year",
        ),
        "cbo_option_2018_futa_base_fy2019_2028": (
            "2019-2028",
            2019,
            2028,
            "fiscal_year",
        ),
    }
    for key, row in totals.items():
        assert row["period"] == row["period_end"]
        assert bool(row["results"]) == key.startswith("budget_lab")
        if row["results"]:
            assert json.loads(row["latest"]["construction"])["estimate"] == (
                "additional_revenue_adjusted_cy2026_2035"
                if key.startswith("budget_lab_base_14000")
                else "baseline_revenue_adjusted_cy2026_2035"
            )


def test_changes_in_poverty_rates_share_one_unit(deployed_analysis_rows):
    units = {
        row["unit_concept"]
        for row in deployed_analysis_rows
        if row["conditions"].get("change_type") == "percentage_point"
    }
    assert units == {"percentage_points"}


def test_supplemental_poverty_changes_are_in_points(deployed_analysis_rows):
    changes = {
        row["conditions"]["analysis_claim"]: row
        for row in deployed_analysis_rows
        if row["conditions"]["analysis"] == "us/2025-supplemental-poverty-measure"
        and row["metric"] == "poverty_rate_change"
    }
    assert len(changes) == 12
    assert {row["unit_concept"] for row in changes.values()} == {"percentage_points"}
    everyone = changes["census_wp22_cpiu_change_from_2024_all"]
    assert everyone["external_value"] == -0.7
    # a result names its unit only when it differs from the claim's
    assert "unit_concept" not in everyone["latest"]
    assert everyone["latest"]["value"] == pytest.approx(-0.6911, abs=5e-5)


@pytest.mark.parametrize(
    ("claim", "estimate", "gap"),
    [
        (
            "budget_lab_baseline_futa_revenue_cy2026_2035",
            "baseline_revenue_adjusted_cy2026_2035",
            -0.05,
        ),
        (
            "rf_smoothed_triple_lock_since_2012_net_fy2026",
            "history_since_2012_net_fy2026",
            -0.13,
        ),
    ],
)
def test_claims_on_the_same_quantity_export_their_gap(
    deployed_analysis_rows, claim, estimate, gap
):
    row = next(
        row
        for row in deployed_analysis_rows
        if row["conditions"]["analysis_claim"] == claim
    )
    latest = row["latest"]
    assert latest["compared"] is True
    assert json.loads(latest["construction"])["estimate"] == estimate
    assert latest["ratio"] - 1 == pytest.approx(gap, abs=0.01)


@pytest.mark.parametrize(
    ("claim", "estimate"),
    [
        ("itep_wptra_cost_ca_2026", "wptra_cost_2026"),
        # averages over Great Britain households, beside averages over UK ones
        ("cbp_ro_fit_saving_2026", "remove_levies_avg_gain_fy2027"),
        ("rf_ted_share_fy2026", "rf_targeted_discount_share_fy2026"),
        ("dwp_ame_real_fy2039", "central_gb_gross_fy2039"),
        # DWP's own figure includes related benefits; RF chose its budget
        ("dwp_ame_nominal_fy2039", "central_gb_gross_fy2039"),
        ("rf_ted_cost_fy2026", "rf_targeted_discount_cost_fy2026"),
        # priced at 2026 rates, beside a 2027-28 cost
        ("cbp_ro_fit_cost_2026", "remove_levies_cost_fy2027"),
        ("desnz_whd_rebates_fy2026", "whd_top_up_households_fy2026"),
        ("urban_arpa_ctc_child_poverty_pct_ca_2018", "arpa_ctc_child_poverty_pct_2026"),
        # after refunds, beside a figure before them
        ("cbo_jan2025_futa_revenues_fy2025", "futa_collections_model_adjusted_fy2025"),
    ],
)
def test_scope_mismatches_keep_existing_values_as_context(
    deployed_analysis_rows, claim, estimate
):
    row = next(
        row
        for row in deployed_analysis_rows
        if row["conditions"]["analysis_claim"] == claim
    )
    assert row["latest"]["status"] == "concept_mismatch"
    assert row["latest"]["compared"] is False
    assert row["latest"]["value"] is not None
    assert json.loads(row["latest"]["construction"])["estimate"] == estimate


def test_deployed_spm_rows_use_the_complete_bundle_identifier(deployed_analysis_rows):
    rows = [
        row
        for row in deployed_analysis_rows
        if row["conditions"]["analysis"] == "us/2025-supplemental-poverty-measure"
    ]
    assert len(rows) == 26
    for row in rows:
        assert row["results"]
        for result in [*row["results"], row["latest"]]:
            assert result["release"] == result["data_bundle"]
            assert result["release"].startswith("2026 CPS ASEC public-use file")


@pytest.mark.skipif(not COMMITTED_DB.exists(), reason="no committed DB")
def test_integration_committed_db(tmp_path):
    stats = export(COMMITTED_DB, out_path=tmp_path / "p.json", built="2026-08-05")
    payload = json.loads((tmp_path / "p.json").read_text())
    db = ScorecardDB(COMMITTED_DB)
    expected = db.conn.execute(
        """SELECT COUNT(*) FROM external_scores s
           WHERE (source != 'urban_sotsn'
                  OR json_extract(publication, '$.registry') = 'analysis_comparables')
             AND (EXISTS (SELECT 1 FROM pe_results r
                          WHERE r.claim_id = s.claim_id)
                  OR json_extract(s.publication,
                                  '$.publish_without_result') = 1)"""
    ).fetchone()[0]
    db.close()
    all_rows = _all_rows(payload, tmp_path)
    assert stats["rows"] == expected == len(all_rows)
    # Every row carries an explicit country (#42/#50 gate: 14 UK reckoner
    # rows shipped into a feed the exporter never country-tagged, so the
    # app's missing-key US default classified them all as US).
    dist: dict = {}
    for r in all_rows:
        dist[r["country"]] = dist.get(r["country"], 0) + 1
    # UK: 14 reckoner rows + 3,994 national-grain Autumn Budget 2025 claims
    # opted into pre-result display (#136) + 483 UKMOD WP 3/26 rows (uk_ukmod_ab2025)
    # + 12 fiscal-headroom calls and 39 macro-house calls (#55 lane, tranche 4)
    # US: 270 + 6 JCT tax-expenditure rows first scored by the
    # populace-us-2024-spm-20260915 release (SE health insurance, HSA,
    # student-loan interest, SE pension, traditional IRA, CDCC + employer
    # child care) + 104 FY 2022 FNS state SNAP claims (52 rates, 52
    # eligible counts) with federal-rules PE counterparts (#2) + 53 TY2022
    # IRS/Census EITC participation rates (52 ACS, 1 CPS headline) (#2) +
    # 14 ASPE Indicator 4 claims at their latest period (TANF, SNAP, SSI) +
    # 88 Census STC State income tax collections (44 jurisdictions, FY2023
    # and FY2025) with CY2024 counterparts (#176).
    # + 5 CA FTB fiscal notes on the YCTC bills AB 397 and AB 1690 with
    # reform-minus-baseline counterparts (lane ca-fiscal-notes, #4).
    # The March 2026 PMD contributes only its 246 new cells; November's
    # historical/comprehensive claims and the existing main feed stay intact.
    # + 13 UK rows from lane uk-benefit-uprating: the 11 Resolution
    # Foundation uprating claims, now with parameter-tree results, and the
    # ONS and OBR September 2026 CPI claims; + 36 from uk-childcare-100k:
    # the £100,000 childcare limit costings (24 CenTax Table 4.2 cells, 12
    # CBP abolition cells), all opted into display; + 123 from
    # uk-two-child-limit-poverty: DWP's Budget 2025 two-child limit note
    # (Tables 1-4, the FYE 2026 figure, children in gaining households).
    # + 1,363 US rows from fiscal-lab-memo-scores: Fiscal Lab's 110 FY2027-2036
    # health-bill totals and 69 low-high ranges, each bill's central case for
    # each of the ten fiscal years (1,100), all opted into display before any
    # PolicyEngine result, and 15 line claims on the comparison's 9 lines
    # (13 Fiscal Lab score-table lines) that PolicyEngine's H.R. 4849 and
    # H.R. 1428 runs cover.
    # + 102 US rows from Tax Foundation's December 2026 CTC-expansion piece
    # (tax-foundation-scores): 66 revenue and 36 distribution claims, each
    # with a us-6.2.1 counterpart.
    # + 34 US rows from Tax Foundation's December 2026 childless-EITC piece
    # (tax-foundation-scores): 22 revenue and 12 distribution claims, each
    # with a us-6.2.1 counterpart.
    # + 240 US rows from CBO's December 2026 budget options
    # (cbo-budget-options): 20 alternatives x 12 cells, each with a us-6.2.1
    # result.
    # + 149 US rows from JCT's JCX-56-26 tax expenditures (jct-reform-scores):
    # 143 Table 1 cells and totals and 6 charitable sums, each with a
    # us-6.2.1 counterpart (18 of them pe_gap without a value).
    # Student debt adds 342 stated-household payments.
    # + 22 UK childcare comparables, with or without a result.
    # + 102 US and 233 UK claims from the eight September and October 2026
    # analyses recorded under the comparables gate, with or without a result.
    # Their other 88 claims stay out of the feed: 86 have no scorecard measure
    # yet and 2 restate another producer's estimate.
    # + 112 US rows from the state legislative tracker's 2026 state bills
    # (tracker-state-bills): 54 stored estimates and 58 fiscal-note claims
    # without a value, each with an ACS-local re-score.
    # + every claim of tracker-state-bills-2027, each with the tracker's
    # published estimate: a daily pull request adds them, so the count is
    # the committed extract's.
    assert dist == {
        "US": 540 + 1363 + 102 + 34 + 240 + 149 + 342 + 102 + 112 + TRACKER_2027,
        "UK": 5163 + 23_752 + 246 + 13 + 36 + 123 + 22 + 233,
        "BE": 9,
        "NZ": 12,
    }
    nz = [row for row in payload["rows"] if row["country"] == "NZ"]
    assert len(nz) == 12
    assert {row["source"] for row in nz} == {"nz_treasury"}
    assert all(row["results"] == [] for row in nz)
    assert all(row["latest"]["status_effective"] == "not_computed" for row in nz)
    be_pit = [
        row
        for row in payload["rows"]
        if row["source"] in {"spf_finances", "cour_des_comptes", "policyengine"}
    ]
    assert len(be_pit) == 7
    assert all(row["country"] == "BE" for row in be_pit)
    assert {
        source: sum(row["source"] == source for row in be_pit)
        for source in ("spf_finances", "cour_des_comptes", "policyengine")
    } == {"spf_finances": 1, "cour_des_comptes": 1, "policyengine": 5}
    assert sorted(
        (row["source"], row["period"], row["external_value"]) for row in be_pit
    ) == [
        ("cour_des_comptes", 2030, -5_000_000_000.0),
        ("policyengine", 2026, -513_450_000.0),
        ("policyengine", 2027, -456_510_000.0),
        ("policyengine", 2028, -779_680_000.0),
        ("policyengine", 2029, -2_457_460_000.0),
        ("policyengine", 2030, -4_155_520_000.0),
        ("spf_finances", 2030, -4_000_000_000.0),
    ]
    # The committed deployment artifact must match a fresh export (modulo
    # the build date) — stale committed data can't pass CI.
    committed = json.loads((REPO / "data" / "populations.json").read_text())
    assert committed["rows"] == payload["rows"]
    assert committed["summary"] == payload["summary"]
    assert committed["event_archives"] == payload["event_archives"]
    # Every event is reachable in the deployed copy, with bounded requests.
    # + 123 DWP two-child limit claims (uk-two-child-limit-poverty)
    # + 1,363 Fiscal Lab Memo Bill Scores claims (fiscal-lab-memo-scores):
    # 248 totals, 1,100 single years and 15 line claims on 9 lines
    # + 102 Tax Foundation CTC-expansion claims (tax-foundation-scores),
    # each with a us-6.2.1 counterpart
    # + 34 Tax Foundation childless-EITC claims (tax-foundation-scores),
    # each with a us-6.2.1 counterpart
    # + 240 CBO budget-option claims (cbo-budget-options), each with a
    # us-6.2.1 result (180 with a value, 60 pe_gap)
    # + 149 JCX-56-26 tax-expenditure claims (jct-reform-scores)
    # + 342 stated-household student debt payments, 22 UK childcare comparables,
    # and 335 claims from the eight September and October 2026 analyses.
    # + 112 state legislative tracker claims (tracker-state-bills)
    # + the tracker-state-bills-2027 claims, as many as its extract holds
    assert len(payload["rows"]) == (
        5737
        + 36
        + 123
        + 1363
        + 102
        + 34
        + 240
        + 149
        + 342
        + 22
        + 335
        + 112
        + TRACKER_2027
    )
    for archive in payload["event_archives"]:
        relative = archive["path"].removeprefix("data/")
        freshly_exported = (tmp_path / relative).read_bytes()
        assert len(freshly_exported) < 5_000_000
        assert (REPO / "data" / relative).read_bytes() == freshly_exported
        assert (
            REPO / "app" / "public" / "data" / relative
        ).read_bytes() == freshly_exported
    # Reruns on the same bundle are history, not separate releases.
    multi_release = sum(
        len({result["data_bundle"] for result in row["results"]}) > 1
        for row in all_rows
    )
    assert payload["summary"]["multi_release_claims"] == multi_release > 0
    # Rows without results carry a synthetic latest status for filtering, but
    # never a fabricated history entry.
    for row in payload["rows"]:
        if not row["results"]:
            assert row["latest"]["status"] == "not_computed"
            assert row["latest"]["status_effective"] == "not_computed"
            assert row["latest"]["value"] is None
    assert all(
        r["calibration_relationship"]
        in ("consumed_as_target", "seed_source", "held_out")
        for r in payload["rows"]
    )


def test_export_carries_effective_status_downgrades(tmp_path):
    # The #13 guard end-to-end: a comparable result against a claim in a
    # different world exports status_effective='constructed'; a legacy
    # NULL result against a non-current-law world exports
    # 'baseline_unvalidated'. Raw status is preserved alongside.
    from scorecard_db.models import baseline_key as bk

    db = ScorecardDB(tmp_path / "s.db")
    world_ref = ReformRef(
        framework="policy_ref",
        reform={"policy": "opt"},
        baseline={"policy": "tcja_extension"},
    )
    world = _claim("jct", "world_claim", 100.0)
    world = ExternalScore(
        source="jct",
        metric=Metric.REVENUE_CHANGE,
        unit_concept=UnitConcept.USD,
        period=2026,
        time_basis=TimeBasis.FISCAL_YEAR,
        value=100.0,
        conditions={"geography": "US"},
        reform=world_ref,
        calibration_relationship="held_out",
        source_column="world_claim",
        publication={"name": "w", "window": "FY2026"},
        value_kind="usd",
    )
    db.upsert_scores([world])
    cross = _result(
        world.claim_id(),
        90.0,
        "populace-us-2024-buildo-x",
        "2026-07-22",
        status=ComparisonStatus.COMPARABLE,
    )
    cross = replace(cross, baseline_key=bk({"policy": "current_policy"}))
    legacy = replace(
        _result(
            world.claim_id(),
            91.0,
            "populace-us-2024-buildp-x",
            "2026-07-28",
            status=ComparisonStatus.COMPARABLE,
        ),
    )
    db.add_results([cross, legacy])
    db.close()

    out = tmp_path / "p.json"
    export(tmp_path / "s.db", out_path=out, built="2026-08-19")
    row = json.loads(out.read_text())["rows"][0]
    statuses = {
        r["data_bundle"]: (r["status"], r["status_effective"]) for r in row["results"]
    }
    assert statuses["populace-us-2024-buildo-x"] == ("comparable", "constructed")
    assert statuses["populace-us-2024-buildp-x"] == (
        "comparable",
        "baseline_unvalidated",
    )
    assert row["latest"]["status_effective"] == "baseline_unvalidated"


def test_uk_measures_carry_programme_variables_and_paths():
    """Issue #209: the registry's programme and parameter paths reach the feed."""
    measures = uk_measures()
    freeze = measures["ab2025__personal_tax_thresholds_freeze_to_2031"]
    assert freeze["program"] == "income_tax"
    assert freeze["computability"] == "expressible"
    assert "income_tax" in freeze["head_variables"]
    # the reform delta's NI legs and the baseline modifier's income tax legs
    assert (
        "gov.hmrc.income_tax.allowances.personal_allowance.amount"
        in (freeze["parameter_paths"])
    )
    assert (
        "gov.hmrc.national_insurance.class_4.thresholds.upper_profits_limit"
        in (freeze["parameter_paths"])
    )
    assert freeze["parameter_paths"] == sorted(freeze["parameter_paths"])
    # The AB2025 registry decides its own keys; the replay registry's
    # restatement of the same key (programme "fuel_duty", no delta) loses.
    fuel = measures["ab2025__fuel_duty_freeze_extension_2026_27"]
    assert fuel["parameter_paths"] == ["gov.hmrc.fuel_duty.petrol_and_diesel"]
    # a measure the engine cannot express has no parameter to change
    assert all(
        not m["parameter_paths"]
        for m in measures.values()
        if m["computability"] == "not_expressible"
    )


def test_export_attaches_the_measure_block_to_uk_rows_only(tmp_path):
    db = ScorecardDB(tmp_path / "m.db")
    key = "ab2025__personal_tax_thresholds_freeze_to_2031"
    uk = _claim(
        "hm_treasury",
        "uk_measure",
        3365.0,
        conditions={"geography": "UK", "country": "UK", "measure_key": key},
        publish_without_result=True,
    )
    unknown = _claim(
        "hm_treasury",
        "uk_unknown",
        1.0,
        conditions={"geography": "UK", "country": "UK", "measure_key": "nope"},
        publish_without_result=True,
    )
    us = _claim(
        "cbo",
        "us_same_key",
        1.0,
        conditions={"geography": "US", "measure_key": key},
        publish_without_result=True,
    )
    db.upsert_scores([uk, unknown, us])
    db.close()
    out = tmp_path / "populations.json"
    export(tmp_path / "m.db", out_path=out, built="2026-10-21")
    by_col = {r["source_column"]: r for r in json.loads(out.read_text())["rows"]}
    assert by_col["uk_measure"]["measure"] == uk_measures()[key]
    assert by_col["uk_unknown"]["measure"] is None
    assert by_col["us_same_key"]["measure"] is None


@pytest.mark.parametrize("legacy", ["grid", "null", "[]", "{}"])
def test_mixed_constructions(memory_db, tmp_path, legacy):
    claim = replace(
        _claim("cbo", "legacy", 100), publication={"registry": "analysis_comparables"}
    )
    memory_db.upsert_scores([claim])
    memory_db.add_results(
        [
            replace(
                _result(claim.claim_id(), 9, "grid", "2026-10-19"),
                pe_construction=legacy,
            ),
            replace(
                _result(claim.claim_id(), 10, "current", "2026-10-20"),
                pe_construction='{"compared":true}',
            ),
        ]
    )
    out = tmp_path / "populations.json"
    export(memory_db.path, out)
    row = json.loads(out.read_text())["rows"][0]
    assert row["latest"]["value"] == 10 and row["latest"]["compared"]
    assert "compared" not in row["results"][0]
    assert "unit_concept" not in row["latest"] and "value_kind" not in row["latest"]

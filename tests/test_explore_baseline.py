"""Explore baseline lane (#275): the committed extract is exactly what the
adapter derives from raw/, the QC catches broken inputs, the claims,
relationships and results are exact, and the Explore view's feed shows the
same PolicyEngine value as the stored result for every attached claim."""

import hashlib
import importlib.util
import json
from collections import Counter
from pathlib import Path

import pytest

from scorecard_db import export_explore
from scorecard_db import ingest_explore_baseline as eb
from scorecard_db.models import CalibrationRelationship as CR
from scorecard_db.models import ComparisonStatus

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "sources" / "explore-baseline"
EXTRACT = REPO / "data" / "externals" / "explore-baseline.json"


def _adapter():
    spec = importlib.util.spec_from_file_location(
        "explore_baseline_adapter", SRC / "adapter.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_raw_files_match_their_recorded_hashes():
    recorded = json.loads((SRC / "source.json").read_text())["raw_sha256"]
    assert recorded
    for name, digest in recorded.items():
        assert hashlib.sha256((SRC / "raw" / name).read_bytes()).hexdigest() == digest


def test_committed_extract_is_the_adapters_output():
    a = _adapter()
    raw = a.read_admin()
    admin, drops = a.admin_rows(raw)
    a.qc_admin(raw)
    tables = {name: a.read_acs(name) for name in a.ACS_TABLES}
    a.qc_acs(tables)
    rows = admin + a.acs_rows(tables)
    assert rows == json.loads(EXTRACT.read_text())
    assert {"admin": len(admin), "acs": len(rows) - len(admin)} == a.EXPECTED_ROWS
    # every CSV measure is a claim family or a stated drop
    assert {r["measure"] for r in raw} <= set(a.MEASURES) | set(a.DROPPED)
    assert drops["territory:snap_qc_households"] == 2


def test_qc_catches_an_unmapped_measure():
    a = _adapter()
    raw = a.read_admin()
    raw[0] = {**raw[0], "measure": "new_measure"}
    with pytest.raises(ValueError, match="unmapped admin measure"):
        a.admin_rows(raw)


def test_qc_catches_an_at_large_district_that_disagrees():
    a = _adapter()
    tables = {name: a.read_acs(name) for name in a.ACS_TABLES}
    tables["b19083"]["5001900US5000"]["B19083_E001"] = "0.1"
    with pytest.raises(ValueError, match="at-large 5001900US5000"):
        a.qc_acs(tables)


def test_qc_catches_a_broken_wic_total():
    a = _adapter()
    raw = a.read_admin()
    for r in raw:
        if r["measure"] == "wic_participation_national":
            r["value"] = str(float(r["value"]) + 5)
    with pytest.raises(ValueError, match="WIC"):
        a.qc_admin(raw)


def test_district_codes_follow_explore():
    a = _adapter()
    assert a.acs_geography("5001900US0200") == "AK-01"
    assert a.acs_geography("5001900US1198") == "DC-01"
    assert a.acs_geography("5001900US3912") == "OH-12"
    assert a.acs_geography("5001900US7298") is None
    staged = json.loads((SRC / "pe" / "us-6.20.2.json").read_text())["regions"]
    acs = [r for r in json.loads(EXTRACT.read_text()) if r["publisher"] == "census_acs"]
    assert {eb.region_code(r["geography"]) for r in acs} == set(staged)


def test_claims_and_relationships():
    scores = eb.stage()
    assert len(scores) == 2672
    assert Counter(s.source for s in scores) == {
        "census_acs": 1464,
        "usda_fns": 317,
        "ssa": 211,
        "cms_marketplace": 208,
        "irs_soi_state": 312,
        "cms_medicaid": 52,
        "macpac": 52,
        "hhs_acf": 53,
        "ssa_trustees": 3,
    }
    consumed = Counter(
        (s.source, s.conditions["statistic"], s.period)
        for s in scores
        if s.calibration_relationship == CR.CONSUMED_AS_TARGET
    )
    assert consumed == {
        ("usda_fns", "benefits_paid", 2024): 52,
        ("irs_soi_state", "eitc", 2023): 2,  # the national returns and amount
        ("ssa", "annual_payments", 2024): 1,
        ("ssa_trustees", "annual_payments", 2024): 1,
        ("hhs_acf", "basic_assistance_all_funds", 2024): 1,
    }
    # the survey-reported SNAP receipt is a permanent holdout
    acs_snap = [
        s
        for s in scores
        if s.source == "census_acs" and s.conditions["program"] == "snap"
    ]
    assert len(acs_snap) == 488
    assert {s.calibration_relationship for s in acs_snap} == {CR.HELD_OUT}


def test_results_are_the_explore_values():
    scores = eb.stage()
    claims = {s.claim_id(): s for s in scores}
    results = eb.results(scores)
    assert len(results) == 2516
    unattached = {
        (s.conditions["statistic"], s.metric.value)
        for cid, s in claims.items()
        if cid not in {r.claim_id for r in results}
    }
    assert unattached == {
        ("actc", "return_count"),
        ("actc", "tax_credits_applied"),
        ("ctc_odc_nonrefundable", "tax_credits_applied"),
    }
    staged = json.loads((SRC / "pe" / "us-6.20.2.json").read_text())
    us = staged["regions"]["us"]["metrics"]
    by = {
        (
            claims[r.claim_id].source,
            claims[r.claim_id].conditions["statistic"],
            claims[r.claim_id].conditions["geography"],
            claims[r.claim_id].period,
        ): r
        for r in results
    }
    assert (
        by[("census_acs", "gini_household_income", "US", 2024)].computed_value
        == us["gini"]
    )
    aptc = by[("cms_marketplace", "oep_average_monthly_aptc", "US", 2026)]
    assert aptc.computed_value == pytest.approx(
        us["total_aca_ptc"] / us["recipients_aca_ptc"] / 12
    )
    district = by[("census_acs", "median_household_income", "OH-01", 2024)]
    assert (
        district.computed_value
        == (
            staged["regions"]["congressional_district/OH-01"]["metrics"][
                "median_household_net_income"
            ]
        )
    )
    for r in results:
        assert r.engine_version == "policyengine-us 2.2.2"
        assert r.status != ComparisonStatus.COMPARABLE  # 2026 against another year
        assert r.annotations[0].startswith("PolicyEngine's value is for 2026")


def test_staged_pe_file_names_its_release():
    prov = json.loads((SRC / "pe" / "us-6.20.2.json").read_text())["provenance"]
    assert prov["bundle_id"] == "us-6.20.2"
    assert prov["engine_version"] == "policyengine-us 2.2.2"
    assert (
        prov["file_sha256"]
        == json.loads((SRC / "source.json").read_text())["explore_file_sha256"]
    )


def test_every_annotation_has_a_basis():
    spec = json.loads((SRC / "annotations.json").read_text())
    assert all(a["basis"] for a in spec["annotations"])


def test_every_measure_names_a_comparison_or_a_reason():
    for m in eb.measures():
        assert m["comparisons"] or m.get("none_because"), m["id"]


def test_explore_feed_is_the_committed_export(tmp_path):
    out = tmp_path / "explore.json"
    export_explore.export(REPO / "data" / "scorecard.db", out)
    assert out.read_text() == (REPO / "data" / "explore.json").read_text()
    assert (
        out.read_text()
        == (REPO / "app" / "public" / "data" / "explore.json").read_text()
    )

"""The state legislative tracker's 2026 state bills (lane tracker-state-bills):
the raw snapshot is pinned and carries no credentials, the committed extract
is the adapter's output and accounts for every stored figure, the stored
reforms reach policyengine-us 2.2.1 in the form it reads, and every bill
appears with a PolicyEngine result."""

import copy
import hashlib
import importlib.util
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

from scorecard_db import ingest_tracker_state_bills as tsb
from scorecard_db.db import LOCAL_AREA_DATASET
from scorecard_db.models import CalibrationRelationship as CR
from scorecard_db.models import STANDARD_CONDITIONS, ComparisonStatus, Metric

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "sources" / "tracker-state-bills"
RAW = SRC / "raw" / "tracker-state-bills-20261204.json"
EXTRACT = REPO / "data" / "externals" / "tracker-state-bills.json"
STAGED = SRC / "pe" / "us-6.2.1-acs-local.json"
ACS_ARTIFACT = (
    REPO
    / "sources"
    / "populace-reform-validation"
    / "raw"
    / "populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z.json"
)
OVERRIDDEN = {
    "ga-hb1001",
    "ga-hb463",
    "ga-hb880",
    "ga-sb168",
    "ga-sb476",
    "ri-h7313",
    "sc-h4216",
    "sc-h4216-jan",
    "ut-sb60-bill",
    "va-hb12",
}


def _load(name, path):
    # unique module names: several lanes ship an adapter.py
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def adapter():
    return _load("tracker_state_bills_adapter", SRC / "adapter.py")


@pytest.fixture(scope="module")
def campaign():
    sys.path.insert(0, str(REPO / "pipeline" / "campaign_us"))
    return _load(
        "tracker_state_bills_campaign",
        REPO / "pipeline" / "campaign_us" / "tracker_state_bills.py",
    )


@pytest.fixture(scope="module")
def rows():
    return json.loads(EXTRACT.read_text())


def test_raw_file_matches_its_recorded_hash():
    recorded = json.loads((SRC / "source.json").read_text())["raw_sha256"]
    assert list(recorded) == [RAW.name]
    assert hashlib.sha256(RAW.read_bytes()).hexdigest() == recorded[RAW.name]


def test_the_snapshot_carries_no_credentials_or_address():
    text = RAW.read_text()
    assert "supabase.co" not in text
    assert "service_role" not in text
    assert not re.search(r"eyJ[A-Za-z0-9_-]{20,}", text)  # no JWTs
    snapshot = json.loads(text)["_snapshot"]
    assert snapshot["counts"] == {
        "research": 73,
        "reform_impacts": 73,
        "validation_metadata": 5,
    }


def test_committed_extract_is_the_adapters_output(adapter, rows):
    assert adapter.parse() == rows
    assert len(rows) == 112
    assert len({r["bill"] for r in rows}) == 73
    by_bill = {}
    for r in rows:
        by_bill.setdefault(r["bill"], []).append(r)
    statuses = {v[0]["tracker_status"] for v in by_bill.values()}
    assert statuses == {"published", "in_review"}
    assert sum(v[0]["tracker_status"] == "published" for v in by_bill.values()) == 45
    estimates = [r for r in rows if r["estimate"] != "fiscal_note_absent"]
    assert len(estimates) == 54
    assert sum(r["value"] is not None for r in rows) == 52
    fiscal = {r["bill"] for r in estimates if r["tier"] == "fiscal_note"}
    assert len(fiscal) == 15
    absent = [r for r in rows if r["estimate"] == "fiscal_note_absent"]
    assert {r["bill"] for r in absent} == set(by_bill) - fiscal
    assert all(r["value"] is None and r["status"] == "suppressed" for r in absent)

    def values(bill):
        return [r["value"] for r in estimates if r["bill"] == bill]

    assert values("ia-hf1020") == [-17.7e6, -16.2e6, -17.2e6]
    assert values("nd-hb1388") == [-40.557e6]
    assert values("ok-sb2156") == [-7.03e9, -5.30e9, -5.4e9, -5.8e9]
    assert values("ut-hb210") == [1288900.0, -299400.0]
    assert values("ri-h7313") == [None, None]  # the stored text lost the figures


def test_every_staged_figure_and_period_follows_the_rules(rows):
    for r in rows:
        if "-$" in r["value_verbatim"] and r["value"] is not None:
            assert r["value"] < 0, r
        if r["period_basis"] == "state_fiscal_year":
            assert r["pe_years"] == [r["period"] - 1], r
        if (
            r["period_basis"].endswith("_unstated")
            or r["period_basis"] == "no_estimate"
        ):
            assert r["period"] == r["headline_year"] == r["pe_years"][0], r
        if r.get("window_kind") == "total":
            assert r["period"] == r["period_end"] > r["period_start"], r


def test_the_adapter_fails_loudly(adapter, monkeypatch):
    tables, curation = adapter.load()

    def run_with(curated):
        monkeypatch.setattr(adapter, "load", lambda: (tables, curated))
        with pytest.raises(ValueError, match="QC failed"):
            adapter.parse()

    changed = copy.deepcopy(curation)
    changed["ia-hf1020"]["estimates"][0]["verbatim"] = "-$17.8M (FY 2026)"
    run_with(changed)
    dropped = copy.deepcopy(curation)
    dropped["al-hb527"]["accounted"] = [
        a for a in dropped["al-hb527"]["accounted"] if a["reason"] != "back_of_envelope"
    ]
    run_with(dropped)
    flipped = copy.deepcopy(curation)
    flipped["nd-hb1388"]["estimates"][0]["value"] = 40.557e6
    run_with(flipped)
    shifted = copy.deepcopy(curation)
    shifted["ia-hf1020"]["estimates"][0]["pe_years"] = [2026]
    run_with(shifted)


def test_every_accounted_figure_has_a_reason(adapter):
    _, curation = adapter.load()
    reasons = {a["reason"] for b in curation.values() for a in b["accounted"]}
    assert reasons <= adapter.REASONS
    for bill, b in curation.items():
        if "pe_override" in b:
            assert b["pe_override"]["status"] == "not_computed"
            assert b["pe_override"]["reason"]
    assert {b for b, v in curation.items() if "pe_override" in v} == OVERRIDDEN


def test_the_stored_reforms_reach_the_engine_form(campaign):
    plan = campaign.plan()
    assert len(plan) == 73
    for bill, p in plan.items():
        for world in ("reform", "baseline"):
            assert not any(k.startswith("_") for k in p[world]), bill
            assert not any(".brackets[" in k for k in p[world]), bill
    hb210 = "gov.contrib.states.ut.hb210.in_effect"
    assert plan["ut-hb210"]["reform"][hb210] == {"2026-01-01.2100-12-31": True}
    assert hb210 not in plan["ut-hb210"]["baseline"]
    ri = plan["ri-hb8338"]["reform"]
    assert "gov.contrib.states.ri.ctc.stepped_phaseout.threshold" not in ri
    for status in (
        "SINGLE",
        "JOINT",
        "HEAD_OF_HOUSEHOLD",
        "SEPARATE",
        "SURVIVING_SPOUSE",
    ):
        key = f"gov.contrib.states.ri.ctc.stepped_phaseout.threshold.{status}"
        assert ri[key] == {"2027-01-01.2100-12-31": 265965}
    assert {b for b, p in plan.items() if not p["run"]} == {"sc-h4216", "sc-h4216-jan"}
    assert plan["ny-a06774"]["start_instant"] == "2025-01-01"
    assert plan["az-hb2636"]["start_instant"] is None
    # an enacted bill's stored baseline holds prior law
    assert plan["ga-hb463-2026"]["baseline"][
        "gov.states.ga.tax.income.main.flat_rate"
    ] == {"2026-01-01.2026-12-31": 0.0509}


def test_jobs_cover_every_claim_year(campaign, rows):
    jobs = campaign.jobs()
    assert len(jobs) == 180
    keys = {j["key"] for j in jobs}
    assert len(keys) == len(jobs)
    for r in rows:
        if r["bill"] in ("sc-h4216", "sc-h4216-jan"):
            assert not any(k.startswith(r["bill"] + ".") for k in keys)
            continue
        for year in r["pe_years"]:
            for world in ("baseline", "reform"):
                assert f"{r['bill']}.{world}@{year}" in keys
    for j in jobs:
        assert j["dataset"] == f"/slices/766b7c7/{j['measure_args']['state']}.h5"
        assert j["data_bundle"] == campaign.RELEASE_ID
    assert {"repro.ga@2026", "repro.ks@2026"} <= keys


def test_the_counterparts_ran_on_the_pinned_engine_and_278s_slices():
    if not STAGED.exists():
        pytest.skip("counterparts not staged yet")
    staged = json.loads(STAGED.read_text())
    prov = staged["provenance"]
    assert (prov["engine_version"], prov["data_bundle"], prov["bundle_id"]) == (
        "2.2.1",
        "populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z",
        "us-6.2.1-acs-local",
    )
    slices = json.loads(ACS_ARTIFACT.read_text())["_slices"]
    for state, digest in staged["checks"]["slices"].items():
        assert slices[state]["sha256"] == digest
    for state, check in staged["checks"]["reproduction"].items():
        assert abs(check["rel_diff"]) <= 1e-9, state
    for bill, entry in staged["bills"].items():
        assert entry["run"] == (bill not in ("sc-h4216", "sc-h4216-jan"))
        if entry["run"]:
            assert str(entry["headline_year"]) in entry["years"]


def test_claims_and_results(rows):
    if not STAGED.exists():
        pytest.skip("counterparts not staged yet")
    scores = tsb.stage()
    assert len(scores) == 112
    assert {s.metric for s in scores} == {Metric.REVENUE_CHANGE}
    assert {s.calibration_relationship for s in scores} == {CR.HELD_OUT}
    assert {s.source_model for s in scores} == {tsb.SOURCE_MODEL}
    for s, r in zip(scores, rows):
        assert set(s.conditions) <= STANDARD_CONDITIONS
        assert s.conditions["geography"] == r["state"]
        assert s.conditions["program"].startswith(r["state"].lower() + "_")
        assert s.publication["registry"] == tsb.REGISTRY_MARK
    results = tsb.results(scores, rows)
    rescore = [r for r in results if r.dataset == LOCAL_AREA_DATASET]
    stored = [r for r in results if r.dataset is None]
    assert len(rescore) == 112
    assert [r.claim_id for r in rescore] == [s.claim_id() for s in scores]
    for result, row in zip(rescore, rows):
        assert result.engine_version == "2.2.1"
        assert result.annotations and all(result.annotations)
        if row["bill"] in OVERRIDDEN:
            assert result.status == ComparisonStatus.NOT_COMPUTED
            assert result.computed_value is None
        else:
            assert result.status.value == row["pe_status"]
            assert result.computed_value not in (None, 0.0)
    for result in stored:
        assert result.engine_version != "2.2.1"
        assert result.data_bundle.startswith("tracker-us-data-")
        assert result.run_id.startswith(tsb.STORED_RUN_PREFIX)
        # the tracker's own figure is the older result; the re-score is latest
        later = next(r for r in rescore if r.claim_id == result.claim_id)
        assert result.computed_at < later.computed_at

    from scorecard_db.models import BASELINE, baseline_key

    bills = json.loads(STAGED.read_text())["bills"]
    corrected = {}
    for result, row in zip(rescore, rows):
        bill = row["bill"]
        params = bills[bill]["baseline_executed"]
        if not params:
            assert result.baseline_key == BASELINE.baseline_key()
            continue
        label = "pre_" + bill.replace("-", "_")
        corrected[result.claim_id] = (label, result.computed_value)
        assert result.baseline_key == baseline_key({"policy": label, "params": params})
    ga = ("pre_ga_hb463_2026", -403605855.1322994)
    assert corrected == {
        "52734f317f651604ebe5": ga,
        "2830cbb96c1c14751a03": ga,
        "ea0b350b53c890c569ae": ga,
        "5dce646c542205f55e79": ga,
        "e15586754302cef5bab0": ("pre_or_sb1507", -27373981.018814087),
        "8b5a420ae6d106014f73": ("pre_ut_hb290", -3291031.161635399),
    }
    assert all(r.baseline_key == BASELINE.baseline_key() for r in stored)


def test_every_annotation_has_a_basis():
    spec = json.loads((SRC / "annotations.json").read_text())
    ids = [a["id"] for a in spec["annotations"]]
    assert len(ids) == len(set(ids))
    for a in spec["annotations"]:
        assert a["basis"]
        assert a["results"] in ("rescore", "stored", "all")


def test_the_lane_owns_only_its_rows():
    db = REPO / "data" / "scorecard.db"
    if not db.exists():
        pytest.skip("scorecard.db not built")
    conn = sqlite3.connect(db)
    mine = conn.execute(
        "SELECT COUNT(*) FROM external_scores WHERE source_model = ?",
        (tsb.SOURCE_MODEL,),
    ).fetchone()[0]
    marked = conn.execute(
        "SELECT COUNT(*) FROM external_scores WHERE json_extract(publication, "
        "'$.registry') = ?",
        (tsb.REGISTRY_MARK,),
    ).fetchone()[0]
    # the registry's 14 State reform claims, on bills this lane also covers,
    # stay the registry's
    registry = conn.execute(
        "SELECT COUNT(*) FROM external_scores WHERE json_extract(publication, "
        "'$.registry') = 'populace_reform_validation' AND source LIKE '%_fiscal_note'"
    ).fetchone()[0]
    conn.close()
    assert mine == marked == 112
    assert registry == 14

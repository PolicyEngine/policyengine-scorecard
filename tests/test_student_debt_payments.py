"""Household student loan bills. The published side never enters the simulation."""

import csv
import json
from collections import Counter
from dataclasses import replace
from decimal import ROUND_HALF_UP, Decimal
from importlib import metadata

import pytest

from pipeline import compute_student_debt_payments as run
from scorecard_db import CalibrationRelationship, ScorecardDB
from scorecard_db import ingest_student_debt_payments as lane

SRC = run.adapter.HERE
KNOWN = {
    "MARRIED-004",
    "CAPO-010",
    "TCF26-004",
    "SBPS-019",
    "SBPS-021",
    "AEI-001",
    "AEI-002",
    "AEI-004",
    "AEI-005",
    "AEI-007",
    "AEI-008",
    "AEI-010",
    "EDPAY-013",
    "EDPAY-014",
    "IL-031",
}
PRECISION = {"EDSLIDES-003", "EDPAY-012"}


def test_every_published_case_once_and_no_deferred_results():
    rows = run.adapter.read()
    with (SRC / "cases.csv").open() as f:
        raw = list(csv.DictReader(f))
    assert len({r["id"] for r in rows}) == len(raw) == 342
    assert [r["id"] for r in rows] == [r["id"] for r in raw]
    assert Counter(r["comparison"] for r in rows) == {
        "comparable": 286,
        "constructed": 52,
        "concept_mismatch": 4,
    }
    for row in rows:
        assert row.keys() == lane.FIELDS
        assert all(
            row[k]
            for k in (
                "url",
                "date",
                "publisher",
                "source_column",
                "reuse_terms",
                "plan_rules",
                "assumptions",
            )
        )
        assert row["printed"] == f"{row['value']:.{row['precision']}f}"
        if row["variant"] == "SAVE":
            assert "codified in 2023, since vacated" in row["plan_rules"]
    assert "EDPAY-001" not in {r["id"] for r in rows}
    with (SRC / "docs/not_computed.csv").open() as f:
        pending = list(csv.DictReader(f))
    assert len(pending) == len({r["id"] for r in pending}) == 465
    assert all(r["status"] == "not_computed" and "pe_value" not in r for r in pending)
    assert {r["id"] for r in pending}.isdisjoint(r["id"] for r in rows)


def test_every_counterpart_comes_from_its_own_run_inputs():
    scores, results, diagnoses, updated = lane.stage()
    artifact = json.loads(run.OUT.read_text())
    assert (
        len({s.claim_id() for s in scores})
        == len(results)
        == len(artifact["cases"])
        == 342
    )
    assert updated == artifact["computed_at"][:10]
    assert artifact["versions"]["policyengine-us"] == "2.201.4"
    assert {s.calibration_relationship for s in scores} == {
        CalibrationRelationship.HELD_OUT
    }
    causes = {cid: reason for cid, _, reason, _ in diagnoses}
    differences = set()
    for s, r in zip(scores, results, strict=True):
        key = s.conditions["scenario"]
        cell = artifact["cases"][key]
        spec = json.loads(r.pe_construction)
        assert spec["inputs"] == s.publication["inputs"]
        assert spec["versions"] == artifact["versions"]
        assert r.policyengine_variables == [
            artifact["variables"][spec["inputs"]["plan"]]
        ]
        assert r.claim_id == s.claim_id()
        assert r.computed_at == artifact["computed_at"]
        assert cell["inputs_sha256"] == run.input_digest(spec["inputs"])
        total = sum(Decimal(str(v)) for v in cell["payments"])
        assert Decimal(str(r.computed_value)) == total.quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        printed = Decimal(s.publication["printed"])
        if total.quantize(printed, rounding=ROUND_HALF_UP) != printed:
            differences.add(key)
            assert causes[s.claim_id()] in r.annotations
    assert differences == KNOWN | PRECISION
    assert len(diagnoses) == len(differences)


def test_source_guidelines_and_households():
    scores, results, *_ = lane.stage()
    bills = {
        s.conditions["scenario"]: r.computed_value for s, r in zip(scores, results)
    }
    assert [bills[f"EDSLIDES-{i:03}"] for i in (14, 15)] == [466.67, 533.34]
    assert [bills[f"RF-{i:03}"] for i in (23, 24, 25)] == [229.17, 45.83, 91.67]
    assert bills["SBPS-016"] - bills["SBPS-015"] == -121
    assert bills["TCF26-004"] == 10
    assert bills["TCF26-009"] == 222.74
    assert bills["TCF26-012"] == 534.10
    assert round(bills["BRO26-001"]) == 381
    guidelines = {2024: (15060, 5380), 2025: (15650, 5500), 2026: (15960, 5680)}
    for s in scores:
        x = s.publication["inputs"]
        if x["guideline_year"]:
            first, additional = guidelines[x["guideline_year"]]
            assert x["guideline"] == first + (x["family_size"] - 1) * additional
            assert s.publication["guideline_url"]
            key = s.conditions["scenario"]
            if key.startswith("ERIC-"):
                assert x["guideline_year"] == 2025
            if key.startswith("RF-"):
                assert x["guideline_year"] == 2024


@pytest.mark.parametrize("change", ["extra", "missing", "stale", "empty"])
def test_reject_unpaired_or_stale_results(tmp_path, monkeypatch, change):
    artifact = json.loads(run.OUT.read_text())
    cells = artifact["cases"]
    key = "EDSLIDES-014"
    if change == "extra":
        cells["phantom"] = cells[key]
    if change == "missing":
        del cells[key]
    if change == "stale":
        cells[key]["inputs_sha256"] = cells["EDSLIDES-015"]["inputs_sha256"]
    if change == "empty":
        cells[key]["payments"] = []
    out = tmp_path / "test.json"
    out.write_text(json.dumps(artifact))
    monkeypatch.setattr(run, "OUT", out)
    with pytest.raises(ValueError, match="unpaired|inputs changed|invalid payment"):
        lane.stage()


def test_scoped_reingest_and_visible_differences():
    db = ScorecardDB(":memory:")
    staging = lane.stage()
    neighbor = replace(staging[0][0], source="another_source")
    db.upsert_scores([neighbor])
    for _ in range(2):
        with db.conn:
            lane.write(db, *staging)
        assert db.conn.execute("SELECT COUNT(*) FROM comparisons").fetchone()[0] == 343
        assert db.conn.execute("SELECT COUNT(*) FROM pe_results").fetchone()[0] == 342
        assert db.conn.execute("SELECT COUNT(*) FROM diagnoses").fetchone()[0] == 17
        assert (
            db.conn.execute(
                "SELECT value FROM external_scores WHERE claim_id=?",
                (neighbor.claim_id(),),
            ).fetchone()[0]
            == neighbor.value
        )
    db.close()


def test_replay_every_payment_on_pinned_engine():
    # The ordinary database build and its CI job don't install a country engine.
    pytest.importorskip("policyengine_us")
    artifact = json.loads(run.OUT.read_text())
    assert {pkg: metadata.version(pkg) for pkg in artifact["versions"]} == artifact[
        "versions"
    ]
    cases = {r["id"]: r["inputs"] for r in run.adapter.read()}
    assert run.compute(cases) == artifact["cases"]


def test_review_table_is_generated_from_the_run():
    assert lane.difference_report() == (SRC / "docs/differences.md").read_text()

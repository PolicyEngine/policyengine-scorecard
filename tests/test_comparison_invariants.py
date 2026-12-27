"""Check the published Urban comparison without rerunning the simulations."""

import json
from collections import Counter, defaultdict
from math import isclose
from pathlib import Path

import pytest

COMPARISON = Path(__file__).resolve().parents[1] / "data" / "comparison.json"
NO_PE_VALUE = {"pe_gap", "not_computed", "suppressed"}
STATUSES = NO_PE_VALUE | {"comparable", "constructed", "concept_mismatch"}
RELATIONSHIPS = {"consumed_as_target", "seed_source", "held_out"}
RATE_METRICS = {"eligibility_rate", "participation_rate"}
GAP_METRICS = {"eligible_count", "participation_rate", "participation_gap_count"}


@pytest.fixture(scope="module")
def comparison():
    return json.loads(COMPARISON.read_bytes())


def group_key(row):
    return (
        row["program"],
        row["subgroup"],
        row["geography"],
        row["variant"],
        row["unit_concept"],
    )


def row_key(row):
    return (*group_key(row), row["metric"])


def test_ratio_and_delta(comparison):
    for row in comparison["rows"]:
        pe, external = row["pe_value"], row["external_value"]
        if pe is None or external in (None, 0):
            ratio, delta = None, None
        else:
            ratio, delta = pe / external, pe - external
        assert row["ratio"] == ratio, row_key(row)
        assert row["delta"] == delta, row_key(row)


def test_status_and_pe_provenance(comparison):
    for row in comparison["rows"]:
        has_pe = row["pe_value"] is not None
        assert row["status"] in STATUSES, row_key(row)
        assert has_pe == (row["status"] not in NO_PE_VALUE), row_key(row)
        assert has_pe == (row["pe_construction"] is not None), row_key(row)
        assert has_pe == (row["pe_period"] is not None), row_key(row)
        variables = row["policyengine_variables"]
        assert isinstance(variables, list) and has_pe == bool(variables), row_key(row)


def test_summary_recounts_rows_and_statuses(comparison):
    rows = comparison["rows"]
    assert comparison["summary"]["n_rows"] == len(rows)
    assert comparison["summary"]["by_status"] == dict(
        Counter(r["status"] for r in rows)
    )


@pytest.mark.parametrize("column", ["pe_value", "pe_value_2026"])
def test_eligibility_and_participation_rates_are_fractions(comparison, column):
    for row in comparison["rows"]:
        if row["metric"] in RATE_METRICS and row[column] is not None:
            assert 0 <= row[column] <= 1, row_key(row)


@pytest.mark.parametrize("column", ["pe_value", "pe_value_2026"])
def test_participation_gap_matches_eligible_count_and_rate(comparison, column):
    groups = defaultdict(dict)
    for row in comparison["rows"]:
        metric = row["metric"]
        if row["program"] in {"snap", "ssi", "tanf"} and metric in GAP_METRICS:
            group = groups[group_key(row)]
            assert metric not in group, row_key(row)
            group[metric] = row[column]

    for key, group in groups.items():
        eligible = group.get("eligible_count")
        rate = group.get("participation_rate")
        gap = group.get("participation_gap_count")
        if None not in (eligible, rate, gap):
            # Multiplication can lose precision when participation is near 1.
            assert isclose(gap, eligible * (1 - rate), rel_tol=1e-12, abs_tol=1e-8), key


def test_annotations_and_calibration_relationships(comparison):
    annotation_ids = set(comparison["annotations"])
    for row in comparison["rows"]:
        assert annotation_ids.issuperset(row["annotations"]), row_key(row)
        assert row["calibration_relationship"] in RELATIONSHIPS, row_key(row)


def test_projection_requires_a_baseline_value(comparison):
    for row in comparison["rows"]:
        if row["pe_value"] is None:
            assert row["pe_value_2026"] is None, row_key(row)

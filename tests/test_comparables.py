"""The comparables gate (docs/COMPARABLES.md).

Invariants, each tested below:

- Completeness: every committed sources/analysis-* directory passes the
  validator, and the committed index is exactly what the directories build
  (twice, identically).
- The gate: a compared claim fails exactly when its gap exceeds the threshold
  or its sign disagrees, unless an annotation explains it, for values of either
  sign and orientation (Hypothesis); an explained gap always passes.
- No evasion: no relabelling of a like-for-like claim (its basis, programme,
  time basis, period, metric, value kind, status or annotation) gets an
  unexplained gap past the gate without the validator saying so.
- Search integrity: a search's kind and date must fit the record (no search
  after today, before the producer list, a later-kind search on its first day,
  or a prepublish search after publication); a pending gap only on what a
  post-publication search found; the latest search compared the results files
  the estimates are read from now.
- The gap rule: zero for equal values, invariant to rescaling both values,
  orientation-consistent, sign-free only for unsigned levels, over every
  allowed threshold when signs disagree, monotone in the threshold, and over
  any threshold when a nonzero estimate meets a published zero. A range is
  over only when the estimate lies outside it by more than the threshold.
- Harvest rule 1: a printed value parses back to the staged value at the
  scale it states (Hypothesis); the quote prints it as a whole number with its
  sign, or the claim states how the print reads (tests/test_printed.py).
- Coverage: a search that skips any listed producer, or calls an applicable
  producer not_applicable, fails; Max's 2026-10-21 producer list is pinned.
- The database: every analysis claim is held out; the claims ingested are
  exactly the records' claims the database can hold; each compared claim, and
  each claim beside its nearest estimate, has the analysis's figure as its
  result with the record's status.
- Differential: the app-v2 block and the index cite the same search; the
  freshness rule agrees with the shared cases newsletters checks too.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import math
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import replace
from itertools import product
from pathlib import Path

import pytest
from hypothesis import assume, example, given, settings
from hypothesis import strategies as st

from scorecard_db import (
    ScorecardDB,
    build_db,
    export_populations,
    ingest_analysis_comparables,
    signs,
)
from scorecard_db import comparables as cmp
from scorecard_db import printed

REPO = Path(__file__).resolve().parent.parent
COMMITTED_DB = REPO / "data" / "scorecard.db"
CHILDCARE = cmp.SOURCES / "analysis-uk-childcare-100k-threshold"
FRESH_CASES = REPO / "tests" / "fixtures" / "comparables_fresh_cases.json"
PRODUCERS = cmp.load_producers()
POLICY = cmp.load_policy()
THRESHOLD = POLICY["gap_threshold"]
WINDOW = POLICY["promotion_window_days"]

# Max's list of 2026-10-21. Additions are fine; removing one of these fails.
MAX_LIST = {
    "UK": {
        "obr",
        "hm_treasury",
        "ifs",
        "resolution_foundation",
        "centax",
        "centre_for_british_progress",
        "ippr",
        "fabian_society",
        "niesr",
        "ukmod",
        "lse_case",
        "jrf",
        "landman_economics",
        "tax_policy_associates",
        "academic",
    },
    "US": {
        "cbo",
        "jct",
        "tpc",
        "pwbm",
        "budget_lab",
        "tax_foundation",
        "urban",
        "cbpp",
        "itep",
        "state_fiscal_note",
        "academic",
    },
}


def shift(date: str, days: int) -> str:
    return (dt.date.fromisoformat(date) + dt.timedelta(days=days)).isoformat()


# --- a minimal synthetic record ------------------------------------------------

SHA = "ab" * 32
COMMIT = "b" * 40
PIN = f"PolicyEngine/test@{COMMIT}:{SHA}"
SEARCH_DATE = "2026-10-21"
EXCHEQUER = "positive = yield to the Exchequer"


def _producers(found_by: str, keys: list[str]) -> list[dict]:
    out = []
    for p in cmp.required_producers(PRODUCERS, "UK", SEARCH_DATE):
        entry = {
            "producer": p["slug"],
            "result": "none_found",
            "queries": [f"{p['slug']} test query"],
            "checked": [],
            "claims": [],
        }
        if p["slug"] == found_by:
            entry.update(result="found", claims=list(keys))
        if not cmp.applies(p, "uk_wide"):
            entry.update(result="not_applicable", queries=[])
        out.append(entry)
    return out


def synthetic(
    pe_value: float, ext_value: float, *, annotate: bool = False
) -> cmp.AnalysisRecord:
    """One UK analysis, one estimate, one compared claim; every producer
    logged none_found except the one that found the claim."""
    claim_key = "ext_cost_fy2027"
    identity = {"fy": "2027-28", "basis": "static", "program": "test_programme"}
    analysis = {
        "schema": cmp.ANALYSIS_SCHEMA,
        "id": "uk/test-analysis",
        "country": "UK",
        "registry": {"kind": "app", "slug": "test-analysis", "country_id": "uk"},
        "title": "A test analysis",
        "url": "https://policyengine.org/uk/test-analysis",
        "published": None,
        "owner": {"author": "max-ghenis"},
        "scope": "uk_wide",
        "subject": "The cost of a test reform",
        "search_terms": ["test reform cost"],
        "worlds": {
            "test_reform": {
                "policy": "uk_test_reform",
                "description": "A test reform world",
            }
        },
        "pe_estimates": [
            {
                "key": "pe_cost_fy2027",
                "label": "Cost, 2027-28",
                "world": "test_reform",
                "metric": "revenue_change",
                "unit_concept": "gbp",
                "period": 2028,
                "time_basis": "fiscal_year",
                "value": pe_value,
                "value_raw": repr(abs(pe_value)) if pe_value else "0",
                "normalization": "as printed",
                "sign": -1 if pe_value < 0 else 1,
                "sign_basis": "printed as a positive cost; revenue_change is positive = yield",
                "conditions": {**identity, "sign_convention": EXCHEQUER},
                "provenance": {
                    "repo": "PolicyEngine/test",
                    "commit": COMMIT,
                    "path": "results.json",
                    "sha256": SHA,
                    "field": "cost",
                    "computed_at": "2026-10-20",
                    "engine": {"policyengine": "6.2.1"},
                    "dataset": "test-dataset",
                },
            }
        ],
    }
    printed = ("-" if ext_value < 0 else "") + repr(abs(ext_value))
    claim = {
        "key": claim_key,
        "source": "ifs",
        "found_by": "ifs",
        "found_on": SEARCH_DATE,
        "source_model": "ifs_taxben",
        "metric": "revenue_change",
        "unit_concept": "gbp",
        "value": ext_value,
        "value_raw": printed,
        "normalization": "as printed",
        "value_kind": "point",
        "period": 2028,
        "time_basis": "fiscal_year",
        "conditions": {**identity, "sign_convention": EXCHEQUER},
        "world": "test_reform",
        "reform_hint": "the test reform",
        "attribution": "own",
        "benchmark_class": "different_model",
        "baseline_policy": None,
        "publication": {
            "title": "A test report",
            "url": "https://ifs.org.uk/report.pdf",
            "date": "2026-10-01",
            "publisher": "IFS",
            "primary_sha256": SHA,
            "locator": "Table 1",
            "access": "direct",
        },
        "source_table": "Table 1",
        "source_column": "Cost",
        "quote": f"Cost {printed}",
        "parse_confidence": "high",
        "status": "ok",
        "compare_to": {"pe_estimate": "pe_cost_fy2027"},
    }
    annotations = []
    if annotate:
        annotations.append(
            {
                "id": "test-cause",
                "claims": [claim_key],
                "status": "comparable",
                "explains_gap": True,
                "cause": "A documented difference in the test populations explains it.",
                "basis": [
                    {
                        "kind": "issue",
                        "ref": "https://github.com/PolicyEngine/test/issues/1",
                    }
                ],
            }
        )
    return cmp.AnalysisRecord(
        directory=Path("/nonexistent/analysis-uk-test-analysis"),
        analysis=analysis,
        search_log={
            "schema": cmp.SEARCH_SCHEMA,
            "searches": [
                {
                    "date": SEARCH_DATE,
                    "kind": "prepublish",
                    "by": "test",
                    "results_pins": [PIN],
                    "producers": _producers("ifs", [claim_key]),
                }
            ],
        },
        manifest=[
            {
                "url": "https://ifs.org.uk/report.pdf",
                "title": "A test report",
                "date": "2026-10-01",
                "publisher": "IFS",
                "sha256": SHA,
                "retrieved": SEARCH_DATE,
                "access": "direct",
            }
        ],
        claims=[claim],
        annotations=annotations,
    )


def errors_of(record) -> list[str]:
    return cmp.validate(record, PRODUCERS, POLICY)


def childcare() -> cmp.AnalysisRecord:
    return cmp.load_analysis(CHILDCARE)


def mutate(fn, base=None):
    record = base or synthetic(-100.0, -105.0)
    assert errors_of(record) == []
    fn(record)
    return errors_of(record)


def claim0(record) -> dict:
    return record.claims[0]


def note(nid, keys, status, explains=False, **extra):
    return {
        "id": nid,
        "claims": keys,
        "status": status,
        "explains_gap": explains,
        "cause": "a cause long enough to count as one",
        "basis": [
            {"kind": "issue", "ref": "https://github.com/PolicyEngine/test/issues/9"}
        ],
        **extra,
    }


def post_publication(record, kind="reharvest", later="2026-10-22"):
    """The synthetic record, published on its search day, then searched again."""
    first = copy.deepcopy(record.search_log["searches"][0])
    for p in first["producers"]:
        if p["producer"] == "ifs":
            p.update(result="none_found", claims=[])
    record.analysis["published"] = SEARCH_DATE
    later_search = record.search_log["searches"][0]
    later_search.update(date=later, kind=kind)
    record.search_log["searches"] = [first, later_search]
    claim0(record)["found_on"] = later
    return record


# --- completeness of what is committed ---------------------------------------------


@pytest.mark.parametrize("directory", cmp.analysis_dirs(), ids=lambda d: d.name)
def test_every_committed_record_passes_the_gate(directory):
    assert errors_of(cmp.load_analysis(directory)) == []


def test_committed_index_is_what_the_records_build():
    assert cmp.INDEX_PATH.read_text() == cmp.render_index(cmp.build_index())


def test_index_build_is_deterministic():
    assert cmp.render_index(cmp.build_index()) == cmp.render_index(cmp.build_index())


def test_index_lists_every_record_and_only_records():
    index = json.loads(cmp.INDEX_PATH.read_text())
    assert sorted(index["analyses"]) == [d.name for d in cmp.analysis_dirs()]
    assert index["gap_threshold"] == THRESHOLD
    assert index["promotion_window_days"] == WINDOW


def test_the_index_publishes_the_entry_rules_the_validator_applies():
    rules = json.loads(cmp.INDEX_PATH.read_text())["entry_rules"]
    assert set(rules["analysis_tags"]) == cmp.ANALYSIS_TAGS
    assert set(rules["no_estimate_tags"]) == cmp.NO_ESTIMATE_TAGS
    assert rules["country_tags"] == list(cmp.COUNTRY_TAGS)
    assert rules["default_country"] == cmp.DEFAULT_COUNTRY
    assert rules["search_kinds"] == list(cmp.SEARCH_KINDS)


def test_the_index_is_strict_json():
    with pytest.raises(ValueError):
        cmp.render_index({"x": float("nan")})
    json.loads(cmp.INDEX_PATH.read_text(), parse_constant=lambda c: pytest.fail(c))


def test_max_producer_list_is_kept():
    for country, required in MAX_LIST.items():
        listed = {p["slug"] for p in PRODUCERS["countries"][country]}
        assert required <= listed, required - listed


def test_every_producer_is_complete():
    for country, producers in PRODUCERS["countries"].items():
        for p in producers:
            assert (
                p["name"] and p["kind"] and p["search_hints"] and p["where_to_look"]
            ), p["slug"]
            if p["slug"] not in MAX_LIST[country] and p["slug"] != "open_search":
                assert p.get("why"), (
                    f"{p['slug']} was added beyond Max's list without a reason"
                )


def test_a_producer_cannot_be_added_in_the_future(tmp_path):
    data = json.loads(cmp.PRODUCERS_PATH.read_text())
    data["countries"]["UK"][0]["added"] = "2099-01-01"
    path = tmp_path / "producers.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="no later than today"):
        cmp.load_producers(path)


def test_state_fiscal_note_sources_belong_to_state_fiscal_note():
    assert (
        cmp.producer_for_source(PRODUCERS, "US", "ca_fiscal_note")
        == "state_fiscal_note"
    )
    assert cmp.producer_for_source(PRODUCERS, "UK", "obr_efo") == "obr"
    assert cmp.producer_for_source(PRODUCERS, "UK", "unlisted_tank") is None


# --- multi-year figures and differences in scope ---------------------------------


def _write_record(record, tmp_path):
    directory = tmp_path / record.directory.name
    directory.mkdir()
    for name, data in (
        ("analysis.json", record.analysis),
        ("search_log.json", record.search_log),
        ("annotations.json", record.annotations),
    ):
        (directory / name).write_text(json.dumps(data))
    for name, data in (
        ("manifest.jsonl", record.manifest),
        ("claims_staged.jsonl", record.claims),
    ):
        (directory / name).write_text("".join(json.dumps(row) + "\n" for row in data))
    return directory


def _cumulative_record():
    record = synthetic(-100.0, -105.0)
    claim = claim0(record)
    estimate = record.analysis["pe_estimates"][0]
    for figure in (claim, estimate):
        figure.update(period=2035, time_basis="annual")
        figure["conditions"].pop("fy")
        figure["conditions"].update(window="2026-2035", window_kind="total")
    claim.update(
        value_kind="cumulative",
        compare_to=None,
        nearest_estimate=estimate["key"],
        pe_missing="The two totals cover different programmes.",
    )
    claim["conditions"]["program"] = "other_programme"
    record.annotations.append(note("scope", [claim["key"]], "concept_mismatch"))
    assert errors_of(record) == []
    return record


@pytest.mark.parametrize(
    ("window", "kind", "message"),
    [
        (None, "total", "write conditions.window as YYYY-YYYY"),
        ("2026-2026", "total", "write conditions.window as YYYY-YYYY"),
        ("2026-2036", "total", "period must equal the window end year 2036"),
        ("2026-2035", "annual_average", "conditions.window_kind total"),
    ],
)
def test_cumulative_claim_requires_its_actual_window(window, kind, message):
    record = _cumulative_record()
    claim = claim0(record)
    if window is None:
        claim["conditions"].pop("window")
    else:
        claim["conditions"]["window"] = window
    claim["conditions"]["window_kind"] = kind
    assert any(message in e for e in errors_of(record))


def test_cumulative_claim_cannot_attach_an_estimate_for_the_final_year():
    record = _cumulative_record()
    estimate = record.analysis["pe_estimates"][0]
    estimate["conditions"].pop("window")
    estimate["conditions"].pop("window_kind")
    assert any("is not near this claim" in e for e in errors_of(record))


@pytest.mark.parametrize("time_basis", ["annual", "fiscal_year"])
def test_exported_totals_keep_the_window_with_or_without_a_result(tmp_path, time_basis):
    record = _cumulative_record()
    claim = claim0(record)
    if time_basis == "fiscal_year":
        # The only estimate covers calendar years, so there is no counterpart.
        claim["time_basis"] = time_basis
        claim.pop("nearest_estimate")
        record.annotations.clear()
    _write_record(record, tmp_path)
    scores, results, _ = ingest_analysis_comparables.stage(tmp_path)
    db_path = tmp_path / "totals.db"
    db = ScorecardDB(db_path)
    db.upsert_scores(scores)
    db.add_results(results)
    stored = db.conn.execute(
        "SELECT pe_value, delta, ratio FROM comparisons"
    ).fetchone()
    db.close()
    assert stored["pe_value"] == (-100.0 if time_basis == "annual" else None)
    assert stored["delta"] is stored["ratio"] is None

    path = tmp_path / "totals.json"
    export_populations.export(db_path, path)
    (row,) = json.loads(path.read_text())["rows"]
    assert row["conditions"]["estimate_kind"] == "cumulative"
    assert row["window"] == "2026-2035"
    assert (row["period_start"], row["period_end"], row["period"]) == (2026, 2035, 2035)
    assert row["time_basis"] == time_basis
    assert bool(row["results"]) == (time_basis == "annual")
    if row["results"]:
        latest = row["latest"]
        assert (
            json.loads(latest["construction"])["estimate"] == claim["nearest_estimate"]
        )
        assert latest["compared"] is False
        assert not {"ratio", "delta"} & latest.keys()


@pytest.mark.parametrize("difference", ["fiscal_year", "annual_average"])
def test_matching_dates_alone_do_not_make_multi_year_figures_near(difference):
    record = _cumulative_record()
    estimate = record.analysis["pe_estimates"][0]
    if difference == "fiscal_year":
        estimate["time_basis"] = difference
    else:
        estimate["conditions"]["window_kind"] = difference
    assert any("is not near this claim" in e for e in errors_of(record))


@pytest.mark.parametrize("window", ["2026-35", "2026 - 2035", "2026–2035"])
def test_equivalent_window_spellings_keep_the_nearest_estimate(window):
    record = _cumulative_record()
    claim = claim0(record)
    claim["conditions"]["window"] = window
    assert errors_of(record) == []
    claim.pop("nearest_estimate")
    assert any("name the nearest" in e for e in errors_of(record))


def test_multi_year_average_uses_the_window_in_both_output_paths(tmp_path):
    record = synthetic(-100.0, -105.0)
    claim = claim0(record)
    estimate = record.analysis["pe_estimates"][0]
    for figure in (claim, estimate):
        figure["conditions"].pop("fy", None)
        figure["conditions"].update(window="FY2026-2028", window_kind="annual_average")

    directory = _write_record(record, tmp_path)

    assert errors_of(record) == []
    scores, _, _ = ingest_analysis_comparables.stage(tmp_path)
    (score,) = scores
    assert (score.period_start, score.period, score.period_end) == (2026, 2028, 2028)
    assert score.publication["window"] == "FY2026-2028"
    assert score.conditions["window"] == "2026-2028"
    (exported,) = cmp.index_entry(record, POLICY)["comparisons"]
    assert (exported["period_start"], exported["period_end"]) == (2026, 2028)
    assert exported["time_basis"] == "fiscal_year"
    assert exported["window_kind"] == "annual_average"

    for window in ("2026-28", "FY2026–2028"):
        claim["conditions"]["window"] = window
        (directory / "claims_staged.jsonl").write_text(json.dumps(claim) + "\n")
        reformatted, _, _ = ingest_analysis_comparables.stage(tmp_path)
        assert reformatted[0].claim_id() == score.claim_id()
        assert reformatted[0].publication["window"] == window

    claim["conditions"]["window"] = "FY2026-2028"
    claim["time_basis"] = estimate["time_basis"] = "annual"
    assert any(
        "FY window has time_basis fiscal_year" in error for error in errors_of(record)
    )


@pytest.mark.parametrize("time_basis", ["average_month", "point_in_time"])
def test_multi_year_averages_require_a_year_based_time_basis(time_basis):
    record = synthetic(-100.0, -105.0)
    for figure in (claim0(record), record.analysis["pe_estimates"][0]):
        figure["conditions"].pop("fy")
        figure["conditions"].update(window="2026-2028", window_kind="annual_average")
        figure["time_basis"] = time_basis

    assert (
        sum(
            "a multi-year window has annual or fiscal_year time_basis" in error
            for error in errors_of(record)
        )
        == 2
    )


def test_multi_year_averages_cannot_also_declare_a_single_fiscal_year():
    record = synthetic(-100.0, -105.0)
    for figure in (claim0(record), record.analysis["pe_estimates"][0]):
        figure["conditions"].update(window="FY2026-2028", window_kind="annual_average")

    assert (
        sum(
            "conditions.fy cannot describe a multi-year window" in error
            for error in errors_of(record)
        )
        == 2
    )


def test_unmatched_scope_remains_pending_without_a_gap(tmp_path):
    record = synthetic(-100.0, -105.0)
    record.analysis["published"] = "2026-10-12"
    record.search_log["searches"][0]["kind"] = "backfill"
    claim = claim0(record)
    claim["conditions"]["program"] = "other_programme"
    claim.update(
        compare_to=None,
        nearest_estimate="pe_cost_fy2027",
        pe_missing="The two costings cover different programmes.",
    )
    issue = "https://github.com/PolicyEngine/test/issues/3"
    record.annotations.append(
        note("scope", [claim["key"]], "pending", tracking_issue=issue)
    )
    assert errors_of(record) == []
    entry = cmp.index_entry(record, POLICY)
    (row,) = entry["comparisons"]
    assert row["nearest_estimate"] == "pe_cost_fy2027"
    assert row["estimate"] is None
    assert row["gap"] is None
    assert row["status"] == "pending"
    assert entry["tracking_issues"] == [issue]
    assert any(
        claim["key"] in reason for reason in cmp.fresh(entry, SEARCH_DATE, WINDOW)
    )

    _write_record(record, tmp_path)
    _, (result,), _ = ingest_analysis_comparables.stage(tmp_path)
    assert result.status.value == "concept_mismatch"
    assert result.computed_value == -100.0
    assert json.loads(result.pe_construction)["compared"] is False

    record.analysis["published"] = SEARCH_DATE
    record.search_log["searches"][0]["kind"] = "prepublish"
    assert any("was found before publication" in e for e in errors_of(record))


# --- the motivating case -------------------------------------------------------------


def test_childcare_gap_fails_the_gate_without_its_explanation():
    record = childcare()
    record.annotations = [
        n for n in record.annotations if n["id"] != "hours-draw-microcosm-1126"
    ]
    unexplained = [e for e in errors_of(record) if "no annotation explains it" in e]
    # three central years, and the two scenario ranges
    assert len(unexplained) == 7
    assert any("centax_static_central_fy2027 is -45.8%" in e for e in unexplained)


def test_childcare_figures_are_what_the_published_files_imply():
    rows = {r["key"]: r for r in cmp.evaluate(childcare(), POLICY)}
    assert rows["centax_static_central_fy2027"]["gap"] == pytest.approx(
        0.434 / 0.80 - 1
    )
    assert rows["centax_static_central_fy2029"]["gap"] == pytest.approx(
        0.505 / 0.98 - 1
    )
    assert rows["centax_static_central_fy2028"]["gap"] == pytest.approx(
        0.484 / 0.88 - 1
    )
    # the scenario range is over by its nearer bound, the low-cost scenario
    assert rows["centax_static_low_cost_fy2027"]["group_gap"] == pytest.approx(
        0.434 / 0.58 - 1
    )
    # compared across two worlds, so constructed rather than comparable
    assert rows["centax_static_central_fy2027"]["status"] == "constructed"
    # net of behaviour beside the dashboard's net figure, labelled a mismatch
    assert (
        rows["centax_net_central_fy2027"]["nearest"]
        == "both_schemes_dynamic_central_fy2027"
    )
    assert rows["centax_net_central_fy2027"]["status"] == "concept_mismatch"
    assert rows["centax_net_central_fy2027"]["gap"] is None
    assert "nearest_gap" not in rows["centax_net_central_fy2027"]
    # CBP's net gain against the dashboard's net cost: compared, signs disagree
    assert (
        rows["cbp_net_table3_fy2027"]["estimate"]
        == "both_schemes_dynamic_central_fy2027"
    )
    assert rows["cbp_net_table3_fy2027"]["sign_disagrees"]
    assert rows["cbp_net_table3_fy2027"]["over"]


# --- prepublication regressions on the published childcare record ----------------

CBP = "cbp_net_table2_fy2026"
CENTAX = "centax_static_central_fy2027"
DYNAMIC = "both_schemes_dynamic_central_fy2026"


@pytest.fixture
def review_case(monkeypatch, capsys):
    record = childcare()
    monkeypatch.setattr(cmp, "load_analysis", lambda directory: record)

    def check(*diagnostics):
        status = cmp._main(["check", str(CHILDCARE)])
        output = capsys.readouterr().out
        for diagnostic in diagnostics:
            assert diagnostic in output, output
        assert status == int(bool(diagnostics)), output

    assert errors_of(record) == []
    # Before publication there is nothing to withdraw.
    record.analysis["published"] = None
    del record.analysis["withdrawn"]
    record.search_log["searches"][0]["kind"] = "prepublish"
    assert errors_of(record) == []
    return record, check


def _unannotated(record, key=CENTAX):
    membership = next(n["claims"] for n in record.annotations if key in n["claims"])
    membership.remove(key)
    return next(c for c in record.claims if c["key"] == key)


def _set_aside(record):
    claim = _unannotated(record, CBP)
    claim.pop("compare_to")
    claim.update(nearest_estimate=DYNAMIC, pe_missing="No matching estimate.")
    mismatch = next(
        n for n in record.annotations if n["id"] == "centax-net-vs-dashboard-dynamic"
    )
    mismatch["claims"].append(CBP)
    return claim


def test_review_baseline_identity(review_case):
    record, check = review_case
    claim = _set_aside(record)
    claim["baseline_policy"] = "current_law"
    check(f"it is the same quantity as {DYNAMIC}")
    claim["baseline_policy"] = "current_policy"
    check()


def test_review_explicit_current_law(review_case):
    record, check = review_case
    claim = next(c for c in record.claims if c["key"] == CBP)
    claim["baseline_policy"] = "current_law"
    check()
    claim["baseline_policy"] = None
    record.analysis["worlds"][claim["world"]]["baseline"] = "current_law"
    check()


@pytest.mark.parametrize(
    "phrase",
    [
        "cost reduction",
        "cost decrease",
        "cost avoided",
        "net cost cut",
        "spending cost savings",
        "cost is lower",
        "cost falls",
        "cost less",
        "cost-reducing",
        "cost was reduced",
        "cost (reduction)",
        "cost saving",
        "costs avoided",
    ],
)
def test_review_reversing_convention(review_case, phrase):
    record, check = review_case
    c = _unannotated(record, "cbp_net_table3_fy2026")
    c["compare_to"] = {
        "pe_estimate": "both_schemes_dynamic_high_fy2026",
        "reason": "The high-response variant, to put the claim near an estimate.",
    }
    c["conditions"]["sign_convention"] = "positive = " + phrase
    check("the sign convention does not orient the value")
    c["conditions"]["sign_convention"] = "positive = cost to the Exchequer"
    check()
    c["conditions"]["sign_convention"] = "positive = gain to the Exchequer"
    check("no annotation explains it")


@pytest.mark.parametrize("key", [CENTAX, CBP])
def test_review_currency(review_case, key):
    record, check = review_case
    c = _unannotated(record, key)
    c.pop("compare_to")
    c.update(pe_missing="No matching estimate.", unit_concept="usd")
    check("normalization declares GBP but unit_concept is 'usd'")
    c["normalization"] = c["normalization"].replace("GBP", "USD")
    # another currency is one difference, whatever world the claim is filed under
    check("name the nearest in nearest_estimate")


@pytest.mark.parametrize(
    "field,value",
    [("period", 2025), ("metric", "benefit_cost_change"), ("unit_concept", "usd")],
)
def test_review_single_identity_difference(review_case, field, value):
    record, check = review_case
    c = _set_aside(record)
    c[field] = value
    c["conditions"].pop("fy")
    c["normalization"] = "billions x 1e9"
    c.pop("nearest_estimate")
    _unannotated(record, CBP)
    check("name the nearest in nearest_estimate")
    c["nearest_estimate"] = DYNAMIC
    check("sits beside its nearest estimate uncompared")
    record.annotations.append(note("scope", [CBP], "concept_mismatch"))
    check()


def test_review_world_alias(review_case):
    record, check = review_case
    c = _set_aside(record)
    worlds = record.analysis["worlds"]
    worlds["alias"] = worlds[c["world"]].copy()
    c["world"] = "alias"
    check(f"it is the same quantity as {DYNAMIC}")
    worlds["alias"]["baseline"] = "current_law"
    check(f"it is the same quantity as {DYNAMIC}")
    worlds["alias"]["description"] = (
        "The same reform restricted to a different population"
    )
    check()


def test_review_program_newline(review_case):
    record, check = review_case
    c = _set_aside(record)
    c["conditions"]["program"] += "\n"
    check("conditions.program must name the programme (a slug)")
    c["conditions"]["program"] = "another_programme"
    check()


@pytest.mark.parametrize(
    "field,proposal", [("metric", "proposed_metric"), ("unit_concept", "proposed_unit")]
)
def test_review_registered_proposal(review_case, field, proposal):
    record, check = review_case
    c = _set_aside(record)
    c[proposal], c[field] = c[field], None
    check(f"{proposal} {c[proposal]!r} is already registered")
    c[proposal] = "a_new_concept"
    if field == "unit_concept":
        c["normalization"] = "billions x 1e9"
    check()


def test_review_table_chart(review_case):
    record, check = review_case
    c = _unannotated(record)
    c.update(value_kind="approx_chart_reading", value_raw="-434m", value=-434000000)
    check(
        "chart reading needs a chart or figure locator",
        "chart reading needs a reading method",
    )
    c["publication"]["locator"] = "Figure 4.2, page 41"
    check("chart reading needs a reading method")
    c["note"] = "Interpolated between the two labelled gridlines."
    check()
    c["publication"]["locator"] = "Page 41"
    check("chart reading needs a chart or figure locator")
    c["publication"]["locator"] = "Table 4.2 below Figure 1"
    check("chart reading needs a chart or figure locator")


def test_review_reused_cell(review_case):
    record, check = review_case
    c = _unannotated(record)
    c.update(value_raw="-520m", value=-520000000)
    check("reuse the same printed value", "shared_value_reason")
    c["shared_value_reason"] = "The source applies one estimate to both policies."
    check()
    c.pop("shared_value_reason")
    c["quote"] += " -520m"
    other = next(x for x in record.claims if x["key"] == "centax_net_central_fy2027")
    other["quote"] = c["quote"]
    check()
    c["quote"] = other["quote"] = c["quote"].removesuffix(" -520m")
    c["publication"]["locator"] = "Table 4.3, page 42"
    check()


def _static_estimate(record):
    return next(
        e
        for e in record.analysis["pe_estimates"]
        if e["key"] == "thirty_hours_static_fy2027"
    )


def test_review_field_conflict(review_case):
    record, check = review_case
    clone = copy.deepcopy(_static_estimate(record))
    clone.update(key="clone", value_raw="0.80", value=-800000000)
    record.analysis["pe_estimates"].append(clone)
    _unannotated(record)["compare_to"]["pe_estimate"] = "clone"
    check("conflicting values for pinned field")
    clone["provenance"]["field"] = "budget.gross_bn.other.2027"
    # the clone is the same quantity as the estimate the claim is far from
    check("say in compare_to.reason why that estimate is its counterpart")
    claim = next(c for c in record.claims if c["key"] == CENTAX)
    claim["compare_to"]["reason"] = "CenTax scores the variant this estimate is for."
    check()


def test_review_one_cell_read_in_two_orientations(review_case):
    record, check = review_case
    cost = copy.deepcopy(_static_estimate(record))
    cost.update(key="cost", metric="benefit_cost_change", value=-cost["value"], sign=1)
    cost["conditions"]["sign_convention"] = "positive = cost to the Exchequer"
    record.analysis["pe_estimates"].append(cost)
    check()


@pytest.mark.parametrize("digest", ["b" * 64, "ab" * 32])
def test_review_digest_conflict(review_case, digest):
    record, check = review_case
    prov = _static_estimate(record)["provenance"]
    prov["sha256"] = digest
    record.search_log["searches"][0]["results_pins"] = cmp.current_pins(record.analysis)
    check("conflicting SHA-256 for pinned file")
    prov.update(path="other/results.json", sha256="cd" * 32)
    record.search_log["searches"][0]["results_pins"] = cmp.current_pins(record.analysis)
    check()


@pytest.mark.parametrize(
    "printed,raw",
    [
        ("-434 B", "-434 B"),
        ("-434b", "-434b"),
        ("-434 billions", "-434"),
        ("-434 billions", "-434 billions"),
    ],
)
def test_review_unsupported_scale(review_case, printed, raw):
    record, check = review_case
    c = _unannotated(record)
    c.update(quote=f"Cost {printed}", value_raw=raw, value=-434000000)
    check(
        "unsupported scale"
        if printed == raw
        else "quote does not print the value '-434'"
    )
    c.update(quote="Cost -434 million", value_raw="-434 million")
    check()


def test_review_duplicate_search_pin(review_case):
    record, check = review_case
    pins = record.search_log["searches"][0]["results_pins"]
    pins.append(pins[0])
    check("duplicate results_pins")
    entry = cmp.index_entry(record, POLICY)
    assert cmp.fresh(entry, SEARCH_DATE, WINDOW)
    pins.pop()
    check()
    assert not cmp.fresh(cmp.index_entry(record, POLICY), SEARCH_DATE, WINDOW)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.invalid/no.pdf",
        "https://example.org/#",
        "https://example.net/doc",
        "https://www.example.com/doc",
        "https://site.example/x",
        "https://site.test/a",
        "https://localhost/doc",
        "https://ifs.org.uk/#",
        "https://ifs.org.uk/report#",
    ],
)
def test_review_placeholder_citation(review_case, url):
    record, check = review_case
    basis = record.annotations[0]["basis"] = [{"kind": "document", "ref": url}]
    check("reserved host or empty fragment")
    basis[0]["ref"] = "https://ifs.org.uk/report#page=2"
    check()


def test_review_manifest_digest(review_case):
    record, check = review_case
    primary = next(m for m in record.manifest if "centax" in m["url"])
    for new in ("0" * 64, "a1" * 32):
        old = primary["sha256"]
        primary["sha256"] = new
        for c in record.claims:
            if c["publication"]["primary_sha256"] == old:
                c["publication"]["primary_sha256"] = new
        if new == "0" * 64:
            check("degenerate SHA-256")
        else:
            check()


def test_review_none_found_query(review_case):
    record, check = review_case
    obr = next(p for p in _search(record) if p["producer"] == "obr")
    obr["queries"] = ["x"]
    check("none_found needs a query of two words or eight characters")
    for query in ("UK tax", "benefits"):
        obr["queries"] = ["x", query]
        check()


# --- the gate as a property -------------------------------------------------------------

money = st.floats(min_value=1e3, max_value=1e12, allow_nan=False, allow_infinity=False)


def _signed_record(pe: float, ext: float, annotate=False):
    """A synthetic record whose external value is printed with its own sign."""
    record = synthetic(pe, ext, annotate=annotate)
    return record


@settings(max_examples=200, deadline=None)
@given(pe=money, ext=money, pe_negative=st.booleans(), ext_negative=st.booleans())
@example(pe=1250, ext=1000, pe_negative=False, ext_negative=False)
@example(pe=750, ext=1000, pe_negative=True, ext_negative=True)
def test_gate_fails_exactly_when_an_unexplained_gap_exceeds_the_threshold(
    pe, ext, pe_negative, ext_negative
):
    pe = float(round(pe)) * (-1 if pe_negative else 1)
    ext = float(round(ext)) * (-1 if ext_negative else 1)
    gap = pe / ext - 1
    errors = errors_of(_signed_record(pe, ext))
    gate_errors = [e for e in errors if "no annotation explains it" in e]
    assert [e for e in errors if e not in gate_errors] == []
    should_fail = abs(gap) > THRESHOLD or (pe > 0) != (ext > 0)
    assert bool(gate_errors) == should_fail


@settings(max_examples=60, deadline=None)
@given(pe=money, ext=money, flip=st.booleans())
def test_an_explained_gap_always_passes(pe, ext, flip):
    ext = float(round(ext)) * (-1 if flip else 1)
    assert errors_of(synthetic(-float(round(pe)), ext, annotate=True)) == []


def test_an_annotation_that_does_not_explain_the_gap_fails():
    record = synthetic(-100.0, -300.0, annotate=True)
    record.annotations[0]["explains_gap"] = False
    assert any("explains_gap: true" in e for e in errors_of(record))


# --- no evasion: relabelling a like-for-like claim never hides its gap ---------------


EVASIONS = {
    "null metric": lambda r: claim0(r).update(
        metric=None,
        proposed_metric="cost",
        compare_to=None,
        pe_missing="a different metric entirely",
    ),
    "uncompared with a one-line reason": lambda r: claim0(r).update(
        compare_to=None, pe_missing="a different concept, says the stager"
    ),
    "time basis annual": lambda r: claim0(r).update(time_basis="annual"),
    "period moved, fy kept": lambda r: claim0(r).update(period=2031),
    "basis relabelled to net": lambda r: claim0(r)["conditions"].update(
        basis="post_behavioural"
    ),
    "price base relabelled": lambda r: claim0(r)["conditions"].update(prices="real"),
    "programme relabelled": lambda r: claim0(r)["conditions"].update(
        program="another_programme"
    ),
    "chart reading at a different value": lambda r: claim0(r).update(
        value_kind="approx_chart_reading",
        value=-299.0,
        note="read off the chart by eye",
    ),
    "NaN value": lambda r: claim0(r).update(value=float("nan")),
    "unsigned magnitude": lambda r: claim0(r)["conditions"].update(
        change_direction="unsigned"
    ),
    "two-sided convention": lambda r: claim0(r)["conditions"].update(
        sign_convention="positive = yield; negative = reduction in borrowing"
    ),
    "cumulative": lambda r: claim0(r).update(value_kind="cumulative"),
    "a one-sided bound": lambda r: claim0(r).update(value_kind="lower_bound"),
    "relabelled concept mismatch": lambda r: r.annotations.append(
        note("x", ["ext_cost_fy2027"], "concept_mismatch", explains=True)
    ),
    "same quantity set aside as a mismatch": lambda r: (
        claim0(r).update(
            compare_to=None,
            pe_missing="said to be a different concept",
            nearest_estimate="pe_cost_fy2027",
        ),
        r.annotations.append(note("x", ["ext_cost_fy2027"], "concept_mismatch")),
    ),
    "placeholder basis": lambda r: r.annotations.append(
        {
            **note("x", ["ext_cost_fy2027"], "comparable", explains=True),
            "basis": [{"kind": "document", "ref": "#"}],
        }
    ),
    "a directory as basis": lambda r: r.annotations.append(
        {
            **note("x", ["ext_cost_fy2027"], "comparable", explains=True),
            "basis": [{"kind": "document", "ref": "sources"}],
        }
    ),
    "a bare host as basis": lambda r: r.annotations.append(
        {
            **note("x", ["ext_cost_fy2027"], "comparable", explains=True),
            "basis": [{"kind": "document", "ref": "https://ifs.org.uk"}],
        }
    ),
    "pending before publication": lambda r: r.annotations.append(
        note(
            "x",
            ["ext_cost_fy2027"],
            "pending",
            tracking_issue="https://github.com/PolicyEngine/test/issues/9",
        )
    ),
    "same-day reharvest": lambda r: (
        post_publication(r, later=SEARCH_DATE),
        r.annotations.append(
            note(
                "x",
                ["ext_cost_fy2027"],
                "pending",
                tracking_issue="https://github.com/PolicyEngine/test/issues/9",
            )
        ),
    ),
    "future-dated reharvest": lambda r: (
        post_publication(r, later="2099-12-31"),
        r.annotations.append(
            note(
                "x",
                ["ext_cost_fy2027"],
                "pending",
                tracking_issue="https://github.com/PolicyEngine/test/issues/9",
            )
        ),
    ),
    "reharvest with no publication date": lambda r: (
        post_publication(r),
        r.analysis.update(published=None),
        r.annotations.append(
            note(
                "x",
                ["ext_cost_fy2027"],
                "pending",
                tracking_issue="https://github.com/PolicyEngine/test/issues/9",
            )
        ),
    ),
    "logged under open_search": lambda r: (
        claim0(r).update(found_by="open_search"),
        r.search_log["searches"][0].update(
            producers=_producers("open_search", ["ext_cost_fy2027"])
        ),
    ),
    "scale word disagrees": lambda r: claim0(r).update(
        value_raw="-100bn", quote="Cost -100bn"
    ),
}


@pytest.mark.parametrize(
    "name,diagnostic",
    [
        ("null metric", "name the nearest in nearest_estimate"),
        ("uncompared with a one-line reason", "name the nearest in nearest_estimate"),
        ("time basis annual", "time_basis 'annual' differs from"),
        ("period moved, fy kept", "period 2031 is not 2027-28's end year"),
        ("basis relabelled to net", "basis 'post_behavioural' differs from"),
        ("price base relabelled", "real prices need conditions.price_base"),
        ("programme relabelled", "program 'another_programme' differs from"),
        (
            "chart reading at a different value",
            "value -299.0 is not value_raw '-100.0'",
        ),
        ("NaN value", "value must be finite"),
        ("unsigned magnitude", "signs.py reads the convention as magnitude"),
        ("two-sided convention", "a listed wording for the other direction"),
        ("cumulative", "a cumulative claim has conditions.window_kind total"),
        ("a one-sided bound", "a lower_bound is not one figure to compare"),
        ("relabelled concept mismatch", "a concept mismatch is not compared"),
        (
            "same quantity set aside as a mismatch",
            "it is the same quantity as pe_cost_fy2027",
        ),
        ("placeholder basis", "basis ref is empty or a placeholder"),
        ("a directory as basis", "document basis 'sources' is neither"),
        ("a bare host as basis", "document basis 'https://ifs.org.uk' is neither"),
        ("pending before publication", "was found before publication"),
        ("same-day reharvest", "a reharvest search is dated after publication"),
        ("future-dated reharvest", "dated 2099-12-31, after today"),
        (
            "reharvest with no publication date",
            "a reharvest search needs analysis.json published",
        ),
        ("logged under open_search", "logged under ifs's own entry, not open_search"),
        (
            "scale word disagrees",
            "states the scale 'bn', but 'as printed' assumes none",
        ),
    ],
)
def test_no_relabelling_hides_an_unexplained_gap(name, diagnostic):
    for pe in (-100.0, -300.0):
        record = synthetic(pe, -100.0)
        errors = errors_of(record)
        if pe == -100.0:
            assert errors == []
        else:
            assert any(cmp.UNEXPLAINED in e for e in errors)
        EVASIONS[name](record)
        errors = errors_of(record)
        assert any(diagnostic in e for e in errors), errors


# --- search integrity -----------------------------------------------------------------


def test_a_search_cannot_be_dated_after_today():
    errors = mutate(lambda r: r.search_log["searches"][0].update(date="2099-01-01"))
    assert any("after today" in e for e in errors)


def test_a_search_cannot_predate_the_producer_list():
    def f(r):
        r.search_log["searches"][0].update(date="2026-10-01", producers=[])
        claim0(r)["found_on"] = "2026-10-01"
        claim0(r)["publication"]["date"] = "2026-09-01"

    errors = mutate(f)
    assert any("before the UK producer list" in e for e in errors)


def test_a_prepublish_search_comes_before_publication():
    errors = mutate(lambda r: r.analysis.update(published="2026-10-20"))
    assert any(
        "a prepublish search is dated on or before publication" in e for e in errors
    )


def test_a_backfill_needs_and_follows_publication():
    def f(r):
        r.search_log["searches"][0]["kind"] = "backfill"

    assert any("needs analysis.json published" in e for e in mutate(f))

    def g(r):
        r.search_log["searches"][0]["kind"] = "backfill"
        r.analysis["published"] = "2026-10-22"

    errors = mutate(g)
    assert any("after publication" in e or "no later than today" in e for e in errors)


def test_only_the_first_search_is_prepublish_or_backfill():
    def f(r):
        post_publication(r, kind="reharvest")
        r.search_log["searches"][1]["kind"] = "backfill"

    assert any("only the first search is backfill" in e for e in mutate(f))


def test_a_reharvest_find_may_wait_on_its_issue():
    record = post_publication(synthetic(-100.0, -300.0))
    assert any("no annotation explains it" in e for e in errors_of(record))
    record.annotations.append(
        note(
            "new-find",
            ["ext_cost_fy2027"],
            "pending",
            tracking_issue="https://github.com/PolicyEngine/test/issues/3",
        )
    )
    assert errors_of(record) == []
    entry = cmp.index_entry(record, POLICY)
    assert entry["pending"] == 1
    assert entry["tracking_issues"] == ["https://github.com/PolicyEngine/test/issues/3"]
    report = cmp.report(record, "2026-10-22", POLICY)
    assert report["new_claims"] == ["ext_cost_fy2027"]
    assert report["over_threshold"][0]["tracking_issue"].endswith("/3")


def test_a_backfill_find_may_wait_on_its_issue():
    def f(r):
        r.analysis["published"] = "2026-10-12"
        r.search_log["searches"][0]["kind"] = "backfill"

    record = synthetic(-100.0, -300.0)
    f(record)
    record.annotations.append(
        note(
            "x",
            ["ext_cost_fy2027"],
            "pending",
            tracking_issue="https://github.com/PolicyEngine/test/issues/4",
        )
    )
    assert errors_of(record) == []


def test_a_new_results_file_needs_a_new_search():
    def f(r):
        r.analysis["pe_estimates"][0]["provenance"]["commit"] = "c" * 40

    errors = mutate(f)
    assert any("a new results file needs a new search" in e for e in errors)


def test_search_cannot_cite_results_from_a_later_utc_date():
    record = synthetic(-100.0, -105.0)
    prov = record.analysis["pe_estimates"][0]["provenance"]
    prov["computed_at"] = "2030-01-01"
    assert any("computed after the search" in e for e in errors_of(record))
    prov["computed_at"] = "2026-10-21T23:00-03:00"
    assert any("computed after the search" in e for e in errors_of(record))
    prov["computed_at"] = "2026-10-20T23:00-03:00"
    assert errors_of(record) == []


def test_a_superseded_estimate_stays_as_history():
    record = synthetic(-100.0, -105.0)
    old = copy.deepcopy(record.analysis["pe_estimates"][0])
    old.update(superseded_on="2026-10-21")
    old["provenance"]["computed_at"] = "2026-10-19"
    new = record.analysis["pe_estimates"][0]
    new["provenance"]["commit"] = "c" * 40
    record.analysis["superseded_estimates"] = [old]
    record.search_log["searches"][0]["results_pins"] = [
        f"PolicyEngine/test@{'c' * 40}:{SHA}"
    ]
    assert errors_of(record) == []
    old["conditions"]["program"] = "different_programme"
    assert any("history must describe" in e for e in errors_of(record))
    old["conditions"]["program"] = new["conditions"]["program"]
    old["provenance"]["computed_at"] = new["provenance"]["computed_at"]
    assert any("must be distinct" in e for e in errors_of(record))


def test_estimate_history_is_ordered_across_time_zones():
    record = synthetic(-100.0, -105.0)
    current = record.analysis["pe_estimates"][0]
    old = copy.deepcopy(current)
    old.update(superseded_on="2026-10-21")
    record.analysis["superseded_estimates"] = [old]
    old["provenance"]["computed_at"] = "2026-10-19T23:00-03:00"
    current["provenance"]["computed_at"] = "2026-10-20T01:00Z"
    assert any("must be distinct" in e for e in errors_of(record))

    current["provenance"]["computed_at"] = "2026-10-20T04:00Z"
    assert errors_of(record) == []

    old["superseded_on"] = "2026-10-19"
    assert any(
        "superseded_on predates computed_at in UTC" in e for e in errors_of(record)
    )

    old["provenance"]["computed_at"] = "2026-02-30"
    assert any("must be an ISO date or time" in e for e in errors_of(record))


def test_ingest_normalizes_history_for_database_timestamp_order(tmp_path, monkeypatch):
    record = synthetic(-100.0, -105.0)
    current = record.analysis["pe_estimates"][0]
    current["provenance"]["computed_at"] = "2026-10-20T04:00Z"
    history = record.analysis["superseded_estimates"] = []
    for timestamp in ("2026-10-19T23:00-03:00", "2026-10-20T01:00Z"):
        old = copy.deepcopy(current)
        old["superseded_on"] = "2026-10-21"
        old["provenance"]["computed_at"] = timestamp
        history.append(old)
    (tmp_path / record.name).mkdir()
    monkeypatch.setattr(cmp, "load_analysis", lambda _: record)

    _, results, _ = ingest_analysis_comparables.stage(tmp_path)
    assert [r.computed_at for r in results] == [
        "2026-10-20T04:00:00+00:00",
        "2026-10-20T02:00:00+00:00",
        "2026-10-20T01:00:00+00:00",
    ]


@pytest.mark.parametrize("timestamp", ["2026-10-20T04:30.5Z", "2026-10-20T04:30+00:60"])
def test_computed_at_refuses_misinterpreted_iso_times(timestamp):
    assert cmp.computed_at_utc(timestamp) is None


@pytest.mark.parametrize("old_bundle", ["test-dataset", "older-test-dataset"])
def test_same_day_rerun_uses_the_current_estimate_in_sqlite_and_populations(
    tmp_path, old_bundle
):
    record = synthetic(-100.0, -105.0)
    current = record.analysis["pe_estimates"][0]
    old = copy.deepcopy(current)
    old.update(value=-110.0, value_raw="110.0", superseded_on="2026-10-21")
    old["provenance"]["dataset"] = old_bundle
    current["provenance"].update(commit="c" * 40, computed_at="2026-10-20T12:00Z")
    old["provenance"]["computed_at"] = "2026-10-20T10:00Z"
    older = copy.deepcopy(old)
    older.update(value=-111.0, value_raw="111.0")
    older["provenance"].update(commit="d" * 40, computed_at="2026-10-20T08:00Z")
    record.analysis["superseded_estimates"] = [older, old]
    record.search_log["searches"][0]["results_pins"] = [cmp.pin(current["provenance"])]

    _write_record(record, tmp_path)

    scores, results, _ = ingest_analysis_comparables.stage(tmp_path)
    # Staged timestamps must be distinct. Exercise the storage tie-break
    # independently with the same pins at date-only precision.
    results = [replace(r, computed_at="2026-10-20") for r in results]
    db_path = tmp_path / "scorecard.db"
    db = ScorecardDB(db_path)
    db.upsert_scores(scores)
    db.add_results(results)
    stored = db.conn.execute("SELECT pe_value, data_bundle FROM comparisons").fetchone()
    db.close()
    build_db._assert_deterministic_result_order(db_path)

    populations_path = tmp_path / "populations.json"
    export_populations.export(db_path, populations_path)
    (exported,) = json.loads(populations_path.read_text())["rows"]
    (indexed,) = cmp.index_entry(record, POLICY)["comparisons"]

    assert (indexed["pe_value"], stored["pe_value"], exported["latest"]["value"]) == (
        -100.0,
        -100.0,
        -100.0,
    )
    assert stored["data_bundle"] == exported["latest"]["data_bundle"] == "test-dataset"
    assert [result["value"] for result in exported["results"]] == [
        -110.0,
        -111.0,
        -100.0,
    ]

    # Duplicate rows for the same superseded pin still fail the build.
    db = ScorecardDB(db_path)
    db.add_results([results[-1]])
    db.close()
    with pytest.raises(SystemExit, match="pe_results ordering ties"):
        build_db._assert_deterministic_result_order(db_path)


@pytest.mark.parametrize(
    ("old_period", "is_same_quantity"),
    [
        ({"fy": "2027-28"}, False),
        ({"window": "FY2027-2028", "window_kind": "annual_average"}, False),
        ({"window": "FY2026-2028", "window_kind": "total"}, False),
        ({"window": "FY2026-28", "window_kind": "annual_average"}, True),
    ],
)
def test_superseded_estimate_covers_the_same_window_and_aggregation(
    old_period, is_same_quantity
):
    record = synthetic(-100.0, -105.0)
    current = record.analysis["pe_estimates"][0]
    old = copy.deepcopy(current)
    old.update(superseded_on="2026-10-21")
    old["provenance"]["computed_at"] = "2026-10-19"
    old["conditions"].pop("fy")
    old["conditions"].update(old_period)
    record.analysis["superseded_estimates"] = [old]
    for figure in (claim0(record), current):
        figure["conditions"].pop("fy")
        figure["conditions"].update(window="FY2026-2028", window_kind="annual_average")

    errors = errors_of(record)
    if is_same_quantity:
        assert errors == []
    else:
        assert len(errors) == 1
        assert "superseded_estimates[0]: history must describe" in errors[0]


def test_the_first_search_is_never_a_later_kind():
    for kind in cmp.LATER_KINDS:
        errors = mutate(lambda r, k=kind: r.search_log["searches"][0].update(kind=k))
        assert any("prepublish or backfill" in e for e in errors), kind


# --- each other rule fails a record that breaks it ---------------------------------


def _search(record):
    return record.search_log["searches"][0]["producers"]


def _calculator(record):
    """The synthetic record as a household calculator: no fixed estimate."""
    record.analysis["pe_estimates"] = []
    record.analysis["calculator"] = {
        "reason": "Computes the change for the household the reader describes."
    }
    record.search_log["searches"][0]["results_pins"] = []
    claim0(record).update(
        compare_to=None, pe_missing="the calculator publishes no aggregate"
    )
    return record


def test_a_household_calculator_is_searched_with_no_estimates():
    assert errors_of(_calculator(synthetic(-100.0, -105.0))) == []


@pytest.mark.parametrize("missing", [None, "omit"])
def test_a_calculator_can_build_an_index_without_pe_estimates(missing):
    record = _calculator(synthetic(-100.0, -105.0))
    if missing is None:
        record.analysis["pe_estimates"] = None
    else:
        del record.analysis["pe_estimates"]
    assert errors_of(record) == []
    assert cmp.index_entry(record, POLICY)["current_pins"] == []


def test_only_a_declared_calculator_may_pin_no_estimates():
    record = _calculator(synthetic(-100.0, -105.0))
    record.analysis.pop("calculator")
    assert any("pe_estimates is empty" in e for e in errors_of(record))
    record = _calculator(synthetic(-100.0, -105.0))
    record.analysis["calculator"] = {"reason": "short"}
    assert any("calculator must be" in e for e in errors_of(record))
    record = _calculator(synthetic(-100.0, -105.0))
    record.search_log["searches"][0]["results_pins"] = [PIN]
    assert any("compares no results file" in e for e in errors_of(record))


def test_a_skipped_producer_fails():
    errors = mutate(lambda r: _search(r).pop(0))
    assert any("producers not searched: ['obr']" in e for e in errors)


def test_adding_a_producer_does_not_reclassify_earlier_open_search_finds():
    record = synthetic(-100.0, -105.0)
    claim = claim0(record)
    claim.update(source="test_lab", found_by="open_search")
    for producer in _search(record):
        if producer["producer"] == "ifs":
            producer.update(result="none_found", claims=[])
        if producer["producer"] == "open_search":
            producer.update(result="found", claims=[claim["key"]])
    assert errors_of(record) == []
    producers = copy.deepcopy(PRODUCERS)
    producers["countries"]["UK"].append(
        {"slug": "test_lab", "added": "2026-10-22", "applies_to": "all"}
    )
    assert cmp.validate(record, producers, POLICY) == []


def test_an_unlisted_producer_fails():
    errors = mutate(
        lambda r: _search(r).append(
            {
                "producer": "made_up",
                "result": "none_found",
                "queries": ["q"],
                "claims": [],
            }
        )
    )
    assert any("not on the UK list" in e for e in errors)


def test_not_applicable_needs_the_scope_to_exclude_the_producer():
    errors = mutate(lambda r: _search(r)[0].update(result="not_applicable", queries=[]))
    assert any("applies to 'uk_wide'" in e for e in errors)


def test_a_search_with_nothing_run_fails():
    errors = mutate(lambda r: _search(r)[0].update(queries=[], checked=[]))
    assert any("no query run" in e for e in errors)


def test_queries_are_a_list_of_strings():
    errors = mutate(lambda r: _search(r)[0].update(queries="x"))
    assert any("lists of strings" in e for e in errors)


def test_found_not_staged_says_what_and_where():
    errors = mutate(lambda r: _search(r)[0].update(result="found_not_staged", note=""))
    assert any("lists the pages it was seen on" in e for e in errors)
    assert any("says what was found" in e for e in errors)


def test_a_claim_no_search_found_fails():
    def f(r):
        for p in _search(r):
            if p["producer"] == "ifs":
                p.update(claims=[], result="none_found")

    assert any("no search entry lists this claim" in e for e in mutate(f))


def test_a_listed_producer_finds_only_its_own_claims():
    errors = mutate(lambda r: claim0(r).update(source="resolution_foundation"))
    assert any("logged under resolution_foundation's own entry" in e for e in errors)


@pytest.mark.parametrize("source", ["policyengine", "academic", "open_search"])
def test_a_source_names_a_real_producer(source):
    errors = mutate(lambda r: claim0(r).update(source=source))
    assert any("names the producer that published the figure" in e for e in errors)


def test_an_unused_primary_fails():
    def f(r):
        extra = dict(
            r.manifest[0], sha256="dc" * 32, url="https://ifs.org.uk/other.pdf"
        )
        r.manifest.append(extra)

    assert any("cited by no claim" in e for e in mutate(f))

    def checked(r):
        f(r)
        _search(r)[0]["checked"] = ["https://ifs.org.uk/other.pdf"]

    assert mutate(checked) == []

    def linked(r):
        f(r)
        r.annotations.append(
            {
                **note("x", ["ext_cost_fy2027"], "comparable"),
                "basis": [
                    {"kind": "document", "ref": "https://ifs.org.uk/other.pdf#page=2"}
                ],
            }
        )

    assert not any("cited by no claim" in e for e in mutate(linked))


def test_a_value_that_is_not_what_was_printed_fails():
    errors = mutate(lambda r: claim0(r).update(value=-999.0))
    assert any("is not value_raw" in e for e in errors)


def test_a_quote_without_the_value_fails():
    errors = mutate(lambda r: claim0(r).update(quote="no number here"))
    assert any("quote does not print the value" in e for e in errors)


def test_an_unhashed_primary_fails():
    errors = mutate(lambda r: claim0(r)["publication"].update(primary_sha256="c" * 64))
    assert any("not in manifest.jsonl" in e for e in errors)


def test_a_publication_date_is_real_and_not_after_its_finding():
    assert any(
        "real YYYY-MM-DD" in e
        for e in mutate(lambda r: claim0(r)["publication"].update(date="2026-02-31"))
    )
    assert any(
        "after it was found" in e
        for e in mutate(lambda r: claim0(r)["publication"].update(date="2026-10-30"))
    )


def test_a_different_world_needs_a_reason():
    def f(r):
        r.analysis["worlds"]["other"] = {
            "policy": "uk_other",
            "description": "another world here",
        }
        claim0(r)["world"] = "other"

    assert any("compare across worlds only with" in e for e in mutate(f))


@pytest.mark.parametrize("status", ["comparable", "pe_gap"])
def test_a_cross_world_comparison_is_constructed(status):
    def f(r):
        r.analysis["worlds"]["other"] = {
            "policy": "uk_other",
            "description": "another world here",
        }
        claim0(r)["world"] = "other"
        claim0(r)["compare_to"]["across_worlds"] = {
            "reason": "the quantities are the same in both worlds, as measured",
            "basis": [
                {
                    "kind": "issue",
                    "ref": "https://github.com/PolicyEngine/test/issues/2",
                }
            ],
        }
        r.annotations.append(note("x", ["ext_cost_fy2027"], status, explains=True))

    assert any(f"constructed, not {status}" in e for e in mutate(f))


def test_baselines_must_agree():
    errors = mutate(lambda r: claim0(r).update(baseline_policy="current_policy"))
    assert any("scored against baseline current_policy" in e for e in errors)


def test_a_world_baseline_is_registered():
    errors = mutate(
        lambda r: r.analysis["worlds"]["test_reform"].update(baseline="not_a_world")
    )
    assert any("is not registered" in e for e in errors)


def test_an_unregistered_claim_baseline_fails():
    errors = mutate(
        lambda r: claim0(r).update(baseline_policy="not_a_registered_world")
    )
    assert any("is not registered" in e for e in errors)


def test_a_restated_figure_is_not_compared():
    errors = mutate(lambda r: claim0(r).update(attribution="restated"))
    assert any("only a producer's own estimate is compared" in e for e in errors)


def test_an_administrative_level_belongs_to_a_producer_source():
    errors = mutate(
        lambda r: claim0(r).update(
            benchmark_class="administrative_fact", world="baseline"
        )
    )
    assert any("calibration material" in e for e in errors)


def test_a_compared_claim_names_no_nearest_estimate():
    errors = mutate(lambda r: claim0(r).update(nearest_estimate="pe_cost_fy2027"))
    assert any("a compared claim has no nearest_estimate" in e for e in errors)


def test_a_worlds_title_does_not_change_the_policy():
    r = synthetic(-800, -434)
    _uncompared(r)
    worlds = r.analysis["worlds"]
    worlds["same_reform"] = {**worlds["test_reform"], "label": "Short title"}
    claim0(r)["world"] = "same_reform"
    assert any("same quantity" in e for e in errors_of(r))


@pytest.mark.parametrize("averaged", ["claim", "estimate"])
def test_an_annual_average_may_sit_beside_another_year(averaged):
    r = synthetic(-100, -5)
    c, e = claim0(r), r.analysis["pe_estimates"][0]
    _uncompared(r)
    row = c if averaged == "claim" else e
    row.update(period=2026, time_basis="annual")
    row["conditions"].pop("fy")
    row["conditions"].update(window="2024-2026", window_kind="annual_average")
    c["conditions"]["basis"] = "unstated"
    assert errors_of(r) == []
    row["conditions"]["window_kind"] = "total"
    if averaged == "claim":
        c["value_kind"] = "cumulative"
    assert any("is not near this claim" in x for x in errors_of(r))


@pytest.mark.parametrize("nearest", [{"pe_estimate": "pe_cost_fy2027"}, ["x"], 3])
def test_a_malformed_nearest_estimate_is_reported(nearest):
    r = synthetic(-100, -5)
    _uncompared(r)
    claim0(r)["nearest_estimate"] = nearest
    assert any("name the nearest in" in e for e in errors_of(r))


def test_a_reason_for_comparing_across_worlds_always_cites_its_basis():
    r = synthetic(100, 100)
    claim0(r)["compare_to"]["across_worlds"] = {"reason": "The same policy, restated."}
    assert any("basis must cite" in e for e in errors_of(r))
    claim0(r)["compare_to"]["across_worlds"] = "the same"
    assert any("across_worlds" in e for e in errors_of(r))


def test_an_odd_note_on_an_estimate_still_prints():
    r = synthetic(100, 100)
    r.analysis["pe_estimates"][0]["provenance"]["note"] = ["one", "two"]
    assert "provenance.note[1] two" in _preamble(r, "estimate")[0]


def test_a_nearest_estimate_must_be_near():
    def f(r):
        claim0(r).update(
            compare_to=None,
            pe_missing="a different period entirely",
            period=2031,
            nearest_estimate="pe_cost_fy2027",
        )
        claim0(r)["conditions"].pop("fy")
        claim0(r)["conditions"]["program"] = "different_programme"
        claim0(r)["metric"] = "benefit_cost_change"

    assert any("is not near this claim" in e for e in mutate(f))
    assert any(
        "is not near this claim" in e
        for e in mutate(lambda r: (f(r), claim0(r).update(nearest_estimate="nothing")))
    )


def test_a_result_dates_itself_when_only_the_basis_differs(tmp_path):
    r = synthetic(-100, -5)
    _uncompared(r)
    c, e = claim0(r), r.analysis["pe_estimates"][0]
    c.update(time_basis="annual")
    c["conditions"].pop("fy")
    old = {**copy.deepcopy(e), "superseded_on": "2026-10-20"}
    old["provenance"]["computed_at"] = "2026-10-01T00:00:00+00:00"
    r.analysis["superseded_estimates"] = [old]
    _write_record(r, tmp_path)
    _, results, _ = ingest_analysis_comparables.stage(tmp_path)
    dated = [json.loads(x.pe_construction).get("period") for x in results]
    assert dated == ["2028 fiscal_year"] * 2


@pytest.mark.parametrize("period, basis", [(2026, "annual"), (2028, "fiscal_year")])
def test_a_result_says_which_years_it_averages(tmp_path, period, basis):
    r = synthetic(-100, -5)
    _uncompared(r)
    c, e = claim0(r), r.analysis["pe_estimates"][0]
    e.update(period=period, time_basis=basis)
    e["conditions"].pop("fy")
    window = f"{period - 2}-{period}"
    e["conditions"].update(window=window, window_kind="annual_average")
    c["conditions"]["basis"] = "unstated"
    old = {**copy.deepcopy(e), "superseded_on": "2026-10-20"}
    old["provenance"]["computed_at"] = "2026-10-01T00:00:00+00:00"
    r.analysis["superseded_estimates"] = [old]
    assert errors_of(r) == []
    _write_record(r, tmp_path)
    _, results, _ = ingest_analysis_comparables.stage(tmp_path)
    dated = [json.loads(x.pe_construction).get("period") for x in results]
    assert dated == [f"{window} {basis} annual_average"] * 2


def test_a_window_total_that_differs_only_in_its_dates_must_say_so():
    r = synthetic(-100, -5)
    _uncompared(r)
    c = claim0(r)
    c.update(value_kind="cumulative", period=2026, time_basis="annual")
    c["conditions"].pop("fy")
    c["conditions"].update(window="2024-2026", window_kind="total")
    assert errors_of(r) == []
    # leaving the near estimate unnamed is refused, and so is comparing the two
    silent = copy.deepcopy(r)
    claim0(silent).pop("nearest_estimate")
    assert any("are near this claim" in e for e in errors_of(silent))
    c.update(compare_to={"pe_estimate": c.pop("nearest_estimate")})
    c.pop("pe_missing")
    assert any("a different quantity is not compared" in e for e in errors_of(r))


def test_only_a_claims_kind_makes_it_a_bound_in_the_feed(tmp_path):
    r = synthetic(100, 100)
    claim0(r)["conditions"]["estimate_kind"] = "lower_bound"
    _write_record(r, tmp_path)
    (score,), _, _ = ingest_analysis_comparables.stage(tmp_path)
    assert "estimate_kind" not in score.conditions


def test_a_same_year_estimate_of_another_policy_does_not_displace_the_right_one():
    r = synthetic(-100, -5)
    c = claim0(r)
    other = copy.deepcopy(r.analysis["pe_estimates"][0])
    other.update(key="pe_other_policy_fy2025", world="other_policy", period=2026)
    other["conditions"]["fy"] = "2025-26"
    r.analysis["worlds"]["other_policy"] = {
        **r.analysis["worlds"][c["world"]],
        "description": "A different policy, scored for an earlier year.",
    }
    r.analysis["worlds"]["other_policy"]["label"] = "Another policy"
    r.analysis["pe_estimates"].append(other)
    c.update(
        period=2026,
        time_basis="annual",
        compare_to=None,
        pe_missing="It is priced at 2026 rates.",
        nearest_estimate="pe_cost_fy2027",
    )
    c["conditions"].pop("fy")
    c["conditions"]["basis"] = "unstated"
    r.annotations.append(note("year", [c["key"]], "concept_mismatch"))
    assert errors_of(r) == []
    # naming none is still refused, and so is passing over one of the same policy
    silent = copy.deepcopy(r)
    claim0(silent).pop("nearest_estimate")
    assert any("are near this claim" in e for e in errors_of(silent))
    other["world"] = c["world"]
    assert any("are near this claim" in e for e in errors_of(r))


def test_a_claim_keeps_its_own_year_beside_an_estimate(tmp_path):
    r = synthetic(-100, -5)
    c = claim0(r)
    c.update(
        period=2026,
        time_basis="annual",
        compare_to=None,
        pe_missing="It is priced at 2026 rates.",
    )
    c["conditions"].pop("fy")
    c["conditions"]["basis"] = "unstated"
    # two things apart: the author may leave it alone, or pair it and say why
    assert errors_of(r) == []
    c["nearest_estimate"] = "pe_cost_fy2027"
    assert any("must say why" in e for e in errors_of(r))
    r.annotations.append(note("year", [c["key"]], "concept_mismatch"))
    assert errors_of(r) == []
    entry = cmp.review_sheet(r, POLICY)[0]
    assert "period 2026 vs 2028" in entry["beside"]
    # the result beside it says which year it covers
    _write_record(r, tmp_path)
    _, (result,), _ = ingest_analysis_comparables.stage(tmp_path)
    assert json.loads(result.pe_construction)["period"] == "2028 fiscal_year"
    for field, value in (("metric", "benefit_cost_change"), ("unit_concept", "usd")):
        other = copy.deepcopy(r)
        claim0(other)[field] = value
        assert any("is not near this claim" in e for e in errors_of(other))


def test_a_claim_beside_its_nearest_estimate_needs_a_cited_mismatch():
    def name_it(r):
        claim0(r).update(
            compare_to=None,
            pe_missing="the producer's figure is net of behaviour",
            nearest_estimate="pe_cost_fy2027",
        )
        claim0(r)["conditions"]["basis"] = "post_behavioural"

    assert any("must say why" in e for e in mutate(name_it))

    def annotate(r):
        name_it(r)
        r.annotations.append(
            note("net-vs-static", ["ext_cost_fy2027"], "concept_mismatch")
        )

    assert mutate(annotate) == []


def test_naming_a_mismatch_cannot_hide_a_like_for_like_comparison():
    record = synthetic(-300.0, -100.0)
    other = copy.deepcopy(record.analysis["pe_estimates"][0])
    other["key"] = "pe_net_cost_fy2027"
    other["conditions"]["basis"] = "post_behavioural"
    record.analysis["pe_estimates"].append(other)
    claim0(record).update(
        compare_to=None,
        pe_missing="The named result is net of behaviour.",
        nearest_estimate=other["key"],
    )
    record.annotations.append(
        note("not-the-same", [claim0(record)["key"]], "concept_mismatch")
    )
    assert any(
        "it is the same quantity as pe_cost_fy2027" in e for e in errors_of(record)
    )


def _range_pair(pe, low, high):
    record = synthetic(pe, low)
    c = claim0(record)
    c.update(value_kind="range_low")
    c["conditions"]["range_group"] = "g"
    other = copy.deepcopy(c)
    printed = f"{high:+}"
    other.update(
        key="ext_cost_high_fy2027",
        value_kind="range_high",
        value=high,
        value_raw=printed,
    )
    c["quote"] = other["quote"] = f"Cost {c['value_raw']} to {printed}"
    record.claims.append(other)
    for p in _search(record):
        if p["producer"] == "ifs":
            p["claims"].append(other["key"])
    return record


def test_a_range_is_printed_as_one_or_says_how_the_source_gives_it():
    apart = "the quote does not print '-100.0' and '-200.0' as one range"

    def cells(scenarios=(None, None), reason=None, sha=None):
        record = _range_pair(-150.0, -100.0, -200.0)
        for claim, scenario in zip(record.claims, scenarios):
            claim["quote"] = "2028 -100.0 -200.0"
            if scenario:
                claim["conditions"]["scenario"] = scenario
        if reason:
            claim0(record)["range_reason"] = reason
        if sha:
            record.claims[1]["publication"]["primary_sha256"] = sha
        return errors_of(record)

    why = "The table gives a low-cost and a high-cost scenario."
    assert any(apart in e for e in cells())
    assert any(apart in e for e in cells(("low_cost", "high_cost")))
    assert any(apart in e for e in cells(reason="two cells"))
    assert cells(reason=why) == []
    assert cells(("low_cost", "high_cost"), why) == []
    assert any(
        "bounds come from different publications" in e
        for e in cells(("low_cost", "high_cost"), why, "ef" * 32)
    )


def test_a_scale_printed_once_covers_both_bounds():
    record = _range_pair(-2e9, -1.0, -3.0)
    low, high = record.claims
    for claim, raw, value in ((low, "£1", 1e9), (high, "3bn", 3e9)):
        claim.update(
            quote="It would cost £1–3bn a year",
            value_raw=raw,
            value=value,
            normalization="GBP bn x 1e9 -> GBP",
        )
        claim["conditions"]["sign_convention"] = "positive = cost to the Exchequer"
    assert errors_of(record) == []
    assert not any(r["over"] for r in cmp.evaluate(record, POLICY))
    low.update(value=1e6, normalization="GBP m x 1e6 -> GBP")
    assert any("prints its scale once (bn)" in e for e in errors_of(record))


def test_a_range_needs_both_bounds_and_is_judged_as_a_range():
    def lone(r):
        claim0(r).update(value_kind="range_low")
        claim0(r)["conditions"]["range_group"] = "g"

    assert any(
        "needs exactly one range_low and one range_high" in e for e in mutate(lone)
    )

    inside = _range_pair(-150.0, -100.0, -200.0)
    assert errors_of(inside) == []
    assert not any(r["over"] for r in cmp.evaluate(inside, POLICY))
    outside = _range_pair(-300.0, -100.0, -200.0)
    rows = cmp.evaluate(outside, POLICY)
    assert all(r["over"] for r in rows)
    assert rows[0]["group_gap"] == pytest.approx(300 / 200 - 1)

    magnitude = _range_pair(180.0, 100.0, 200.0)
    for row in [*magnitude.claims, *magnitude.analysis["pe_estimates"]]:
        row["metric"] = "benefit_cost"
    for claim in magnitude.claims:
        claim["conditions"]["change_direction"] = "unsigned"
    assert errors_of(magnitude) == []
    assert all(r["group_gap"] == 0 for r in cmp.evaluate(magnitude, POLICY))

    mixed = _range_pair(-150.0, -100.0, -200.0)
    mixed.claims[1]["conditions"]["sign_convention"] = (
        "positive = cost to the exchequer"
    )
    assert any("bounds use different orientations" in e for e in errors_of(mixed))


def test_an_issue_basis_is_a_github_issue():
    def f(r):
        r.annotations.append(
            {
                **note("x", ["ext_cost_fy2027"], "comparable", explains=True),
                "basis": [{"kind": "issue", "ref": "https://example.org/ticket/1"}],
            }
        )

    assert any("GitHub issue or pull URL" in e for e in mutate(f))


def test_a_price_base_is_part_of_a_figures_identity():
    def real(r):
        claim0(r)["conditions"]["prices"] = "real"

    assert any("prices 'real' differs" in e for e in mutate(real))
    # cash is the default on both sides
    assert mutate(lambda r: claim0(r)["conditions"].update(prices="cash")) == []
    assert any(
        "conditions.prices must be one of" in e
        for e in mutate(
            lambda r: claim0(r)["conditions"].update(prices="2025-26 prices")
        )
    )
    record = synthetic(-100.0, -105.0)
    record.analysis["pe_estimates"][0]["conditions"]["prices"] = "unstated"
    assert any("conditions.prices must be one of" in e for e in errors_of(record))

    record = synthetic(-100.0, -105.0)
    claim0(record)["conditions"].update(prices="real", price_base="2024-25")
    conditions = record.analysis["pe_estimates"][0]["conditions"]
    conditions.update(prices="real", price_base="2025-26")
    assert any("price_base '2024-25' differs" in e for e in errors_of(record))
    conditions["price_base"] = "2024-25"
    assert errors_of(record) == []
    del conditions["price_base"]
    assert any("real prices need conditions.price_base" in e for e in errors_of(record))
    for invalid in ("unknown", "2025-29"):
        conditions["price_base"] = claim0(record)["conditions"]["price_base"] = invalid
        assert any(
            "real prices need conditions.price_base" in e for e in errors_of(record)
        )
    conditions["price_base"] = claim0(record)["conditions"]["price_base"] = "2025"
    assert errors_of(record) == []


def test_an_unstated_basis_is_never_the_same_quantity():
    def unstated(r):
        claim0(r)["conditions"].update(
            basis="unstated", basis_note="the producer does not say"
        )

    errors = mutate(unstated)
    assert any("different quantity is not compared" in e for e in errors)
    record = synthetic(-100.0, -105.0)
    record.analysis["pe_estimates"][0]["conditions"]["basis"] = "unstated"
    assert any("conditions.basis must be one of" in e for e in errors_of(record))


def test_a_basis_may_be_a_file_in_this_repository():
    assert (
        cmp._check_basis(
            {"kind": "document", "ref": "docs/COMPARABLES.md#the-gap"}, "t"
        )
        == []
    )
    assert cmp._check_basis({"kind": "document", "ref": "docs"}, "t") != []
    assert cmp._check_basis({"kind": "document", "ref": "../../etc/passwd"}, "t") != []


def test_a_staged_claim_is_never_re_signed():
    assert cmp.check_value(
        {"value": 1, "value_raw": "1", "normalization": "as printed", "sign": -1}, "t"
    )


def test_an_estimate_may_be_re_signed_with_a_reason():
    row = {
        "value": -434e6,
        "value_raw": "0.434",
        "unit_concept": "gbp",
        "normalization": "GBP bn x 1e9 -> GBP",
        "sign": -1,
    }
    assert any("sign_basis" in e for e in cmp.check_value(row, "t", signed=True))
    row["sign_basis"] = "printed as a positive cost"
    assert cmp.check_value(row, "t", signed=True) == []
    row["sign"] = True
    assert any("integer 1 or -1" in e for e in cmp.check_value(row, "t", signed=True))


def test_duplicate_json_keys_fail(tmp_path):
    directory = tmp_path / "analysis-uk-dup"
    directory.mkdir()
    for name in cmp.FILES:
        (directory / name).write_text("[]" if name.endswith(".json") else "")
    (directory / "analysis.json").write_text('{"a": 1, "a": 2}')
    record = cmp.load_analysis(directory)
    assert any("duplicate key" in e for e in record.load_errors)


# --- the gap rule ----------------------------------------------------------------------

nonzero = st.floats(min_value=-1e12, max_value=1e12, allow_nan=False).filter(
    lambda x: abs(x) > 1e-3
)


@given(x=nonzero)
def test_gap_is_zero_for_equal_values(x):
    assert cmp.relative_gap(x, x, signs.SAME) == 0


@given(pe=nonzero, ext=nonzero, k=st.floats(min_value=1e-3, max_value=1e3))
def test_gap_is_invariant_to_rescaling_both_values(pe, ext, k):
    a = cmp.relative_gap(pe, ext, signs.SAME)
    b = cmp.relative_gap(pe * k, ext * k, signs.SAME)
    assert math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)


@given(pe=nonzero, ext=nonzero)
def test_opposite_convention_is_the_value_negated(pe, ext):
    assert cmp.relative_gap(pe, -ext, signs.OPPOSITE) == cmp.relative_gap(
        pe, ext, signs.SAME
    )


@given(pe=nonzero, ext=nonzero)
def test_magnitudes_ignore_sign(pe, ext):
    assert cmp.relative_gap(pe, ext, signs.MAGNITUDE) == cmp.relative_gap(
        abs(pe), abs(ext), signs.SAME
    )


@given(pe=nonzero, ext=nonzero, t=st.floats(0.001, 0.999))
def test_a_sign_disagreement_is_over_every_allowed_threshold(pe, ext, t):
    assume((pe > 0) != (ext > 0))
    assert cmp.sign_disagrees(pe, ext)
    assert cmp.over_threshold(cmp.relative_gap(pe, ext, signs.SAME), t)


@given(pe=nonzero, ext=nonzero, t1=st.floats(0.01, 0.99), t2=st.floats(0.01, 0.99))
def test_over_threshold_is_monotone_in_the_threshold(pe, ext, t1, t2):
    gap = cmp.relative_gap(pe, ext, signs.SAME)
    lo, hi = sorted((t1, t2))
    assert cmp.over_threshold(gap, hi) <= cmp.over_threshold(gap, lo)


def test_a_published_zero():
    assert cmp.relative_gap(0.0, 0.0, signs.SAME) == 0
    assert math.isinf(cmp.relative_gap(5.0, 0.0, signs.SAME))
    assert cmp.over_threshold(cmp.relative_gap(5.0, 0.0, signs.SAME), 0.99)


def test_no_rule_no_gap():
    assert cmp.relative_gap(1.0, 1.0, signs.UNKNOWN) is None
    assert not cmp.over_threshold(None, 0.25)


@pytest.mark.parametrize(
    "convention",
    [
        "positive = increase in borrowing; negative = cost to the Exchequer",
        "negative = cost to the Exchequer",
        "positive = yield forgone",
        "",
    ],
)
def test_ambiguous_conventions_do_not_orient(convention):
    claim = {
        "metric": "revenue_change",
        "conditions": {"sign_convention": convention},
        "source": "x",
    }
    assert cmp.orientation(claim, "UK")[0] == signs.UNKNOWN


@pytest.mark.parametrize(
    "metric, convention, relation",
    [
        (
            "benefit_cost_change",
            "positive = increase in federal revenue",
            signs.UNKNOWN,
        ),
        ("benefit_cost_change", "positive = increase in tax receipts", signs.UNKNOWN),
        ("benefit_cost_change", "positive = higher government expenditure", signs.SAME),
        ("revenue_change", "positive = higher government revenue", signs.SAME),
        ("revenue_change", "positive = increase in borrowing", signs.OPPOSITE),
        ("avg_tax_change_usd", "positive = increase in tax credits", signs.UNKNOWN),
        ("avg_tax_change_usd", "positive = tax increase", signs.SAME),
    ],
)
def test_conventions_orient_only_when_they_say_one_thing(metric, convention, relation):
    claim = {
        "metric": metric,
        "conditions": {"sign_convention": convention},
        "source": "x",
    }
    assert cmp.orientation(claim, "US")[0] == relation


def test_a_us_change_with_no_convention_does_not_orient():
    claim = {"metric": "revenue_change", "conditions": {}, "source": "cbo"}
    assert cmp.orientation(claim, "US")[0] == signs.UNKNOWN


def test_the_policy_keeps_the_threshold_below_one(tmp_path):
    for bad in (1, 1.5, 0, True):
        path = tmp_path / "policy.json"
        path.write_text(json.dumps(dict(POLICY, gap_threshold=bad)))
        with pytest.raises(ValueError, match="between 0 and 1"):
            cmp.load_policy(path)


@pytest.mark.parametrize("days", [0, 91, 7.5, True, "7"])
def test_the_policy_rejects_a_bad_window(tmp_path, days):
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(dict(POLICY, promotion_window_days=days)))
    with pytest.raises(ValueError, match="promotion_window_days"):
        cmp.load_policy(path)


# --- harvest rule 1 ------------------------------------------------------------------------

UNITS = {"m": "GBP m x 1e6 -> GBP", "bn": "GBP bn x 1e9 -> GBP", "": "as printed"}


@given(
    cents=st.integers(min_value=0, max_value=10**9),
    prefix=st.sampled_from(["", "£", "-", "−£", "minus £"]),
    unit=st.sampled_from(sorted(UNITS)),
)
def test_a_value_is_what_was_printed_times_its_scale(cents, prefix, unit):
    raw = f"{prefix}{cents / 100:,.2f}{unit}"
    row = {
        "value": printed.parse(raw).value * cmp.NORMALIZATIONS[UNITS[unit]][0],
        "value_raw": raw,
        "normalization": UNITS[unit],
        "unit_concept": "gbp",
    }
    assert cmp.check_value(row, "t") == []
    row["value"] = row["value"] * 1.01 + 1
    assert cmp.check_value(row, "t") != []


@pytest.mark.parametrize(
    "raw, normalization",
    [
        ("£800m", "GBP bn x 1e9 -> GBP"),
        ("2.1%", "GBP bn x 1e9 -> GBP"),
        ("£0.8bn", "as printed"),
    ],
)
def test_a_printed_scale_must_match_the_normalization(raw, normalization):
    value = printed.parse(raw).value * cmp.NORMALIZATIONS[normalization][0]
    errors = cmp.check_value(
        {"value": value, "value_raw": raw, "normalization": normalization}, "t"
    )
    assert any("states the scale" in e for e in errors)


def _figure(raw, normalization, unit):
    figure = printed.parse(raw)
    return {
        "value_raw": raw,
        "value": figure.value * cmp.NORMALIZATIONS[normalization][0],
        "normalization": normalization,
        "unit_concept": unit,
    }


@pytest.mark.parametrize(
    "raw, normalization, unit, wrong",
    [
        ("3.1ppts", "percent as printed", "percentage_points", "percent"),
        ("3.1%", "percent as printed", "percent", "gbp"),
        ("12%", "percent / 100 -> fraction", "share", "percent"),
        ("£434m", "millions x 1e6", "gbp", "usd"),
        ("US$434m", "millions x 1e6", "usd", "nzd"),
        ("$434m", "millions x 1e6", "nzd", "gbp"),
        ("£20", "as printed", "gbp_per_week", "usd_per_household"),
        ("€434m", "millions x 1e6", "eur", "gbp"),
    ],
)
def test_the_unit_is_one_the_print_can_have(raw, normalization, unit, wrong):
    assert cmp.check_value(_figure(raw, normalization, unit), "t") == []
    errors = cmp.check_value(_figure(raw, normalization, wrong), "t")
    assert any(f"unit_concept is {wrong!r}" in e for e in errors)


def test_another_countrys_dollar_is_not_a_us_dollar():
    for raw in ("C$434m", "A$434m", "CHF 434m"):
        assert cmp.check_value(_figure(raw, "millions x 1e6", "usd"), "t"), raw


# --- a stated reading -----------------------------------------------------------------

WHY = "The table prints costs in brackets, as its notes say."


def _printed_claim(quote, raw, value, normalization="GBP m x 1e6 -> GBP", **extra):
    """The synthetic claim restaged from a quote, against an estimate of -£434m."""
    record = synthetic(-434e6, -434e6)
    claim0(record).update(
        quote=quote, value_raw=raw, value=value, normalization=normalization, **extra
    )
    return record


def test_an_unclear_print_needs_a_stated_reading():
    quote, raw = "Net cost (£434m) a year", "(£434m)"
    record = _printed_claim(quote, raw, -434e6)
    assert any("say how it reads in `reading`" in e for e in errors_of(record))
    claim0(record)["reading"] = {"value": "-£434m", "reason": WHY}
    assert errors_of(record) == []
    assert cmp.evaluate(record, POLICY)[0]["gap"] == 0
    # the opposite reading is a different value, and a gap to explain
    claim0(record)["reading"]["value"] = "£434m"
    assert any("is not value_raw" in e for e in errors_of(record))
    claim0(record)["value"] = 434e6
    assert any(cmp.UNEXPLAINED in e for e in errors_of(record))


@pytest.mark.parametrize(
    "reading, diagnostic",
    [
        ({"value": "-£443m", "reason": WHY}, "may state only the sign, scale"),
        ({"value": "-£434m", "reason": "brackets"}, "reading must be"),
        ({"value": "-£434m"}, "reading must be"),
        ("-£434m", "reading must be"),
        ({"value": "(£434m)", "reason": WHY}, "brackets around it"),
    ],
)
def test_a_reading_is_plain_reasoned_and_keeps_the_number(reading, diagnostic):
    record = _printed_claim("Net cost (£434m)", "(£434m)", -434e6, reading=reading)
    assert any(diagnostic in e for e in errors_of(record)), errors_of(record)


@pytest.mark.parametrize(
    "quote, raw", [("Net cost -£434m", "-£434m"), ("Net cost -£434m", "£434m")]
)
def test_a_reading_cannot_restate_a_plain_print(quote, raw):
    value = 434e6 if raw[0] == "£" else -434e6
    record = _printed_claim(quote, raw, value, reading={"value": raw, "reason": WHY})
    assert any("quote" in e and "print" in e for e in errors_of(record))


@pytest.mark.parametrize(
    "quote, raw, reading, normalization, diagnostic",
    [
        # a part of a longer number is not the printed figure
        ("costs £1.434bn a year", ".434bn", "£0.434bn", "GBP bn", "does not print"),
        ("in E notation 4.34E+08", "4.34", "£434m", "GBP m", "does not print"),
        # what stands beside the number is the reading's too
        ("(£434m)", "£434", "-£434bn", "GBP bn", "prints the scale 'm' beside"),
        ("(US$434m)", "434m", "-434m", "GBP m", "unit_concept is 'gbp'"),
        ("It is £434m, or (£434m)", "£434m", "-£434m", "GBP m", "drop the reading"),
        ("is −£434m a year (£434m)", "£434m", "£434m", "GBP m", "with the other sign"),
    ],
)
def test_a_reading_never_overrides_what_is_printed(
    quote, raw, reading, normalization, diagnostic
):
    scale = {"m": 1e6, "n": 1e9}[normalization[-1]]
    name = {1e6: "GBP m x 1e6 -> GBP", 1e9: "GBP bn x 1e9 -> GBP"}[scale]
    value = printed.parse(reading).value * scale
    stated = {"value": reading, "reason": WHY}
    record = _printed_claim(quote, raw, value, name, reading=stated)
    errors = errors_of(record)
    assert any(diagnostic in e for e in errors), errors


@pytest.mark.parametrize(
    "quote, raw, value, normalization, diagnostic",
    [
        ("The yield is -£434m", "£434m", 434e6, "GBP m x 1e6 -> GBP", "does not print"),
        ("Cost -£434bn a year", "-£434", -434e6, "GBP m x 1e6 -> GBP", "not print"),
        ("Cost $434m a year", "434m", 434e6, "GBP m x 1e6 -> GBP", "unit_concept"),
        ("-434 million dollars", "-434 million", -434e6, "millions x 1e6", "unit_conc"),
        ("Yield, £ thousand | -434", "-434", -434e6, "GBP m x 1e6 -> GBP", "labels"),
        ("Yield (£ million) | -434", "-434", -434e9, "GBP bn x 1e9 -> GBP", "labels"),
        ("Yield ($m): -434", "-434", -434e6, "GBP m x 1e6 -> GBP", "source prints $"),
    ],
)
def test_the_quote_fixes_the_sign_scale_and_currency(
    quote, raw, value, normalization, diagnostic
):
    errors = errors_of(_printed_claim(quote, raw, value, normalization))
    assert any(diagnostic in e for e in errors), errors


@pytest.mark.parametrize(
    "quote, raw, normalization",
    [
        ("Yield, £ million | 2028 | -434", "-434", "GBP m x 1e6 -> GBP"),
        ("Yield | 2028 | -4.34E+08", "-4.34E+08", "as printed"),
        ("a cost of −£0.434bn", "-£0.434bn", "GBP bn x 1e9 -> GBP"),
        (
            "a cost of -£0.000434 trillion",
            "-£0.000434 trillion",
            "GBP tn x 1e12 -> GBP",
        ),
    ],
)
def test_an_honest_print_stages_as_it_stands(quote, raw, normalization):
    record = _printed_claim(quote, raw, -434e6, normalization)
    claim0(record)["value"] = (
        cmp.stated_figure(claim0(record)).value * (cmp.NORMALIZATIONS[normalization][0])
    )
    assert errors_of(record) == []


def test_a_range_of_percentage_points_prints_its_scale_once():
    record = _range_pair(1.5, 1.0, 2.0)
    record.analysis["pe_estimates"][0].update(
        metric="gdp_level_effect", unit_concept="percentage_points"
    )
    for claim, raw in zip(record.claims, ("1", "2 percentage points")):
        claim.update(
            metric="gdp_level_effect",
            unit_concept="percentage_points",
            normalization="percent as printed",
            value_raw=raw,
            quote="subtracting between 1 and 2 percentage points from growth",
        )
    for row in (*record.claims, *record.analysis["pe_estimates"]):
        row["conditions"]["sign_convention"] = "positive = increase in GDP"
    assert errors_of(record) == []
    record.claims[0]["normalization"] = "as printed"
    assert any(
        "prints its scale once (pp)" in e and "'percent as printed'" in e
        for e in errors_of(record)
    )


def test_a_figure_in_words_takes_a_reading():
    record = synthetic(480_000.0, 500_000.0)
    for row in (claim0(record), record.analysis["pe_estimates"][0]):
        row.update(metric="poverty_count_change", unit_concept="persons")
    record.analysis["pe_estimates"][0].update(value_raw="480000.0")
    record.analysis["pe_estimates"][0]["conditions"]["sign_convention"] = (
        "positive = increase in poverty"
    )
    claim0(record)["conditions"]["sign_convention"] = "positive = increase in poverty"
    claim0(record).update(
        value_raw="half a million",
        quote="pushes half a million children into poverty",
        normalization="millions x 1e6",
    )
    assert any("say how it reads in `reading`" in e for e in errors_of(record))
    claim0(record)["reading"] = {"value": "0.5 million", "reason": WHY}
    assert errors_of(record) == []
    claim0(record).update(value=600_000.0)
    claim0(record)["reading"]["value"] = "0.6 million"
    assert any("may state only the sign, scale" in e for e in errors_of(record))


def test_window_totals_for_one_window_are_compared():
    record = _cumulative_record()
    claim, estimate = claim0(record), record.analysis["pe_estimates"][0]
    claim["conditions"]["program"] = estimate["conditions"]["program"]
    assert any("it is the same quantity as" in e for e in errors_of(record))
    claim.pop("nearest_estimate")
    claim.pop("pe_missing")
    claim["compare_to"] = {"pe_estimate": estimate["key"]}
    record.annotations.clear()
    assert errors_of(record) == []
    estimate.update(value=-300.0, value_raw="300.0")
    assert any(cmp.UNEXPLAINED in e for e in errors_of(record))


def test_a_magnitude_is_not_negative():
    record = synthetic(-100.0, -105.0)
    for row in (claim0(record), record.analysis["pe_estimates"][0]):
        row["metric"] = "benefit_cost"
    claim0(record)["conditions"]["change_direction"] = "unsigned"
    assert any("an unsigned magnitude is not negative" in e for e in errors_of(record))


@pytest.mark.parametrize(
    "change, listed",
    [
        # nothing that a rule can check is wrong with these, so the reviewer sees them
        (
            lambda r: claim0(r).update(quote="up to -105.0 a month"),
            "Check point against",
        ),
        (
            lambda r: claim0(r)["compare_to"].update(reason="It is the headline."),
            "Counterpart choice. It is the headline.",
        ),
        (
            lambda r: claim0(r)["conditions"].update(geography="Wales"),
            "The places differ.",
        ),
        (
            lambda r: (
                claim0(r).pop("compare_to"),
                claim0(r).update(
                    nearest_estimate="pe_cost_fy2027", pe_missing="Another concept."
                ),
                claim0(r)["conditions"].update(statistic="median"),
                r.annotations.append(
                    note("median", ["ext_cost_fy2027"], "concept_mismatch")
                ),
            ),
            "nearby estimate is uncompared",
        ),
    ],
)
def test_sheet_marks_trusted_statements(change, listed):
    record = synthetic(-100.0, -105.0)
    assert cmp.review_sheet(record, POLICY)[0]["marks"] == []
    change(record)
    assert errors_of(record) == []
    stated = cmp.review_sheet(record, POLICY)[0]["marks"]
    assert any(listed in line for line in stated), stated


def test_check_lists_a_range_reason_and_a_rival_one_label_away():
    record = _range_pair(-150.0, -100.0, -200.0)
    for claim in record.claims:
        claim["quote"] = "2028 -100.0 -200.0"
    claim0(record)["range_reason"] = "The table gives a low and a high scenario."
    assert errors_of(record) == []
    entry = cmp.review_sheet(record, POLICY)[0]
    assert "«-100.0»" in entry["printed"]
    assert any("The table gives a low" in s for s in entry["marks"])

    record = synthetic(-100.0, -105.0)
    rival = copy.deepcopy(record.analysis["pe_estimates"][0])
    rival.update(key="pe_cost_other", value=-300.0, value_raw="300.0")
    rival["provenance"]["field"] = "other"
    rival["conditions"]["program"] = "other_programme"
    record.analysis["pe_estimates"].append(rival)
    assert errors_of(record) == []
    entry = cmp.review_sheet(record, POLICY)[0]
    assert entry["also"] == (
        "over the threshold: 1 apart only in program (pe_cost_other)"
    )
    assert entry["marks"] == []  # shown, and no reason to doubt this claim
    rival.update(value=-101.0, value_raw="101.0")
    assert cmp.review_sheet(record, POLICY)[0]["also"] is None


def test_check_lists_every_other_statement():
    def listed(record):
        assert errors_of(record) == []
        entry = cmp.review_sheet(record, POLICY)[0]
        return _entry_text(entry)

    chart = {"value_kind": "approx_chart_reading", "note": "Read by eye off gridlines."}
    record = _printed_claim("Net effect by year", "-434", -434e6, **chart)
    claim0(record)["publication"]["locator"] = "Figure 2"
    assert "'-434' read off Figure 2" in listed(record)
    assert "Net effect by year" in listed(record)
    assert "Read by eye off gridlines." in listed(record)

    record = synthetic(5.0, 5.0)
    estimate = record.analysis["pe_estimates"][0]
    for row, text in ((claim0(record), "shortfall"), (estimate, "headroom")):
        row["metric"] = "fiscal_headroom"
        row["conditions"]["sign_convention"] = f"positive = {text}"
    assert all(
        word in listed(record)
        for word in (
            "positive = shortfall",
            "positive = headroom",
            "conventions differ",
        )
    )

    record = synthetic(-100.0, -105.0)
    record.analysis["worlds"]["other"] = {
        "policy": "uk_other",
        "description": "Said to be another reform",
    }
    claim0(record)["world"] = "other"
    claim0(record)["compare_to"]["across_worlds"] = {
        "reason": "The two reforms move the same tax by the same amount.",
        "basis": note("x", [], "comparable")["basis"],
    }
    assert "Different policy worlds. The two reforms" in listed(record)

    # set beside one estimate while another is closer
    record = synthetic(-100.0, -105.0)
    far = copy.deepcopy(record.analysis["pe_estimates"][0])
    far.update(key="pe_cost_far", value=-90.0, value_raw="90.0")
    far["provenance"]["field"] = "far"
    far["conditions"]["program"] = "far_programme"
    record.analysis["pe_estimates"].append(far)
    claim0(record).update(
        compare_to=None, nearest_estimate="pe_cost_far", pe_missing="Another basis."
    )
    claim0(record)["conditions"]["basis"] = "post_behavioural"
    record.annotations.append(note("b", ["ext_cost_fy2027"], "concept_mismatch"))
    assert all(
        word in listed(record)
        for word in (
            "Named pe_cost_far",
            "Closest pe_cost_fy2027",
            "basis post_behavioural vs static",
            "Another basis.",
        )
    )

    record = synthetic(-100.0, -105.0)
    claim0(record).update(
        value_kind="lower_bound",
        compare_to=None,
        nearest_estimate="pe_cost_fy2027",
        pe_missing="A one-sided figure.",
    )
    record.annotations.append(note("b", ["ext_cost_fy2027"], "concept_mismatch"))
    assert "Check lower_bound without a printed qualifier" in listed(record)
    assert "Cost «-105.0»" in listed(record)
    claim0(record)["quote"] = "at least -105.0"
    assert "without a printed qualifier" not in listed(record)


def test_check_lists_a_reused_cell():
    record = childcare()
    claim = next(c for c in record.claims if c["key"] == CENTAX)
    claim["shared_value_reason"] = "The table gives one cost for both."
    entry = next(e for e in cmp.review_sheet(record, POLICY) if e["key"] == CENTAX)
    assert any("Reused figure. The table gives" in s for s in entry["marks"])


def test_a_rival_differs_in_one_label_from_a_claim_within_the_threshold():
    def rivals(pe, field, value):
        record = synthetic(pe, -105.0, annotate=True)
        rival = copy.deepcopy(record.analysis["pe_estimates"][0])
        rival.update(key="pe_rival", value=-300.0, value_raw="300.0")
        rival["provenance"]["field"] = "rival"
        if field == "metric":
            rival["metric"] = value
            rival["conditions"]["sign_convention"] = "positive = increase in spending"
        else:
            rival["conditions"][field] = value
        record.analysis["pe_estimates"].append(rival)
        return cmp.review_sheet(record, POLICY)[0]["also"]

    assert rivals(-100.0, "program", "other_programme")
    assert rivals(-100.0, "metric", "benefit_cost_change")
    # a gap the record already explains needs no second line
    assert not rivals(-200.0, "program", "other_programme")


@pytest.mark.parametrize(
    "change",
    [
        lambda c: c["conditions"].update(geography="Wales"),
        lambda c: c.update(source="obr", found_by="obr"),
    ],
)
def test_the_bounds_of_a_range_measure_one_thing(change):
    record = _range_pair(-150.0, -100.0, -200.0)
    change(record.claims[1])
    assert any("bounds measure different things" in e for e in errors_of(record))


def test_the_bounds_of_a_range_name_one_estimate_and_need_one_reason():
    record = _range_pair(-150.0, -100.0, -200.0)
    other = copy.deepcopy(record.analysis["pe_estimates"][0])
    other.update(key="pe_cost_other", value=-160.0, value_raw="160.0")
    other["provenance"]["field"] = "other"
    other["conditions"]["scenario"] = "other"
    record.analysis["pe_estimates"].append(other)
    claim0(record)["compare_to"]["reason"] = "It is the headline estimate."
    assert errors_of(record) == []
    record.claims[1]["compare_to"] = {"pe_estimate": "pe_cost_other"}
    assert any("bounds measure different things" in e for e in errors_of(record))


def test_a_place_the_claim_does_not_name_changes_nothing():
    # the claim names no place, so the estimate for the UK is its counterpart
    record = synthetic(-100.0, -200.0)
    claim0(record).update(
        compare_to=None,
        nearest_estimate="pe_cost_fy2027",
        pe_missing="Said to be for another place.",
    )
    record.annotations.append(note("p", ["ext_cost_fy2027"], "concept_mismatch"))
    record.analysis["pe_estimates"][0]["conditions"]["geography"] = "UK"
    assert any("it is the same quantity as" in e for e in errors_of(record))
    # and an estimate for one place does not set another place's aside
    record = synthetic(-200.0, -200.0)
    record.analysis["pe_estimates"][0]["conditions"]["geography"] = "England"
    far = copy.deepcopy(record.analysis["pe_estimates"][0])
    far.update(key="pe_cost_uk", value=-900.0, value_raw="900.0")
    far["provenance"]["field"] = "uk"
    far["conditions"]["geography"] = "UK"
    record.analysis["pe_estimates"].append(far)
    assert any("but not of pe_cost_uk" in e for e in errors_of(record))


@pytest.mark.parametrize(
    "field, value",
    [
        ("statistic", "median"),
        ("income_concept", "ahc"),
        ("equivalisation", "none"),
        ("poverty_measure", "absolute"),
        ("poverty_line", "50_percent_median"),
        ("poverty_line_anchor", "2010-11"),
        ("population", "pensioners"),
        ("subgroup", "children"),
        ("basis", "post_behavioural"),
        ("program", "another_programme"),
        ("prices", "real"),
    ],
)
def test_each_condition_is_part_of_a_figures_identity(field, value):
    record = synthetic(-100.0, -105.0)
    assert errors_of(record) == []
    claim0(record)["conditions"][field] = value
    if field == "prices":
        claim0(record)["conditions"]["price_base"] = "2024-25"
    assert any(
        e.split("ext_cost_fy2027: ")[1].startswith(f"{field} {value!r} differs from")
        for e in errors_of(record)
    )


def test_dating_or_pricing_a_figure_otherwise_is_one_difference():
    record = synthetic(-100.0, -105.0)
    claim, estimate = claim0(record), record.analysis["pe_estimates"][0]
    claim.update(period=2029, time_basis="cumulative")
    claim["conditions"].update(window="2027-2029", window_kind="total")
    assert cmp._differences(claim, estimate) == {"period"}
    claim = claim0(synthetic(-100.0, -105.0))
    claim["conditions"].update(prices="real", price_base="2024-25")
    assert cmp._differences(claim, estimate) == {"prices"}


def test_a_programme_spelled_with_hyphens_is_the_same_programme():
    record = synthetic(-100.0, -105.0)
    record.analysis["pe_estimates"][0]["conditions"]["program"] = "child_benefit"
    claim0(record)["conditions"]["program"] = "child-benefit"
    assert errors_of(record) == []


def test_a_percentage_normalisation_gives_a_percentage():
    for unit, fits in (
        ("percent", True),
        ("percent_of_real_gdp", True),
        ("gbp", False),
    ):
        row = _figure("0.434", "fraction x 100 -> percent", unit)
        assert (cmp.check_value(row, "t") == []) is fits, unit


def test_a_reading_has_a_value_and_a_reason_only():
    record = _printed_claim("Net cost (£434m)", "(£434m)", -434e6, "GBP m x 1e6 -> GBP")
    claim0(record)["reading"] = {
        "value": "-£434m",
        "reason": "Brackets mark a negative in this table.",
    }
    assert errors_of(record) == []
    claim0(record)["reading"]["note"] = "A third key."
    assert any("reading must be" in e for e in errors_of(record))


@pytest.mark.parametrize(
    "pe, external, relation, gap, over",
    [
        # a published figure of the other sign is over at any threshold
        (-100, [100], signs.SAME, -2.0, True),
        (100, [100], signs.OPPOSITE, -2.0, True),
        (-100, [50, 100], signs.SAME, -3.0, True),
        # an unsigned range that spans zero starts at zero
        (5, [-10, 30], signs.MAGNITUDE, 0.0, False),
        (-20, [10, 30], signs.MAGNITUDE, 0.0, False),
        # the nearer bound is zero: any distance from it is unbounded
        (-5, [0, 10], signs.SAME, math.inf, True),
        (110, [50, 100], signs.SAME, 0.1, False),
        (45, [50, 100], signs.SAME, -0.1, False),
    ],
)
def test_the_gap_to_a_point_or_a_range(pe, external, relation, gap, over):
    got, is_over = cmp._gap(pe, external, relation, 9.0)
    assert got == pytest.approx(gap) and is_over is over


@pytest.mark.parametrize(
    "argv",
    [
        ["report", "analysis-uk-childcare-100k-threshold", "--since", "yesterday"],
        ["fresh", "analysis-uk-childcare-100k-threshold", "--on", "2026-13-01"],
        ["due", "--apps", "a", "--posts", "b", "--today", "21/10/2026"],
        ["scaffold", "--country", "uk", "--slug", "a", "--today", "today"],
        ["record", "a", "--search-date", "2026-02-30"],
    ],
)
def test_a_date_argument_is_a_real_date(argv, capsys):
    with pytest.raises(SystemExit) as stopped:
        cmp._main(argv)
    assert (
        stopped.value.code == 2 and "not a real YYYY-MM-DD" in capsys.readouterr().err
    )


def test_a_reason_for_the_counterpart_is_a_sentence():
    record = synthetic(-100.0, -105.0)
    other = copy.deepcopy(record.analysis["pe_estimates"][0])
    other.update(key="pe_cost_other", value=-900.0, value_raw="900.0")
    other["provenance"]["field"] = "other"
    record.analysis["pe_estimates"].append(other)
    claim0(record)["compare_to"]["reason"] = "It fits."
    assert errors_of(record) != []
    claim0(record)["compare_to"]["reason"] = "Both are the central scenario."
    assert errors_of(record) == []


def test_either_bounds_quote_can_print_the_range():
    record = _range_pair(-150.0, -100.0, -200.0)
    claim0(record)["quote"] = f"Low: {claim0(record)['value_raw']}"
    assert errors_of(record) == []
    record.claims[1]["quote"] = f"High: {record.claims[1]['value_raw']}"
    assert any("as one range" in e for e in errors_of(record))


def test_a_claim_with_a_proposed_metric_is_still_near():
    record = synthetic(-100.0, -105.0)
    claim, estimate = claim0(record), record.analysis["pe_estimates"][0]
    claim["conditions"]["basis"] = "post_behavioural"
    assert cmp._near({**claim, "metric": None}, estimate)
    assert not cmp._near({**claim, "metric": "poverty_rate"}, estimate)


def test_a_reused_cell_is_one_cell_however_it_is_spaced():
    record = synthetic(-100.0, -105.0)
    again = copy.deepcopy(claim0(record))
    again.update(
        key="ext_again_fy2027", quote=claim0(record)["quote"].replace(" ", "\u00a0")
    )
    record.claims.append(again)
    for p in _search(record):
        if p["producer"] == "ifs":
            p["claims"].append(again["key"])
    assert any("reuse the same printed value" in e for e in errors_of(record))


def test_a_reading_needs_a_print_that_is_unclear():
    record = _printed_claim("Cost £434bn", "£434", 434e6, "GBP m x 1e6 -> GBP")
    claim0(record)["reading"] = {"value": "£434m", "reason": "It is in millions."}
    assert any("as a whole number, sign and scale" in e for e in errors_of(record))


def test_engine_metadata_is_pinned_to_a_commit():
    record = synthetic(-100.0, -200.0, annotate=True)
    basis = record.annotations[0]["basis"]
    repo = "https://github.com/PolicyEngine/policyengine-uk/blob/"
    basis.append({"kind": "engine_metadata", "ref": f"{repo}{COMMIT}/a.py"})
    assert errors_of(record) == []
    basis[-1]["ref"] = f"{repo}main/a.py"
    assert any("a file pinned to a commit" in e for e in errors_of(record))


def test_a_comparison_across_worlds_gives_a_reason_and_a_basis():
    record = synthetic(-100.0, -105.0)
    record.analysis["worlds"]["other"] = {
        "policy": "uk_other",
        "description": "Said to be another reform",
    }
    claim0(record)["world"] = "other"
    across = {
        "reason": "The two reforms move the same tax by the same amount.",
        "basis": note("x", [], "comparable")["basis"],
    }
    claim0(record)["compare_to"]["across_worlds"] = across
    assert errors_of(record) == []
    for bad in ({"reason": "Alike."}, {"basis": []}):
        claim0(record)["compare_to"]["across_worlds"] = {**across, **bad}
        assert errors_of(record) != [], bad


def test_a_pending_gap_has_an_issue_and_no_explanation():
    issue = "https://github.com/PolicyEngine/test/issues/9"

    def pending(**extra):
        record = synthetic(-100.0, -200.0)
        keys = ["ext_cost_fy2027"]
        record.annotations.append(note("p", keys, "pending", **extra))
        return " | ".join(errors_of(record))

    # one found before publication is explained before the analysis is listed
    assert "not left pending" in pending(tracking_issue=issue)
    assert "tracking_issue" not in pending(tracking_issue=issue)
    assert "pending needs the tracking_issue" in pending()
    assert "pending needs the tracking_issue" in pending(tracking_issue="soon")
    assert "does not explain the gap yet" in pending(
        tracking_issue=issue, explains=True
    )


def test_a_claim_has_one_annotation():
    record = synthetic(-100.0, -200.0, annotate=True)
    record.annotations.append({**record.annotations[0], "id": "again"})
    assert any("already has a status from" in e for e in errors_of(record))


def test_a_results_file_has_a_real_digest():
    blank = "0" * 64
    record = synthetic(-100.0, -105.0)
    record.analysis["pe_estimates"][0]["provenance"]["sha256"] = blank
    assert any("pe_cost_fy2027" in e and "degenerate" in e for e in errors_of(record))
    record = synthetic(-100.0, -105.0)
    pin = record.search_log["searches"][0]["results_pins"][0]
    record.search_log["searches"][0]["results_pins"] = [
        f"{pin.rsplit(':', 1)[0]}:{blank}"
    ]
    assert any("degenerate SHA-256 in results_pins" in e for e in errors_of(record))


def test_a_source_is_cited_at_one_real_address():
    record = synthetic(-100.0, -105.0)
    claim0(record)["publication"]["url"] = "https://ifs.org.uk/another.pdf"
    assert any("differs from its manifest line" in e for e in errors_of(record))
    record = synthetic(-100.0, -105.0)
    record.manifest[0]["url"] = "https://example.com/report.pdf"
    claim0(record)["publication"]["url"] = record.manifest[0]["url"]
    assert any("manifest" in e and "reserved host" in e for e in errors_of(record))
    record = synthetic(-100.0, -105.0)
    _search(record)[0]["checked"] = ["https://example.com/list"]
    assert any("checked URL has a reserved host" in e for e in errors_of(record))


def test_a_label_holds_only_a_bare_money_figure():
    # a count beside a price label, and a figure with its own scale
    assert (
        cmp._check_labels(
            {"unit_concept": "persons", "quote": "Price band (£m) | 434"},
            printed.Figure(434.0, None, None),
            "t",
        )
        == []
    )
    record = _printed_claim("Yield, £ billion | -£434m", "-£434m", -434e6)
    assert errors_of(record) == []


@pytest.mark.parametrize("field", ["conditions", "publication"])
def test_a_malformed_claim_is_an_error_not_a_crash(field):
    record = synthetic(-100.0, -105.0)
    claim0(record)[field] = "text"
    assert any("must be objects" in e for e in errors_of(record))


def test_wrong_vocabulary_names_the_right_words():
    record = synthetic(-100.0, -105.0)
    claim0(record).update(metric="revenue_changes", time_basis="FY")
    errors = " ".join(errors_of(record))
    assert "closest: revenue_change" in errors
    assert "is not one of" in errors and "fiscal_year" in errors


def test_an_estimate_has_no_reading():
    record = synthetic(-100.0, -105.0)
    record.analysis["pe_estimates"][0]["reading"] = {"value": "100.0", "reason": WHY}
    assert any("a results file prints plain numbers" in e for e in errors_of(record))


def test_check_lists_the_readings(capsys, monkeypatch):
    record = _printed_claim(
        "Net cost (£434m)",
        "(£434m)",
        -434e6,
        reading={"value": "-£434m", "reason": WHY},
    )
    monkeypatch.setattr(cmp, "load_analysis", lambda directory: record)
    assert cmp._main(["check", "analysis-uk-test-analysis"]) == 0
    out = capsys.readouterr().out
    assert f"'(£434m)' read as '-£434m'. {WHY}" in out
    assert "Net cost «(£434m)»" in out


def test_a_chart_reading_keeps_the_printed_sign():
    chart = {"value_kind": "approx_chart_reading", "note": "Read by eye off gridlines."}
    honest = _printed_claim("Net effect: -434", "-434", -434e6, **chart)
    claim0(honest)["publication"]["locator"] = "Figure 2"
    assert errors_of(honest) == []
    flipped = _printed_claim("Net effect: -434", "434", 434e6, **chart)
    claim0(flipped)["publication"]["locator"] = "Figure 2"
    claim0(flipped)["conditions"]["sign_convention"] = (
        "positive = cost to the Exchequer"
    )
    assert any("with the other sign" in e for e in errors_of(flipped))
    # an unclear print beside it is not read as the other sign
    claim0(flipped)["quote"] = "Net effect: -434 (434)"
    assert not any("with the other sign" in e for e in errors_of(flipped))
    # one place that prints it as staged is enough
    claim0(flipped)["quote"] = "Net effect: -434 (a cost of 434)"
    assert not any("with the other sign" in e for e in errors_of(flipped))
    # the same check when the staged form carries the sign or scale itself
    for raw, value, quote in (
        ("-£434m", -434e6, "Figure 4: static yield £434m"),
        ("-£434m", -434e6, "Figure 4: static cost -£434bn"),
    ):
        wrong = _printed_claim(quote, raw, value, **chart)
        claim0(wrong)["publication"]["locator"] = "Figure 4"
        assert any("other sign or another scale" in e for e in errors_of(wrong)), quote


@pytest.mark.parametrize(
    "locator, fine",
    [("Exhibit 3", True), ("Charts 1-2", True), ("Table 3", False), ("p. 4", False)],
)
def test_a_chart_reading_names_its_chart(locator, fine):
    chart = {"value_kind": "approx_chart_reading", "note": "Read by eye off gridlines."}
    record = _printed_claim("Net effect by year", "-434", -434e6, **chart)
    claim0(record)["publication"]["locator"] = locator
    assert (errors_of(record) == []) is fine


# --- what the identity rule cannot be talked out of -----------------------------------


def test_relabelling_the_world_does_not_hide_a_comparison():
    """The gap this gate was built for: set aside under another world, a claim
    still sits beside the estimate it differs from."""
    record = synthetic(-434.0, -800.0)
    record.analysis["worlds"]["other"] = {
        "policy": "uk_other",
        "description": "Said to be another reform",
    }
    claim0(record).update(world="other", compare_to=None, pe_missing="Another reform.")
    claim0(record)["conditions"]["basis"] = "unstated"
    assert any("name the nearest in nearest_estimate" in e for e in errors_of(record))


@pytest.mark.parametrize(
    "field, value",
    [
        ("statistic", "median"),
        ("income_concept", "after_housing_costs"),
        ("poverty_measure", "relative"),
        ("population", "children"),
        ("subgroup", "age_65_plus"),
    ],
)
def test_a_different_statistic_is_not_compared(field, value):
    record = synthetic(-100.0, -105.0)
    claim0(record)["conditions"][field] = value
    assert any(f"{field} {value!r} differs from" in e for e in errors_of(record))
    record.analysis["pe_estimates"][0]["conditions"][field] = value
    assert errors_of(record) == []


def test_a_mean_and_an_unstated_statistic_are_the_same():
    record = synthetic(-100.0, -105.0)
    claim0(record)["conditions"]["statistic"] = "mean"
    assert errors_of(record) == []


@pytest.mark.parametrize("window", ["2027-28", "FY2027-28", "2027–28"])
def test_a_window_is_more_than_one_financial_year(window):
    record = synthetic(-100.0, -105.0)
    for row in (claim0(record), record.analysis["pe_estimates"][0]):
        row["conditions"].pop("fy")
        row["conditions"].update(window=window, window_kind="annual_average")
    assert any("is one financial year" in e for e in errors_of(record))
    for row in (claim0(record), record.analysis["pe_estimates"][0]):
        row["conditions"]["window"] = "FY2026-2028"
    assert errors_of(record) == []


def test_the_closest_of_several_estimates_needs_a_reason():
    record = synthetic(-100.0, -100.0)
    far = copy.deepcopy(record.analysis["pe_estimates"][0])
    far.update(key="pe_cost_variant", value=-300.0, value_raw="300.0")
    far["provenance"]["field"] = "variant"
    far["conditions"]["scenario"] = "variant"
    record.analysis["pe_estimates"].append(far)
    assert any("but not of pe_cost_variant" in e for e in errors_of(record))
    claim0(record)["compare_to"]["reason"] = "The report scores the central scenario."
    assert errors_of(record) == []
    # compared with the far one, the gap itself is what needs explaining
    claim0(record)["compare_to"] = {"pe_estimate": "pe_cost_variant"}
    assert any(cmp.UNEXPLAINED in e for e in errors_of(record))


def test_an_estimate_for_another_place_is_no_rival():
    record = synthetic(-100.0, -100.0)
    far = copy.deepcopy(record.analysis["pe_estimates"][0])
    far.update(key="pe_cost_gb", value=-300.0, value_raw="300.0")
    far["provenance"]["field"] = "gb"
    far["conditions"]["geography"] = "GB"
    record.analysis["pe_estimates"].append(far)
    assert errors_of(record) == []
    claim0(record)["conditions"]["geography"] = "UK"
    record.analysis["pe_estimates"][0]["conditions"]["geography"] = "UK"
    assert errors_of(record) == []


def test_an_estimate_that_names_no_place_stays_a_rival():
    """A place on one variant set the headline aside, and hid the gap from it."""
    record = synthetic(-100.0, -200.0)
    variant = copy.deepcopy(record.analysis["pe_estimates"][0])
    variant.update(key="pe_cost_variant", value=-190.0, value_raw="190.0")
    variant["provenance"]["field"] = "variant"
    variant["conditions"]["geography"] = "England"
    record.analysis["pe_estimates"].append(variant)
    claim0(record)["conditions"]["geography"] = "England"
    claim0(record)["compare_to"] = {"pe_estimate": "pe_cost_variant"}
    assert any(
        "but not of pe_cost_fy2027" in e and "conditions.geography" in e
        for e in errors_of(record)
    )


def test_a_claim_for_one_nation_sits_beside_the_wider_estimate():
    record = synthetic(-100.0, -5.0)
    claim = claim0(record)
    claim["conditions"]["geography"] = "Wales"
    claim.update(
        compare_to=None,
        nearest_estimate="pe_cost_fy2027",
        pe_missing="PolicyEngine publishes no estimate for Wales.",
    )
    assert errors_of(record)  # the difference still needs its cited note
    record.annotations.append(note("place", [claim["key"]], "concept_mismatch"))
    assert errors_of(record) == []
    for place in (None, "UK"):
        record.analysis["pe_estimates"][0]["conditions"]["geography"] = "UK"
        claim["conditions"]["geography"] = place or "UK"
        assert any("it is the same quantity as" in e for e in errors_of(record))


# --- sign conventions -----------------------------------------------------------------


@pytest.mark.parametrize("family", sorted(cmp.CONVENTIONS))
def test_every_accepted_wording_is_one_the_feeds_read_the_same_way(family):
    metrics = [m for m, f in signs.ORIENTATION.items() if f == family]
    assert metrics
    for metric, (relation, wordings), country in product(
        metrics, cmp.CONVENTIONS[family].items(), ("UK", "US")
    ):
        for wording in wordings:
            for text in (
                f"positive = {wording}",
                f"positive = {wording} (Table 4.2)".replace("…", "real annual"),
                f"Positive = {wording}; negative = the reverse",
            ):
                claim = {
                    "metric": metric,
                    "conditions": {"sign_convention": text.replace("… ", "")},
                    "source": "x",
                }
                read = cmp.orientation(claim, country)
                assert read[0] == relation, (metric, text, read)


def test_no_family_accepts_a_wording_in_both_directions():
    assert set(cmp.CONVENTIONS) == set(signs.ORIENTATION.values())
    for directions in cmp.CONVENTIONS.values():
        assert not set(directions[signs.SAME]) & set(directions[signs.OPPOSITE])


@pytest.mark.parametrize(
    "metric, convention",
    [
        ("revenue_change", "positive = cost reduction"),
        ("revenue_change", "positive = yield forgone"),
        ("revenue_change", "positive = yield shortfall"),
        ("revenue_change", "positive = lower yield to the Exchequer"),
        ("revenue_change", "positive = cost to the Exchequer (sign reversed)"),
        ("revenue_change", "positive = yield; negative = reduction in borrowing"),
        ("revenue_change", "negative = cost to the Exchequer"),
        ("revenue_change", "cost to the Exchequer"),
        ("benefit_cost_change", "positive = increase in savings on spending"),
        ("benefit_cost_change", "positive = increase in offset to spending"),
        ("poverty_count_change", "positive = more people taken out of poverty"),
        ("poverty_count_change", "positive = increase in the number leaving poverty"),
        ("avg_tax_change_usd", "positive = increase in tax relief"),
        ("avg_tax_change_usd", "positive = increase in tax credits"),
        # truthful phrases that mean the reverse of the listed one inside them
        ("avg_tax_change_usd", "positive = increase in income after tax"),
        (
            "energy_bill_change",
            "positive = increase in the payment towards energy bills",
        ),
        ("benefit_cost_change", "positive = increase in families' childcare costs"),
        # a note that names someone else or says the reverse
        ("revenue_change", "positive = cost (to households)"),
        ("revenue_change", "positive = cost, to taxpayers"),
        ("benefit_cost_change", "positive = saving (to families)"),
        ("revenue_change", "positive = yield (cost)"),
        ("revenue_change", "positive = yield (net cost)"),
        ("revenue_change", "positive = yield (loss)"),
        ("revenue_change", "positive = yield: a loss"),
        ("revenue_change", "positive = yield (lost receipts)"),
        ("revenue_change", "positive = yield (negated)"),
        ("revenue_change", "positive = yield (increase in borrowing)"),
        ("revenue_change", "positive = yield (cost to the Exchequer)"),
        ("primary_deficit_change", "positive = cost (yield)"),
        (
            "poverty_rate_change",
            "positive = increase in poverty (reduction in poverty)",
        ),
        # both legs the same way, whatever joins them
        ("revenue_change", "positive = yield, negative = gain to the Exchequer"),
        ("revenue_change", "positive = yield; and negative = higher receipts."),
        ("revenue_change", "positive = yield (negative = yield)"),
        ("revenue_change", "positive = yield; negative = something else"),
        ("revenue_change", 5),
        ("revenue_change", ["positive = yield"]),
    ],
)
def test_a_wording_off_the_list_does_not_orient(metric, convention):
    claim = {
        "metric": metric,
        "conditions": {"sign_convention": convention},
        "source": "x",
    }
    assert metric in signs.ORIENTATION
    assert cmp.orientation(claim, "UK")[0] == signs.UNKNOWN


@pytest.mark.parametrize(
    "convention, relation",
    [
        # the wording of the scorecard's own HM Treasury harvests
        (
            "positive = yield to the Exchequer (reduces borrowing); "
            "negative = cost to the Exchequer",
            signs.SAME,
        ),
        (
            "positive = reduction in borrowing; negative = increase in borrowing",
            signs.SAME,
        ),
        (
            "positive = yield (Table 4.2 notes: 'negative = cost to the Exchequer')",
            signs.SAME,
        ),
        ("positive = cost to the Exchequer, as Table 1 prints it", signs.OPPOSITE),
        ("positive = cost to the Exchequer; negative = the reverse", signs.OPPOSITE),
        ("positive\u00a0= yield  to the Exchequer.", signs.SAME),
        ("Positive= yield, negative= cost.", signs.SAME),
        ("positive = increase in the deficit", signs.OPPOSITE),
    ],
)
def test_a_convention_may_state_both_legs_or_carry_a_note(convention, relation):
    claim = {
        "metric": "revenue_change",
        "conditions": {"sign_convention": convention},
        "source": "x",
    }
    assert cmp.orientation(claim, "UK")[0] == relation


def test_an_annotation_never_orients_an_analysis_claim():
    """The feeds read "PE's own orientation" in a lane's note as a direction."""
    row = {
        "metric": "revenue_change",
        "country": "UK",
        "source": "x",
        "conditions": {"sign_convention": "positive = cost to the Exchequer"},
        "latest": {"annotations": ["The reverse of PE's own orientation."]},
    }
    assert signs.classify(row)[0] == signs.SAME
    row["conditions"]["analysis"] = "uk/test-analysis"
    assert signs.classify(row)[0] == signs.OPPOSITE


def test_a_convention_says_what_a_positive_value_means():
    claim = {
        "metric": "revenue_change",
        "conditions": {"sign_convention": "cost to the Exchequer"},
        "source": "x",
    }
    relation, why = cmp.orientation(claim, "UK")
    assert relation == signs.UNKNOWN and "must start 'positive = '" in why


def test_an_estimate_states_policyengines_own_orientation():
    """Flipping both the estimate and its convention hid a sign disagreement."""
    record = synthetic(434.0, 434.0)
    estimate = record.analysis["pe_estimates"][0]
    estimate["conditions"]["sign_convention"] = "positive = cost to the Exchequer"
    assert any("PolicyEngine's own direction" in e for e in errors_of(record))
    estimate["conditions"].pop("sign_convention")
    assert any("PolicyEngine's own direction" in e for e in errors_of(record))


# --- the app-v2 record ------------------------------------------------------------------------


@pytest.mark.parametrize("directory", cmp.analysis_dirs(), ids=lambda d: d.name)
def test_app_record_and_index_cite_the_same_search(directory):
    record = cmp.load_analysis(directory)
    block = cmp.app_record(record)
    entry = json.loads(cmp.INDEX_PATH.read_text())["analyses"][directory.name]
    search = next(
        s
        for s in entry["searches"]
        if s["date"] == block["searchDate"] and s["kind"] == block["searchKind"]
    )
    assert block["scorecardSource"] == directory.name
    assert block["producersSearched"] == search["producers_searched"]
    assert block["found"] == search["found"]
    assert block["searchLog"] == entry["search_log"]


@pytest.mark.parametrize("directory", cmp.analysis_dirs(), ids=lambda d: d.name)
def test_index_comparisons_are_every_staged_estimate(directory):
    record = cmp.load_analysis(directory)
    entry = json.loads(cmp.INDEX_PATH.read_text())["analyses"][directory.name]
    rows = {r["key"]: r for r in cmp.evaluate(record, POLICY)}
    assert [c["claim"] for c in entry["comparisons"]] == [
        c["key"] for c in record.claims
    ]
    assert entry["current_pins"] == cmp.current_pins(record.analysis)
    for c in entry["comparisons"]:
        row = rows[c["claim"]]
        assert c["estimate"] == row["estimate"]
        assert "nearest_gap" not in c
        if c["nearest_estimate"] is not None:
            assert c["gap"] is None
            assert c["group_gap"] is None
        assert c["status"] == (row["status"] or "concept_mismatch")
        if row["status"] is None:
            assert c["pe_missing"]
            assert c["gap"] is None
        if row["gap"] is not None and not math.isinf(row["gap"]):
            assert c["gap"] == pytest.approx(row["gap"], abs=5e-5)
        assert (c["pe_value"] is None) == (row["estimate"] is None)
        assert c["nearest_estimate"] == row["nearest"]
        assert (c["nearest_pe_value"] is None) == (row["nearest"] is None)
        if row["over"]:
            assert c["cause"], f"{c['claim']} is over the threshold with no cause"


def test_record_cites_the_latest_search_or_the_one_asked_for():
    record = post_publication(synthetic(-100.0, -105.0), kind="prepromotion")
    assert errors_of(record) == []
    latest = cmp.app_record(record)
    assert (latest["searchDate"], latest["searchKind"]) == (
        "2026-10-22",
        "prepromotion",
    )
    first = cmp.app_record(record, search_kind="prepublish")
    assert (first["searchDate"], first["searchKind"]) == (SEARCH_DATE, "prepublish")
    assert cmp.app_record(record, search_date=SEARCH_DATE)["searchKind"] == "prepublish"
    with pytest.raises(ValueError, match="no backfill search"):
        cmp.app_record(record, search_kind="backfill")


def test_report_runs_while_gaps_are_unexplained(tmp_path, capsys, monkeypatch):
    source = tmp_path / "analysis-uk-childcare-100k-threshold"
    import shutil

    shutil.copytree(CHILDCARE, source)
    notes = json.loads((source / "annotations.json").read_text())
    notes = [n for n in notes if n["id"] != "hours-draw-microcosm-1126"]
    (source / "annotations.json").write_text(json.dumps(notes))
    monkeypatch.setattr(cmp, "SOURCES", tmp_path)
    assert cmp._main(["report", source.name, "--since", "2026-10-01"]) == 0
    out = capsys.readouterr()
    assert json.loads(out.out)["over_threshold"]
    assert cmp.UNEXPLAINED in out.err
    notes.append(
        note("incomplete-cause", ["centax_static_central_fy2027"], "constructed")
    )
    (source / "annotations.json").write_text(json.dumps(notes))
    assert cmp._main(["report", source.name, "--since", "2026-10-01"]) == 0
    out = capsys.readouterr()
    assert json.loads(out.out)["over_threshold"]
    assert "must explain the gap" in out.err
    # any other error still refuses the record
    (source / "search_log.json").write_text("{}")
    assert cmp._main(["report", source.name, "--since", "2026-10-01"]) == 1


def test_report_serializes_an_unbounded_gap_as_strict_json():
    record = synthetic(-100.0, 0.0)
    payload = cmp.report(record, SEARCH_DATE, POLICY)
    row = json.loads(json.dumps(payload, allow_nan=False))["over_threshold"][0]
    assert row["gap"] is None
    assert row["gap_unbounded"] is True


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_record_json_refuses_non_json_constants(constant):
    with pytest.raises(ValueError, match="is not a JSON number"):
        cmp._loads('{"value": ' + constant + "}")


def test_deployments_are_https_pages_listed_once():
    good = "https://example-analysis.vercel.app/uk/example"
    assert mutate(lambda r: r.analysis.update(deployments=[good])) == []
    for bad in (
        ["http://example.vercel.app/"],
        [good, good],
        "x",
        ["https://localhost"],
    ):
        assert any(
            "deployments lists" in e
            for e in mutate(lambda r, b=bad: r.analysis.update(deployments=b))
        ), bad
    entry = json.loads(cmp.INDEX_PATH.read_text())["analyses"][CHILDCARE.name]
    assert entry["deployments"] == [
        "https://uk-childcare-100k-threshold.vercel.app/uk/childcare-100k-threshold"
    ]


def test_a_withdrawn_analysis_keeps_its_figures_and_says_so(tmp_path):
    ref = "https://github.com/PolicyEngine/test/pull/1"
    record = synthetic(-100.0, -105.0)
    record.analysis["published"] = "2026-10-12"
    record.search_log["searches"][0]["kind"] = "backfill"
    assert errors_of(record) == []
    (tmp_path / "live").mkdir()
    _write_record(record, tmp_path / "live")
    _, live, _ = ingest_analysis_comparables.stage(tmp_path / "live")
    assert live and all(
        "withdrawn_on" not in json.loads(r.pe_construction) for r in live
    )
    assert cmp.index_entry(record, POLICY)["withdrawn"] is None

    record.analysis["withdrawn"] = {"on": "2026-10-21", "ref": ref}
    assert errors_of(record) == []
    assert cmp.index_entry(record, POLICY)["withdrawn"] == {
        "on": "2026-10-21",
        "ref": ref,
    }
    (tmp_path / "gone").mkdir()
    _write_record(record, tmp_path / "gone")
    _, gone, _ = ingest_analysis_comparables.stage(tmp_path / "gone")
    assert [r.computed_value for r in gone] == [r.computed_value for r in live]
    assert all(
        json.loads(r.pe_construction)["withdrawn_on"] == "2026-10-21" for r in gone
    )

    for bad in (
        "2026-10-21",
        {"on": "2026-10-21"},
        {"on": "2026-10-11", "ref": ref},
        {"on": "2999-01-01", "ref": ref},
        {"on": "21 October 2026", "ref": ref},
        {"on": "2026-10-21", "ref": "http://policyengine.org/takedown"},
        {"on": "2026-10-21", "ref": "https://example.org/takedown"},
        {"on": "2026-10-21", "ref": "taken down in October"},
        {"on": "2026-10-21", "ref": ref, "why": "a third key"},
    ):
        record.analysis["withdrawn"] = bad
        assert any("withdrawn gives" in e for e in errors_of(record)), bad
    record.analysis.update(published=None, withdrawn={"on": "2026-10-21", "ref": ref})
    assert any("withdrawn gives" in e for e in errors_of(record))

    entry = json.loads(cmp.INDEX_PATH.read_text())["analyses"][CHILDCARE.name]
    assert entry["withdrawn"] == {
        "on": "2026-10-21",
        "ref": "https://github.com/PolicyEngine/policyengine-app-v2/pull/1379",
    }


def test_a_tracker_bill_is_recorded_and_due(tmp_path):
    record = synthetic(-100.0, -105.0)
    record.analysis["registry"]["kind"] = "tracker"
    assert errors_of(record) == []
    record.analysis["registry"]["kind"] = "calculator"
    assert any("registry.kind must be one of" in e for e in errors_of(record))
    directory = cmp.scaffold("us", "app", "mn-hf4621", "2026-10-20", root=tmp_path)
    analysis = json.loads((directory / "analysis.json").read_text())
    analysis["registry"]["kind"] = "tracker"
    analysis["published"] = "2026-10-20"
    (directory / "analysis.json").write_text(json.dumps(analysis))
    rows = cmp.due([], [], "2026-10-21", 183, root=tmp_path)
    assert [(r["kind"], r["source"]) for r in rows] == [
        ("tracker", "analysis-us-mn-hf4621")
    ]


def test_scaffold_lists_every_producer(tmp_path):
    directory = cmp.scaffold("uk", "app", "new-dashboard", SEARCH_DATE, root=tmp_path)
    log = json.loads((directory / "search_log.json").read_text())
    logged = [p["producer"] for p in log["searches"][0]["producers"]]
    assert logged == [
        p["slug"] for p in cmp.required_producers(PRODUCERS, "UK", SEARCH_DATE)
    ]
    assert directory.name == "analysis-uk-new-dashboard"


def test_scaffold_refuses_a_country_with_no_list(tmp_path):
    with pytest.raises(SystemExit, match="no producer list for NG"):
        cmp.scaffold("ng", "app", "x", SEARCH_DATE, root=tmp_path)


def test_post_slug_is_the_websites():
    assert cmp.post_slug("UK_Two_Child-limit.md") == "uk-two-child-limit"
    assert cmp.post_slug("a.b.md") == "a"


def test_no_estimate_is_only_for_posts_that_are_not_analyses():
    assert cmp.may_declare_no_estimate("post", ["us", "giving"])
    assert not cmp.may_declare_no_estimate("post", ["uk", "autumn-budget", "featured"])
    assert not cmp.may_declare_no_estimate("post", ["us", "giving", "policy"])
    assert not cmp.may_declare_no_estimate("app", ["us", "giving"])


def test_due_lists_recent_estimates_only(tmp_path):
    apps = [
        {
            "slug": "a",
            "countryId": "uk",
            "date": "2026-10-12 12:00:00",
            "displayWithResearch": True,
            "tags": ["uk", "policy"],
        },
        {
            "slug": "old",
            "countryId": "uk",
            "date": "2026-01-01",
            "displayWithResearch": True,
            "tags": ["uk", "policy"],
        },
        {
            "slug": "tool",
            "countryId": "us",
            "date": "2026-10-01",
            "displayWithResearch": True,
            "tags": ["us"],
        },
        {
            "slug": "unlisted",
            "countryId": "us",
            "date": "2026-10-03",
            "tags": ["us", "policy"],
        },
    ]
    posts = [
        {"filename": "Some_Post.md", "date": "2026-10-02", "tags": ["us", "policy"]},
        {
            "filename": "budget-costing.md",
            "date": "2026-10-04",
            "tags": ["uk", "autumn-budget"],
        },
        {
            "filename": "event.md",
            "date": "2026-10-03",
            "tags": ["uk", "event"],
            "comparables": {"status": "no_estimate", "reason": "x"},
        },
        {"filename": "untagged.md", "date": "2026-10-05", "tags": ["technical"]},
    ]
    rows = cmp.due(apps, posts, "2026-10-21", 183, root=tmp_path)
    assert [(r["kind"], r["source"]) for r in rows] == [
        ("post", "analysis-us-some-post"),
        ("app", "analysis-us-unlisted"),
        ("post", "analysis-uk-budget-costing"),
        ("post", "analysis-us-untagged"),
        ("app", "analysis-uk-a"),
    ]


def test_due_only_suggests_records_for_supported_countries(tmp_path):
    posts = [
        {"filename": "canada.md", "date": "2026-10-02", "tags": ["ca", "policy"]},
        {"filename": "mixed.md", "date": "2026-10-02", "tags": ["ca", "us", "policy"]},
    ]
    rows = cmp.due([], posts, "2026-10-21", 183, root=tmp_path)
    assert [r["source"] for r in rows] == ["analysis-us-mixed"]


def test_due_refuses_two_entries_sharing_a_record(tmp_path):
    apps = [
        {
            "slug": "x",
            "countryId": "uk",
            "date": "2026-10-12",
            "displayWithResearch": True,
            "tags": ["uk", "policy"],
        }
    ]
    posts = [{"filename": "x.md", "date": "2026-10-13", "tags": ["uk", "policy"]}]
    with pytest.raises(ValueError, match="would share the record analysis-uk-x"):
        cmp.due(apps, posts, "2026-10-21", 183, root=tmp_path)


# --- promotion: a fresh search before a push ----------------------------------------


def _entry(search_dates, pending=(), pins_match=True):
    # The shared newsletter cases use this opaque identifier for pin equality.
    fixture_pin = f"PolicyEngine/test@{COMMIT}:{'a' * 64}"
    return {
        "current_pins": [fixture_pin],
        "searches": [
            {
                "date": d,
                "kind": "reharvest",
                "results_pins": [fixture_pin] if pins_match else ["x"],
            }
            for d in search_dates
        ],
        "comparisons": [
            {"claim": f"c{i}", "status": "pending", "found_on": found}
            for i, found in enumerate(pending)
        ],
    }


days_st = st.integers(min_value=-400, max_value=400)
PUSH = "2026-11-02"


@given(offsets=st.lists(days_st, min_size=1, max_size=6), window=st.integers(1, 60))
def test_fresh_exactly_when_a_search_falls_in_the_window(offsets, window):
    dates = sorted(shift(PUSH, o) for o in offsets)
    in_window = any(-window <= o <= 0 for o in offsets)
    assert (cmp.fresh(_entry(dates), PUSH, window) == []) == in_window


@given(
    offsets=st.lists(days_st, min_size=1, max_size=6),
    w1=st.integers(1, 60),
    w2=st.integers(1, 60),
)
def test_a_wider_window_is_never_stricter(offsets, w1, w2):
    dates = sorted(shift(PUSH, o) for o in offsets)
    narrow, wide = sorted((w1, w2))
    if cmp.fresh(_entry(dates), PUSH, narrow) == []:
        assert cmp.fresh(_entry(dates), PUSH, wide) == []


@given(found=days_st)
def test_a_pending_gap_blocks_a_push_only_once_found(found):
    reasons = cmp.fresh(_entry([PUSH], pending=[shift(PUSH, found)]), PUSH, WINDOW)
    assert bool(reasons) == (found <= 0)


def test_a_search_against_old_results_is_not_fresh():
    reasons = cmp.fresh(_entry([PUSH], pins_match=False), PUSH, WINDOW)
    assert reasons and "compared the results the page reads now" in reasons[0]


def test_a_search_after_the_push_does_not_count():
    assert cmp.fresh(_entry([shift(PUSH, 1)]), PUSH, WINDOW) != []


def test_the_childcare_record_is_fresh_only_within_its_window():
    entry = json.loads(cmp.INDEX_PATH.read_text())["analyses"][CHILDCARE.name]
    # PolicyEngine withdrew it, so it is never promoted
    (withdrawn,) = cmp.fresh(entry, "2026-10-21", WINDOW)
    assert "withdrew this analysis on 2026-10-21" in withdrawn
    entry["withdrawn"] = None
    assert cmp.fresh(entry, "2026-10-21", WINDOW) == []
    assert cmp.fresh(entry, shift("2026-10-21", WINDOW), WINDOW) == []
    late = cmp.fresh(entry, shift("2026-10-21", WINDOW + 1), WINDOW)
    assert late and "run a prepromotion search" in late[0]


def _fresh_cases() -> list[dict]:
    """The cases PolicyEngine/newsletters' fresh is checked against too."""
    cases = []
    for window in (3, 7):
        for search in (-9, -8, -7, -3, 0, 1):
            for pins_match in (True, False):
                for pending in (None, -2, 0, 2):
                    entry = _entry(
                        [shift(PUSH, search)],
                        pending=() if pending is None else [shift(PUSH, pending)],
                        pins_match=pins_match,
                    )
                    cases.append(
                        {
                            "entry": entry,
                            "on": PUSH,
                            "window": window,
                            "fresh": cmp.fresh(entry, PUSH, window) == [],
                        }
                    )
        withdrawn = _entry([PUSH], pending=(), pins_match=True)
        withdrawn["withdrawn"] = {"on": shift(PUSH, -1), "ref": "https://example.org/a"}
        cases.append(
            {
                "entry": withdrawn,
                "on": PUSH,
                "window": window,
                "fresh": cmp.fresh(withdrawn, PUSH, window) == [],
            }
        )
    return cases


def test_the_shared_fresh_cases_are_current():
    assert json.loads(FRESH_CASES.read_text()) == _fresh_cases()


# --- the database ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def db():
    if not COMMITTED_DB.exists():
        pytest.skip("scorecard.db not built")
    conn = sqlite3.connect(COMMITTED_DB)
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


def _analysis_claims(db):
    return db.execute(
        "SELECT * FROM external_scores WHERE json_extract(publication, '$.registry') = ?",
        ("analysis_comparables",),
    ).fetchall()


def test_every_analysis_claim_is_held_out(db):
    rows = _analysis_claims(db)
    assert rows
    assert {r["calibration_relationship"] for r in rows} == {"held_out"}


def test_db_holds_exactly_the_records_claims(db):
    expected = {}
    for directory in cmp.analysis_dirs():
        record = cmp.load_analysis(directory)
        claims = {c["key"]: c for c in record.claims}
        estimates = {e["key"]: e for e in record.analysis.get("pe_estimates") or []}
        for row in cmp.evaluate(record, POLICY):
            c = claims[row["key"]]
            if (
                c["attribution"] == "restated"
                or c.get("metric") is None
                or c.get("unit_concept") is None
            ):
                continue
            versions = []
            estimate = estimates.get(row["estimate"] or row["nearest"])
            if estimate:
                status = row["status"]
                if status == "pending":
                    if not row["estimate"]:
                        status = "concept_mismatch"
                    elif c["world"] != estimate["world"]:
                        status = "constructed"
                    else:
                        status = "comparable"
                for version in [
                    estimate,
                    *record.analysis.get("superseded_estimates", []),
                ]:
                    if version["key"] == estimate["key"]:
                        timestamp = cmp.computed_at_utc(
                            version["provenance"]["computed_at"]
                        )
                        versions.append((timestamp, status, float(version["value"])))
            expected[(record.analysis["id"], row["key"])] = sorted(versions)
    seen = set()
    for r in _analysis_claims(db):
        cond = json.loads(r["conditions"])
        key = (cond["analysis"], cond["analysis_claim"])
        assert key not in seen
        seen.add(key)
        results = db.execute(
            "SELECT computed_at, status, computed_value FROM pe_results WHERE claim_id = ?",
            (r["claim_id"],),
        ).fetchall()
        assert (
            sorted(
                (
                    cmp.computed_at_utc(res["computed_at"]),
                    res["status"],
                    res["computed_value"],
                )
                for res in results
            )
            == expected[key]
        ), key
        if not results:
            assert cond["pe_missing"]
    assert seen == set(expected)


def test_database_exposes_gaps_only_for_compared_analysis_results(db):
    rows = db.execute(
        """SELECT pe_value, delta, ratio, json_type(pe_construction, '$.compared') AS compared
           FROM comparisons
           WHERE json_extract(publication, '$.registry') = 'analysis_comparables'
           AND pe_value IS NOT NULL"""
    ).fetchall()
    assert {r["compared"] for r in rows} == {"false", "true"}
    for row in rows:
        assert (row["delta"] is None) == (row["compared"] == "false")
        if row["compared"] == "false":
            assert row["ratio"] is None


def test_childcare_result_is_the_published_figure(db):
    row = db.execute(
        "SELECT r.computed_value, r.run_id, r.status, s.value FROM external_scores s JOIN pe_results r"
        " ON r.claim_id = s.claim_id WHERE json_extract(s.conditions, '$.analysis_claim') = ?",
        ("centax_static_central_fy2027",),
    ).fetchone()
    assert row["computed_value"] == -434e6
    assert row["value"] == -800e6
    assert row["status"] == "constructed"
    assert row["run_id"] == "analysis:uk/childcare-100k-threshold@f25f0db"


@pytest.mark.parametrize(
    "raw,part,size",
    [
        ("£10 000", "10", 10),
        ("10 000 children", "000", 0),
        ("124, 000", "124", 124),
        ("£12 345", "345", 345),
        ("10 000 children", "10", 10),
    ],
)
def test_spaced_digits(raw, part, size):
    record = synthetic(size, size)
    c = claim0(record)
    c.update(quote=f"Cost {raw}", value_raw=part)
    assert any("does not print" in e for e in errors_of(record))
    c["reading"] = {"value": part, "reason": WHY}
    assert any("does not print" in e for e in errors_of(record))
    whole = int("".join(x for x in raw if x.isdigit()))
    record = synthetic(whole, whole)
    claim0(record).update(
        quote=f"Cost {raw}", value_raw=raw, reading={"value": str(whole), "reason": WHY}
    )
    assert errors_of(record) == []


def test_spaced_table_cells():
    r = synthetic(597, 597)
    claim0(r).update(quote="Decile 5 £597 597", value_raw="£597")
    assert errors_of(r) == []


@pytest.mark.parametrize(
    "form", ["minus approx. £100", "minus c.£100", "negative an estimated c. £100"]
)
def test_sign_abbreviation(form):
    record = synthetic(100, 100)
    claim0(record)["quote"] = "Net effect: " + form
    assert any("does not print" in e for e in errors_of(record))
    claim0(record)["quote"] = "Net effect: approx. £100"
    assert errors_of(record) == []


@pytest.mark.parametrize(
    "label,diagnostic",
    [
        ("[Billions of Dollars]", "labels its figures 'bn'"),
        ("Millions of pounds", "labels its figures 'm'"),
        ("$ in billions", "labels its figures 'bn'"),
        ("Tax (USD)", "prints USD"),
        ("£bln", "labels its figures 'bn'"),
    ],
)
def test_heading_constrains_bare_cell(label, diagnostic):
    r = synthetic(100, 100)
    claim0(r)["quote"] = f"{label} | 100"
    assert any(diagnostic in e for e in errors_of(r))
    claim0(r)["quote"] = "Tax (GBP) | 100"
    assert errors_of(r) == []


def test_jct_dollar_heading():
    r = synthetic(15.8, 15.8)
    for row in [claim0(r), r.analysis["pe_estimates"][0]]:
        row.update(metric="tax_expenditure", unit_concept="usd")
    claim0(r)["quote"] = "[Billions of Dollars]\nLow-income housing credit 15.8 16.1"
    assert any("labels its figures 'bn'" in e for e in errors_of(r))
    for row in [claim0(r), r.analysis["pe_estimates"][0]]:
        row.update(value=15.8e9, normalization="USD bn x 1e9 -> USD")
    assert errors_of(r) == []


@pytest.mark.parametrize(
    "bad,good,raw,message",
    [
        ("£ billion | (434)", "£ million | (434)", "(434)", "labels its figures"),
        ("USD million | (434)", "£ million | (434)", "(434)", "prints USD"),
        ("+£434 million1", "−£434 million1", "£434 million", "other sign"),
        ("−£434 billion1", "−£434 million1", "£434", "prints the scale"),
        ("−$434 million1", "−£434 million1", "434", "prints $"),
    ],
)
def test_reading_keeps_visible_attributes(bad, good, raw, message):
    r = _printed_claim(
        "Net effect " + bad, raw, -434e6, reading={"value": "-£434m", "reason": WHY}
    )
    assert any(message in e for e in errors_of(r)), errors_of(r)
    claim0(r)["quote"] = "Net effect " + good
    assert errors_of(r) == []


@pytest.mark.parametrize(
    "caption,raw,value",
    [
        ("Impact (£ million): −434", "£434m", 434e6),
        ("Impact $434m", "£434m", 434e6),
        ("Impact £434 million", "434", 434),
        ("Impact (£ billion): 434", "£434m", 434e6),
    ],
)
def test_chart_caption_agrees(caption, raw, value):
    r = synthetic(value, value)
    c = claim0(r)
    c.update(
        quote=caption,
        value_raw=raw,
        value_kind="approx_chart_reading",
        note="Read by eye off gridlines.",
        normalization="as printed" if value == 434 else "GBP m x 1e6 -> GBP",
    )
    c["publication"]["locator"] = "Figure 2"
    assert any(
        "other sign or another scale" in e
        or "prints $" in e
        or "labels its figures" in e
        for e in errors_of(r)
    ), errors_of(r)
    c["quote"] = "Impact " + raw
    assert errors_of(r) == []


def test_qualified_change_is_not_a_range():
    r = _range_pair(150, 100, 250)
    claim0(r)["quote"] = "Low: 100"
    r.claims[1]["quote"] = "Revenue rose from around 100 to +250 by 2028"
    assert any("range_reason" in e for e in errors_of(r))
    r.claims[1]["quote"] = "Revenue ranging from around 100 to +250"
    assert errors_of(r) == []


@pytest.mark.parametrize(
    "quote",
    [
        "Cost £100m–£250m",
        "Between £100m and £250m",
        "Cost £100m to £250m",
        "£100m up to £250m",
    ],
)
@pytest.mark.parametrize(
    "raw,kind,value", [("£100m", "point", 100e6), ("£250m", "central", 250e6)]
)
def test_point_range_end(quote, raw, kind, value):
    r = synthetic(value, value)
    c = claim0(r)
    c.update(
        quote=quote, value_kind=kind, value_raw=raw, normalization="GBP m x 1e6 -> GBP"
    )
    assert any("stage the two ends" in e for e in errors_of(r))
    c["range_reason"] = "The two values refer to different policies."
    assert errors_of(r) == []


@pytest.mark.parametrize(
    "raw,share",
    [
        ("1 in 4", 0.25),
        ("one in four", 0.25),
        ("around one-in-eight", 0.125),
        ("two out of three", 2 / 3),
        ("one in 16", 0.0625),
        ("three in 10", 0.3),
    ],
)
def test_printed_proportion(raw, share):
    r = synthetic(share, share)
    c = claim0(r)
    for row in (c, r.analysis["pe_estimates"][0]):
        row.update(unit_concept="share", metric="poverty_rate")
    c.update(
        quote=raw + " of all households.",
        value_raw=raw,
        reading={"value": str(share), "reason": WHY},
    )
    assert errors_of(r) == []
    assert any("linked" in mark for mark in cmp.review_sheet(r, POLICY)[0]["marks"])
    c.update(
        normalization="percent / 100 -> fraction",
        reading={"value": f"{share * 100}%", "reason": WHY},
    )
    assert errors_of(r) == []
    c.update(value=share / 100, reading={"value": f"{share}%", "reason": WHY})
    assert any("changes the digits" in e for e in errors_of(r))
    c.update(value=1, value_raw=raw.split()[0], normalization="as printed")
    c.pop("reading")
    assert any("does not print" in e for e in errors_of(r))


@pytest.mark.parametrize(
    "kind", ["lower_bound", "upper_bound", "approx_chart_reading", "point"]
)
def test_window_total_kinds(kind):
    r = _cumulative_record()
    c = claim0(r)
    c.update(value_kind=kind)
    if kind == "point":
        assert any("a window total" in e for e in errors_of(r))
        return
    if kind == "approx_chart_reading":
        c["publication"]["locator"] = "Figure 2"
        c["note"] = "Read by eye off gridlines."
    else:
        c.update(
            quote="over £20 billion over the forecast",
            value_raw="£20 billion",
            value=20e9,
            normalization="GBP bn x 1e9 -> GBP",
        )
        for row in [c, r.analysis["pe_estimates"][0]]:
            row.update(time_basis="fiscal_year", period=2032)
            row["conditions"].update(window="2027-2032", program="same")
    assert errors_of(r) == []


def test_window_range():
    r = _range_pair(150, 100, 250)
    for row in [*r.claims, *r.analysis["pe_estimates"]]:
        row["conditions"].pop("fy")
        row["conditions"].update(window="2026-2028", window_kind="total")
    assert errors_of(r) == []


def _variant(r, value):
    e = copy.deepcopy(r.analysis["pe_estimates"][0])
    e.update(key="variant", value=value, value_raw=str(abs(value)))
    e["provenance"]["field"] = "other"
    r.analysis["pe_estimates"].append(e)
    return e


def test_place_spacing_and_blanks():
    r = synthetic(-100, -100)
    for row in (claim0(r), r.analysis["pe_estimates"][0]):
        row["conditions"]["geography"] = "UK"
    variant = _variant(r, -300)
    variant["conditions"]["geography"] = " uk "
    assert any("but not of variant" in e for e in errors_of(r))
    for place in ("", "  "):
        variant["conditions"]["geography"] = place
        assert any("geography must" in e for e in errors_of(r))
    variant["conditions"]["geography"] = "England"
    assert errors_of(r) == []


def test_history_place():
    r = synthetic(-100, -100)
    e = r.analysis["pe_estimates"][0]
    old = copy.deepcopy(e)
    old["provenance"]["computed_at"] = "2026-10-19"
    old.update(superseded_on="2026-10-21")
    r.analysis["superseded_estimates"] = [old]
    old["conditions"]["geography"] = "Wales"
    assert any("history must describe" in e for e in errors_of(r))
    e["conditions"]["geography"] = " WALES "
    assert errors_of(r) == []


@pytest.mark.parametrize("side", ["claim", "estimate"])
def test_contradictory_convention_note(side):
    r = synthetic(100, 100)
    row = claim0(r) if side == "claim" else r.analysis["pe_estimates"][0]
    row["conditions"]["sign_convention"] = "positive = yield (a cost to the Exchequer)"
    assert any("turn the convention" in e for e in errors_of(r)), errors_of(r)
    row["conditions"]["sign_convention"] = "positive = yield (as stated in Table 1)"
    assert errors_of(r) == []


@pytest.mark.parametrize(
    "factory", [lambda x: synthetic(x, 0.4), lambda x: _range_pair(x, 0.4, 0.6)]
)
def test_inclusive_threshold(factory):
    assert errors_of(factory(0.3)) == []
    assert any(cmp.UNEXPLAINED in e for e in errors_of(factory(0.299999)))


def test_report_needs_counterpart_reason(monkeypatch, capsys):
    r = synthetic(-100, -100)
    _variant(r, -300)
    monkeypatch.setattr(cmp, "load_analysis", lambda _: r)
    args = ["report", r.name, "--since", "2026-10-01"]
    assert cmp._main(args) == 1
    assert "compare_to.reason" in capsys.readouterr().err
    claim0(r)["compare_to"]["reason"] = "This is the headline estimate."
    assert cmp._main(args) == 0


def test_record_refuses_withdrawal(monkeypatch, capsys):
    r = childcare()
    monkeypatch.setattr(cmp, "load_analysis", lambda _: r)
    assert cmp._main(["record", r.name]) == 1
    output = capsys.readouterr()
    assert "withdrawn" in output.err and "reviewed" not in output.out
    del r.analysis["withdrawn"]
    assert cmp._main(["record", r.name]) == 0


@pytest.mark.parametrize(
    "text",
    [
        "up to an additional £575 per year",
        "a £575 weekly shortfall",
        "just over £575",
        "exceeds the estimate of £575",
        "£575 or more",
        "£575 per week",
        "£575pw",
        "£575 monthly",
        "£575 over the forecast",
        "£575 over five years",
        "minus the effect of the cap £575",
        "negative amounts are shown above £575",
        "Net effect — estimated at £575",
        "£575 and £600",
        "£575 or £600",
        "rose from £575 to £600",
    ],
)
def test_sheet_cues(text):
    r = synthetic(575, 575)
    claim0(r).update(value_raw="£575", quote=text)
    if text.endswith("pw"):
        claim0(r)["reading"] = {"value": "£575", "reason": WHY}
    entry = cmp.review_sheet(r, POLICY)[0]
    assert entry["marks"] and "«£575»" in entry["printed"]
    assert any("read as" not in m for m in entry["marks"])


@pytest.mark.parametrize(
    "text",
    [
        "Under 18 years | £575",
        "Under 18 years £575",
        "having income below 60 per cent of the median: £575",
        "the ‘Triple-lock’ guarantee £575",
        "PEp10 - SE 0 9353 £575",
        "the £2 billion scheme pays £575 per household",
        "around £575 in 2026-27",
        "£575 a year",
    ],
)
def test_ordinary_print_is_not_marked(text):
    r = synthetic(575, 575)
    claim0(r).update(value_raw="£575", quote=text)
    assert cmp.review_sheet(r, POLICY)[0]["marks"] == []


def _preamble(record, kind):
    sheet = cmp.review_sheet(record, POLICY)
    lines = cmp.sheet_preamble(record, sheet)
    return [line for line in lines if line.startswith(f"{kind} ")]


def _labels(record):
    entry = cmp.review_sheet(record, POLICY)[0]
    return entry["labels"].split(" · "), _preamble(record, "estimate")[0]


def test_the_sheet_shows_every_label_and_every_default():
    r = synthetic(575, 575)
    c = claim0(r)
    c["conditions"]["income_group"] = "quintile_1"
    labels, theirs = _labels(r)
    for said in (
        "revenue_change",
        "basis static",
        "program test_programme",
        "prices cash (not stated)",
        "world test_reform",
        "baseline current_law (not stated)",
        "attribution own",
        "income_group quintile_1",
    ):
        assert said in labels
    assert "prices cash (not stated)" in theirs and "quintile_1" not in theirs
    assert "statistic mean (not stated)" in labels
    c.update(metric=None, proposed_metric="a_new_metric", unit_concept="gbp_per_week")
    c.update(compare_to=None, nearest_estimate="pe_cost_fy2027", pe_missing="x" * 30)
    c["conditions"]["prices"] = "cash"
    entry = cmp.review_sheet(r, POLICY)[0]
    assert entry["estimates"] == ["pe_cost_fy2027"]
    assert "metric a_new_metric (proposed) vs revenue_change" in entry["beside"]
    labels = entry["labels"].split(" · ")
    assert "a_new_metric (proposed)" in labels
    assert "statistic mean (not stated)" in labels and "prices cash" in labels


# What `check` leaves out: the validator decides these, or another line gives them
# in another form (a value in its unit, a quote with its figure marked).
NOT_ON_THE_SHEET = {"status", "value", "quote", "commit", "sha256"}


def _strings(node, key=None, skip=()):
    """Every text in part of a record, with its field."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k not in skip:
                yield from _strings(v, k, skip)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v, key, skip)
    elif isinstance(node, str):
        yield key, node


def _said(node):
    """Every text the author wrote in part of a record that the sheet should have."""
    return _strings(node, skip=NOT_ON_THE_SHEET)


def _shows(sheet, text):
    """Whether a sheet has the text, plainly or as part of a JSON value."""
    return text in sheet or cmp._quoted(text)[1:-1] in sheet


def _entry_text(entry):
    return " · ".join(
        [entry["key"], *(entry[k] or "" for k in cmp.SHEET_LINES), *entry["marks"]]
    )


@pytest.mark.parametrize("path", cmp.analysis_dirs(), ids=lambda p: p.name)
def test_the_sheet_leaves_out_nothing_the_author_wrote(path):
    record = cmp.load_analysis(path)
    sheet = cmp.review_sheet(record, POLICY)
    for c, entry in zip(record.claims, sheet):
        shown = _entry_text(entry)
        for key, text in _said(c):
            assert _shows(shown, text), (c["key"], key)
        assert cmp.printed.normalise(c["quote"]) in re.sub("[«»]", "", shown)
    lines = cmp.sheet_preamble(record, sheet)
    worlds = record.analysis["worlds"]
    used = {k for entry in sheet for k in entry["estimates"]}
    named = {c.get("nearest_estimate") for c in record.claims} | {
        (c.get("compare_to") or {}).get("pe_estimate") for c in record.claims
    }
    assert named - {None} <= used
    estimates = [e for e in record.analysis["pe_estimates"] if e["key"] in used]
    said = [
        *((f"world {k} ", w) for k, w in worlds.items()),
        *((f"annotation {cmp._text(n['id'])} ", n) for n in record.annotations),
        *((f"estimate {cmp._text(e['key'])} ", e) for e in estimates),
    ]
    assert len(lines) == len(said)
    for line, (start, row) in zip(lines, said):
        assert line.startswith(start)
        for key, text in _said({k: v for k, v in row.items() if k != "claims"}):
            assert _shows(line, text), (start, key)


def _places(node, path=()):
    """Every place in part of a record: each field, list item and map."""
    yield path
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _places(v, (*path, k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _places(v, (*path, i))


def _at(node, path):
    for step in path:
        node = node[step]
    return node


def _full_record(compared):
    """One claim that uses each part of a record: a reading, two citations wherever
    a list of them may go, a provenance note, a second policy world."""
    r = synthetic(-100, -300, annotate=True)
    c, e = claim0(r), r.analysis["pe_estimates"][0]
    r.analysis["worlds"]["same"] = {**r.analysis["worlds"]["test_reform"]}
    c["world"] = "same"
    if compared:
        c["compare_to"]["across_worlds"] = {
            "reason": "The two reforms are the same.",
            "basis": copy.deepcopy(r.annotations[0]["basis"]),
        }
    else:
        r.annotations.clear()
        _uncompared(r)
        c["conditions"]["basis"] = "unstated"
    cited = [n["basis"] for n in r.annotations]
    cited += [c["compare_to"]["across_worlds"]["basis"]] if compared else []
    for basis in cited:
        basis.append({"kind": "issue", "ref": basis[0]["ref"] + "2"})
    c.update(value_raw="(300)", quote="Cost (300)")
    c["reading"] = {"value": "-300", "reason": WHY}
    c["conditions"].update(subgroup="working_age", geography="UK")
    e["conditions"].update(subgroup="working_age", geography="UK")
    e["provenance"]["note"] = "the second run"
    assert errors_of(r) == []
    return r


def _parts(r):
    """The parts of a record that the sheet is answerable for, by name."""
    return {
        "claim": claim0(r),
        **{f"world {k}": w for k, w in r.analysis["worlds"].items()},
        **{f"annotation {n['id']}": n for n in r.annotations},
        **{f"estimate {e['key']}": e for e in r.analysis["pe_estimates"]},
    }


def _sheet_text(r):
    sheet = cmp.review_sheet(r, POLICY)
    return "\n".join([*map(_entry_text, sheet), *cmp.sheet_preamble(r, sheet)])


# The validator decides that `status` is "ok", and an annotation's claims are printed as
# each claim's `why`.
DECIDED = {("status",), ("claims",)}


def _edits(node, path, value):
    """Ways an author could write one field differently."""
    if not path:
        return
    *above, last = path
    holder = _at(node, above)

    def put(new):
        def edit(part):
            _at(part, above)[last] = new

        return edit

    def move(target, name):
        def edit(part):
            text = _at(part, above).pop(last)
            _at(part, target)[name] = text

        return edit

    if isinstance(value, str):
        yield "changed", put(value + " x")
        yield "listed", put([value])
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        yield "changed", put(-value)
    if value not in (None, ""):
        # null and "" mean the same as no field
        for blank in (None, "", " "):
            yield f"blanked with {blank!r}", put(blank)
    if isinstance(holder, dict) and isinstance(value, str):
        # to another name beside it, and to the same name at another level
        for name in sorted({"population", "zz_new", f".{last}", f"{last}[0]"} - {last}):
            yield f"moved to {name}", move(above, name)
        for level in ([], ["conditions"], ["provenance"], ["publication"]):
            if level != above and all(k in node for k in level):
                if last not in _at(node, level):
                    yield f"moved to {level}", move(level, last)
    if isinstance(holder, list) and len(holder) > 1:
        yield "reordered", lambda part: _at(part, above).reverse()


@contextmanager
def _edited(record, part, edit):
    """The record with one part edited, and that part put back afterwards."""
    row = _parts(record)[part]
    saved = copy.deepcopy(row)
    try:
        edit(row)
        yield record
    finally:
        row.clear()
        row.update(saved)


def _lost(record, sheet):
    """Whether a sheet prints a ``None`` its author didn't write."""
    sheet = " ".join(re.sub("[«»]", "", sheet).split())
    for _, text in _strings([record.claims, record.annotations, record.analysis]):
        if "None" in text:
            for form in (text, cmp._quoted(text)[1:-1]):
                sheet = sheet.replace(" ".join(form.split()), "")
    return re.search(r"\bNone\b", sheet)


def _tell_apart(record, edits, whole=None):
    """Two records the validator passes never print the same sheet, and no sheet
    prints a field it lost as ``None``. The sheet is
    ``record``'s; ``whole`` is the valid record it is a part of."""
    whole = whole or record
    assert errors_of(whole) == []
    before, tried, same = _sheet_text(record), 0, []
    for part, what, edit in edits:
        tried += 1
        with _edited(record, part, edit):
            try:
                after = _sheet_text(record)
            except (AttributeError, KeyError, TypeError, ValueError, ArithmeticError):
                after = before
        # an edit is put back by now, but none of them writes the word
        if after == before or _lost(record, after):
            with _edited(whole, part, edit):
                try:
                    refused = bool(errors_of(whole))
                except (AttributeError, TypeError):
                    refused = True  # a list or a map where text belongs
            if not refused:
                same.append((part, what))
    assert same == []
    assert _sheet_text(record) == before
    return tried


def _every_edit(record):
    for part, row in copy.deepcopy(_parts(record)).items():
        for path in _places(row):
            if any(path[: len(d)] == d for d in DECIDED):
                continue
            value = _at(row, path)
            for what, edit in _edits(row, path, value):
                yield part, (path, what), edit
            if isinstance(value, dict):
                # "revenue" and 2028 are on every sheet already
                for new in ("revenue", 2028, "2028", True, None, "", [], {}, [""]):

                    def add(row, path=path, new=new):
                        _at(row, path)["zz_new"] = new

                    yield part, (path, "added", repr(new)), add


@pytest.mark.parametrize("compared", [True, False])
def test_no_two_records_print_the_same_sheet(compared):
    r = _full_record(compared)
    assert _tell_apart(r, _every_edit(r)) > 700


@pytest.mark.parametrize("path", cmp.analysis_dirs(), ids=lambda p: p.name)
def test_no_two_claims_print_the_same_entry(path):
    whole = cmp.load_analysis(path)
    seen = set()
    for c in whole.claims:
        # one claim of each shape: the same fields, from the same kind of place
        shape = (frozenset(".".join(map(str, p)) for p in _places(c)), c["value_kind"])
        if shape in seen or len(seen) == 3 or "range_group" in c["conditions"]:
            continue
        seen.add(shape)
        named = {
            (c.get("compare_to") or {}).get("pe_estimate"),
            c.get("nearest_estimate"),
        }
        r = copy.deepcopy(whole)
        r.claims = [copy.deepcopy(c)]
        complete = copy.deepcopy(whole)
        complete.claims.sort(key=lambda x, key=c["key"]: x["key"] != key)
        r.annotations = [n for n in r.annotations if c["key"] in n["claims"]]
        r.analysis["pe_estimates"] = [
            e for e in r.analysis["pe_estimates"] if e["key"] in named
        ]
        used = {c["world"], *(e["world"] for e in r.analysis["pe_estimates"])}
        r.analysis["worlds"] = {
            k: w for k, w in r.analysis["worlds"].items() if k in used
        }
        assert _tell_apart(r, _every_edit(r), complete) > 300
    assert seen


def test_a_field_whose_text_is_already_on_the_sheet_is_still_printed():
    r = synthetic(100, 100)
    claim0(r)["proposed_metric"] = "revenue"
    assert "proposed_metric revenue" in cmp.review_sheet(r, POLICY)[0]["other"]
    r = _full_record(True)
    n = r.annotations[0]
    n["basis"][1]["locator"] = "second column"
    (line,) = _preamble(r, "annotation")
    assert f"{n['basis'][1]['ref']} [locator second column]" in line
    # an estimate stays one whatever fields it carries
    e = r.analysis["pe_estimates"][0]
    r.analysis["worlds"]["test_reform"]["baseline"] = "current_policy"
    e["value_kind"] = "point"
    (line,) = _preamble(r, "estimate")
    assert "baseline current_policy" in line and line.endswith("value_kind point")


@pytest.mark.parametrize("blank", [None, "", " ", [], {}, [None], {"a": ""}])
def test_a_blank_field_never_sets_two_figures_apart(blank):
    r = synthetic(-800, -434)
    _uncompared(r)
    worlds = r.analysis["worlds"]
    worlds["same_reform"] = {**worlds["test_reform"], "exclusions": blank}
    worlds["same_reform"]["description"] += " "
    claim0(r)["world"] = "same_reform"
    if isinstance(blank, str):
        claim0(r)["conditions"]["subgroup"] = blank
    assert any("same quantity" in e for e in errors_of(r))
    worlds["same_reform"]["exclusions"] = ["pensioners"]
    assert not any("same quantity" in e for e in errors_of(r))


def test_spacing_never_sets_two_figures_apart():
    r = synthetic(-800, -434)
    _uncompared(r)
    r.analysis["pe_estimates"][0]["conditions"]["subgroup"] = "working age"
    claim0(r)["conditions"]["subgroup"] = "working  age"
    assert any("same quantity" in e for e in errors_of(r))


@pytest.mark.parametrize(
    "mine, theirs",
    [
        ({".exclusions": "pensioners"}, {"exclusions": "pensioners"}),
        ({"exclusions[0]": "pensioners"}, {"exclusions": ["pensioners"]}),
        ({"exclusions.a": "pensioners"}, {"exclusions": {"a": "pensioners"}}),
        ({"exclusions": "0"}, {"exclusions": 0}),
        ({"exclusions a": "b"}, {"exclusions": "a b"}),
    ],
)
def test_worlds_that_differ_never_print_alike(mine, theirs):
    texts = []
    for extra in (mine, theirs):
        r = synthetic(-800, -434)
        r.analysis["worlds"]["test_reform"].update(extra)
        texts.append(_preamble(r, "world"))
    assert texts[0] != texts[1]


# Text made of what the sheet itself writes with
_ODD = st.lists(
    st.sampled_from(
        ["a", "b", " ", " · ", "·", '"', "\\", ".", "[0]", "[", "]", ",", "\n", "null"]
        + ["1", "{}", "[]", "true", "\\u00b7"]
    ),
    max_size=5,
).map("".join)
_ODD_VALUE = st.recursive(
    st.none() | st.booleans() | st.integers(0, 2) | _ODD,
    lambda inner: (
        st.lists(inner, max_size=3) | st.dictionaries(_ODD, inner, max_size=3)
    ),
    max_leaves=6,
)
_ODD_ROW = st.dictionaries(st.sampled_from("ab") | _ODD, _ODD_VALUE, max_size=4)


def _exactly(row):
    """A row with its types: True is not 1."""
    return json.dumps(row, sort_keys=True)


@pytest.mark.parametrize("titled", [(), ("a",), ("a", "b")])
@settings(max_examples=1500, deadline=None)
@given(one=_ODD_ROW, other=_ODD_ROW)
@example({"a": "x · b y"}, {"a": '"x', "b": 'y"'})
@example({"a": None}, {"a": "null"})
@example({"a": []}, {"a": "[]"})
@example({"a": ["x"]}, {"a": '["x"]'})
@example({"a": ["x"]}, {"a[0]": "x"})
@example({"a": {"b": "x"}}, {"a.b": "x"})
@example({"a": "1"}, {"a": 1})
@example({"a": " "}, {})
def test_no_two_rows_print_alike(titled, one, other):
    def shown(row):
        entry = cmp._Entry(row)
        said = [entry.say(f, title=f) for f in titled]
        return cmp._join([*said, entry.rest()])

    if _exactly(one) != _exactly(other):
        assert shown(one) != shown(other)


@settings(max_examples=1500, deadline=None)
@given(row=_ODD_ROW)
@example({"a": "· x"})
@example({"a": "x ·", "b": "y"})
def test_a_printed_row_reads_back(row):
    """Splitting a line at its separators gives one field each, and no value holds
    one, so a value can't pass itself off as another field."""

    def leaves(node):
        inside = node.values() if isinstance(node, dict) else node
        if isinstance(node, (dict, list)) and node:
            return sum(map(leaves, inside))
        return 1

    line = cmp._Entry(row).rest()
    fields = line.split(cmp.SEPARATOR)
    assert len(fields) == leaves(row) and not any("·" in f for f in fields)
    assert "\n" not in line


@pytest.mark.parametrize("why", [["The other year uses a different baseline."], " "])
@pytest.mark.parametrize(
    "path", ["compare_to.reason", "range_reason", "shared_value_reason", "sign_basis"]
)
def test_a_reason_that_is_not_text_is_printed_where_it_belongs(path, why):
    r = synthetic(100, 100)
    e = r.analysis["pe_estimates"][0]
    row = e if path == "sign_basis" else claim0(r)
    *above, last = path.split(".")
    _at(row, above)[last] = why
    sheet = cmp.review_sheet(r, POLICY)
    text = _sheet_text(r)
    assert json.dumps(why) in text and not _lost(r, text)
    if why == " ":
        assert (
            sheet[0]["marks"]
            == cmp.review_sheet(synthetic(100, 100), POLICY)[0]["marks"]
        )


def test_only_a_none_the_author_did_not_write_is_lost():
    r = synthetic(100, 100)
    claim0(r)["note"] = "None of these estimates covers pensioners."
    claim0(r)["quote"] += "\tNone of these covers pensioners."
    text = _sheet_text(r)
    assert not _lost(r, text)
    assert _lost(r, text + " · Range interpretation. None")


def test_the_sheet_says_which_version_of_a_source_is_cited():
    texts, other = [], "cd" * 32
    for sha in (SHA, other):
        r = synthetic(100, 100)
        r.manifest.append({**r.manifest[0], "sha256": other})
        r.annotations.append(note("page", [claim0(r)["key"]], "comparable"))
        r.annotations[-1]["basis"] = [{"kind": "document", "ref": r.manifest[0]["url"]}]
        claim0(r)["publication"]["primary_sha256"] = sha
        assert errors_of(r) == []
        texts.append(cmp.review_sheet(r, POLICY)[0]["source"])
    assert f"sha256 {SHA}" in texts[0] and f"sha256 {other}" in texts[1]


def test_two_engines_never_print_as_one():
    texts = []
    for engine in (
        {"policyengine": "6.2.1, policyengine-uk 2.0.0"},
        {"policyengine": "6.2.1", "policyengine-uk": "2.0.0"},
    ):
        r = synthetic(100, 100)
        r.analysis["pe_estimates"][0]["provenance"]["engine"] = engine
        texts.append(_preamble(r, "estimate"))
    assert texts[0] != texts[1]


def test_escaped_text_is_on_the_sheet():
    r = synthetic(100, 100)
    claim0(r)["reform_hint"] = "\tFreeze the threshold"
    assert errors_of(r) == []
    assert '"\\tFreeze the threshold"' in _entry_text(cmp.review_sheet(r, POLICY)[0])


@pytest.mark.parametrize("path", cmp.analysis_dirs(), ids=lambda p: p.name)
def test_no_committed_sheet_prints_none(path):
    record = cmp.load_analysis(path)
    assert not _lost(record, _sheet_text(record))


def test_a_blank_label_shows_the_default_it_leaves():
    r = synthetic(100, 100)
    for row in (claim0(r), r.analysis["pe_estimates"][0]):
        row["conditions"]["statistic"] = " "
    assert errors_of(r) == []
    entry = cmp.review_sheet(r, POLICY)[0]
    for line in (entry["labels"] + entry["other"], _preamble(r, "estimate")[0]):
        assert "statistic mean (not stated)" in line
        assert 'conditions.statistic " "' in line


def test_only_two_policy_worlds_are_marked_as_different():
    r = _full_record(True)
    for description, mark in (
        (None, "One policy world. The two"),
        ("Another reform", "Different policy worlds. The two"),
    ):
        if description:
            r.analysis["worlds"]["same"]["description"] = description
        marks = cmp.review_sheet(r, POLICY)[0]["marks"]
        assert any(m.startswith(mark) for m in marks)


def _uncompared(r):
    claim0(r).update(
        compare_to=None,
        nearest_estimate="pe_cost_fy2027",
        pe_missing="PolicyEngine publishes no estimate of this.",
    )
    r.annotations.append(note("apart", [claim0(r)["key"]], "concept_mismatch"))


def test_check_prints_each_statement_the_author_makes(capsys, monkeypatch):
    r = synthetic(-100, -300, annotate=True)
    c, e = claim0(r), r.analysis["pe_estimates"][0]
    c["note"] = "covers England only"
    c["measure_key"] = "uk_test_measure"
    e["provenance"]["note"] = "the second run"
    r.annotations[0]["tracking_issue"] = "https://github.com/PolicyEngine/test/issues/9"
    r.analysis["worlds"]["test_reform"].update(baseline=None, label="A short title")
    monkeypatch.setattr(cmp, "load_analysis", lambda _: r)
    assert cmp._main(["check", r.name]) == 0
    lines = capsys.readouterr().out.splitlines()
    line = {part[4:11].strip(): part for part in lines if part.startswith("    ")}
    assert "covers England only" in line["note"]
    assert "the test reform" in line["reform"]
    assert "measure_key uk_test_measure" in line["other"]
    for said in ("A test report", "column Cost", "ifs_taxben", "different_model"):
        assert said in line["source"]
    (theirs,) = [part for part in lines if part.startswith("    estimate ")]
    for said in (
        "Cost, 2027-28",
        '100" at cost',
        "sign reversed: printed as a positive",
        "2028 fiscal_year",
        "the second run",
        "test-dataset",
        "policyengine 6.2.1",
        "2026-10-20",
    ):
        assert said in theirs
    assert "test-cause (comparable)" in line["why"]
    (why,) = [part for part in lines if part.startswith("    annotation ")]
    kind = r.annotations[0]["basis"][0]["kind"]
    for said in ("explains the gap", "A documented difference", "issues/1", "issues/9"):
        assert said in why
    assert f"({kind} https" in why
    (world,) = [part for part in lines if part.startswith("    world ")]
    for said in ("uk_test_reform", "A test reform world", "baseline current_law"):
        assert said in world
    assert "label A short title" in world
    # nothing is reversed, and the annotation explains nothing
    e["sign"] = 1
    assert "sign kept: " in _preamble(r, "estimate")[0]
    r.annotations[0]["explains_gap"] = False
    assert "explains no gap" in _preamble(r, "annotation")[0]


def test_the_estimate_beside_an_uncompared_claim_is_printed_in_full():
    r = synthetic(-100, -300)
    other = _variant(r, -90)
    other["conditions"]["geography"] = "Wales"
    other["label"] = "Cost in Wales"
    _uncompared(r)
    claim0(r)["conditions"]["geography"] = "Wales"
    entry = cmp.review_sheet(r, POLICY)[0]
    assert entry["estimates"] == ["pe_cost_fy2027", "variant"]
    named, closest = _preamble(r, "estimate")
    assert "sign reversed: printed as a positive" in named
    assert "Cost in Wales" in closest
    # an estimate nobody refers to stays off the sheet
    _variant(r, -5).update(key="unused", period=2040, metric="benefit_cost_change")
    assert len(_preamble(r, "estimate")) == 2


def test_an_estimate_beside_a_claim_is_shown_with_its_label():
    r = synthetic(-100, -5)
    _uncompared(r)
    claim0(r)["conditions"]["geography"] = "Wales"
    assert errors_of(r) == []
    entry = cmp.review_sheet(r, POLICY)[0]
    assert "Cost, 2027-28" in entry["beside"] and "apart" in entry["why"]


@pytest.mark.parametrize("label", ["2028", "Cost,\n2027-28"])
def test_a_label_is_written_one_way_wherever_it_is_shown(label):
    r = synthetic(-100, -5)
    _uncompared(r)
    claim0(r)["conditions"]["geography"] = "Wales"
    r.analysis["pe_estimates"][0]["label"] = label
    assert errors_of(r) == []
    beside = cmp.review_sheet(r, POLICY)[0]["beside"]
    (estimate,) = _preamble(r, "estimate")
    for line in (beside, estimate):
        assert json.dumps(label) in line and "\n" not in line


def test_a_convention_a_comparison_would_refuse():
    contradictory = "positive = yield (a cost to the Exchequer)"
    r = synthetic(-100, -100)
    claim0(r)["conditions"]["sign_convention"] = contradictory
    assert any("sign convention" in e for e in errors_of(r))
    _uncompared(r)
    claim0(r)["conditions"]["geography"] = "Wales"
    assert errors_of(r) == []

    def marked():
        return [m for m in cmp.review_sheet(r, POLICY)[0]["marks"] if "convention" in m]

    assert marked() == ["Check the sign convention. A comparison would refuse it."]
    claim0(r)["conditions"]["sign_convention"] = "positive = yield"
    assert marked() == []
    # a level has no direction, so its note is only printed
    claim0(r)["conditions"]["sign_convention"] = contradictory
    claim0(r)["metric"] = "poverty_rate"
    assert marked() == []


def test_only_a_near_estimate_marks_an_uncompared_claim():
    r = synthetic(-100, -100)
    _uncompared(r)
    c = claim0(r)

    def marked():
        return any("nearby" in m for m in cmp.review_sheet(r, POLICY)[0]["marks"])

    assert marked()
    c["conditions"]["geography"] = "Wales"
    assert marked()
    c["conditions"]["prices"] = "unstated"
    assert not marked()
    c["conditions"]["statistic"] = "median"
    assert not marked()


def test_a_window_total_may_sit_beside_another():
    r = _cumulative_record()
    assert claim0(r).get("compare_to") is None
    assert errors_of(r) == []
    for kind in ("point", "central"):
        claim0(r)["value_kind"] = kind
        assert errors_of(r), kind


@pytest.mark.parametrize(
    "words, field, right",
    [
        ("£575 in today's prices", "prices", "real"),
        ("£575 in 2025-26 prices", "prices", "real"),
        ("£575 in real terms", "prices", "real"),
        ("£575 after behavioural responses", "basis", "post_behavioural"),
        ("£575 after behavioral responses", "basis", "post_behavioural"),
        ("£575 on a dynamic basis", "basis", "post_behavioural"),
        ("£575 in constant prices", "prices", "real"),
        ("£575 in constant dollars", "prices", "real"),
        ("£575, inflation-adjusted", "prices", "real"),
        ("£575 adjusted for inflation", "prices", "real"),
        ("a median gain of £575", "statistic", "median"),
    ],
)
def test_words_that_contradict_a_label_are_marked(words, field, right):
    r = synthetic(575, 575)
    claim0(r).update(value_raw="£575", quote=words)
    assert any(f"Check {field}" in m for m in cmp.review_sheet(r, POLICY)[0]["marks"])
    claim0(r)["conditions"][field] = right
    assert not cmp._label_cues(claim0(r))


@pytest.mark.parametrize("unit", ["percent", "share", "gbp", "gbp_per_household"])
def test_a_default_is_shown_and_checked_for_any_unit(unit):
    r = synthetic(3, 3)
    c = claim0(r)
    for row in (c, r.analysis["pe_estimates"][0]):
        row["unit_concept"] = unit
    c["quote"] = "Typical incomes rise by 3 in real terms"
    labels, theirs = _labels(r)
    for default in ("prices cash (not stated)", "statistic mean (not stated)"):
        assert default in labels and default in theirs
    assert [m.split()[1] for m in cmp._label_cues(c)] == ["prices", "statistic"]


def test_a_median_staged_as_a_mean_is_marked():
    r = synthetic(575, 575)
    c = claim0(r)
    c.update(value_raw="£575", quote="£575 for a typical family")
    assert cmp._label_cues(c) == ["Check statistic 'mean' against 'typical'."]
    c["conditions"]["statistic"] = "median"
    assert not cmp._label_cues(c)


@pytest.mark.parametrize(
    "words",
    ["a year", "per year", "each year", "every year", "per annum", "p.a."]
    + ["annually", "yearly"],
)
def test_a_yearly_word_qualifies_a_window_total(words):
    r = synthetic(575, 575)
    claim0(r).update(value_raw="£575", quote=f"£575 {words}")
    assert cmp.review_sheet(r, POLICY)[0]["marks"] == []
    claim0(r)["conditions"]["window"] = "2026-2028"
    marks = cmp.review_sheet(r, POLICY)[0]["marks"]
    assert any(words.rstrip(".") in m for m in marks)


def test_sheet_headings_and_cells():
    r = synthetic(575, 575)
    c = claim0(r)
    c.update(quote="£ million | " + "2018 | " * 30 + "575")
    line = cmp.review_sheet(r, POLICY)[0]
    assert "£ million" in line["printed"] and "«575»" in line["printed"]
    assert any("scale" in mark for mark in line["marks"])
    c.update(quote="up to 300 | 575 | 600 weekly")
    assert not cmp.review_sheet(r, POLICY)[0]["marks"]


def test_sheet_each_claim_and_counterpart(monkeypatch, capsys):
    r = childcare()
    sheet = cmp.review_sheet(r, POLICY)
    assert [e["key"] for e in sheet] == [c["key"] for c in r.claims]
    for entry, c in zip(sheet, r.claims):
        assert "«" in entry["printed"]
        assert c["value_kind"] in entry["stored"]
        assert "fiscal_year" in entry["stored"]
        if c.get("nearest_estimate"):
            assert c["nearest_estimate"] in entry["beside"]
            assert c["pe_missing"] in entry["beside"]
    monkeypatch.setattr(cmp, "load_analysis", lambda _: r)
    assert cmp._main(["check", r.name]) == 0
    out = capsys.readouterr().out
    assert f"22 claims, {sum(bool(e['marks']) for e in sheet)} marked" in out
    assert [
        line.strip()
        for line in out.splitlines()
        if line.startswith("  ") and not line.startswith("    ")
    ] == [e["key"] for e in sorted(sheet, key=lambda e: not e["marks"])]


def test_sheet_conventions_and_quote():
    r = synthetic(300e6, 300e6)
    c = claim0(r)
    c.update(
        quote="Removing the cap would reduce the depth of poverty for 300,000 children at a cost of £300 million.",
        value_raw="£300 million",
        normalization="GBP m x 1e6 -> GBP",
    )
    e = r.analysis["pe_estimates"][0]
    e["conditions"]["sign_convention"] = "positive = yield (Table 1)"
    c["compare_to"]["reason"] = "This is the headline estimate."
    assert errors_of(r) == []
    entry = cmp.review_sheet(r, POLICY)[0]
    assert EXCHEQUER in entry["stored"] and "300,000,000" in entry["stored"]
    assert "positive = yield (Table 1)" in entry["beside"] and "0.0%" in entry["beside"]
    assert "cost of «£300 million»" in entry["printed"]
    assert "GBP m x 1e6 -> GBP" in entry["stored"]
    assert any("headline" in mark for mark in entry["marks"])


@pytest.mark.parametrize(
    "label", ["period", "time_basis", "window", "geography", "unit_concept"]
)
def test_sheet_rival_labels(label):
    r = synthetic(-100, -100)
    e = _variant(r, -300)
    if label == "period":
        e.update(period=2029)
        e["conditions"]["fy"] = "2028-29"
    elif label == "time_basis":
        e["conditions"].pop("fy")
        e.update(time_basis="annual")
    elif label == "window":
        e["conditions"].pop("fy")
        e["conditions"].update(window="2026-2028", window_kind="total")
    elif label == "unit_concept":
        e.update(unit_concept="usd")
    else:
        e["conditions"]["geography"] = "Wales"
    assert errors_of(r) == []
    also = cmp.review_sheet(r, POLICY)[0]["also"]
    assert "variant" in also and label in also
    # pounds and dollars have no gap between them
    title = "no gap to measure" if label == "unit_concept" else "over the threshold"
    assert also.startswith(title)


@pytest.mark.parametrize(
    "ours, theirs, rivals",
    [
        ("share", "percent", {10: False, 12: False, 13: True, 0.1: True}),
        ("percent", "share", {0.1: False, 0.12: False, 0.13: True, 10: True}),
    ],
)
def test_a_rival_is_measured_in_the_claims_unit(ours, theirs, rivals):
    how = {"share": "percent / 100 -> fraction", "percent": "percent as printed"}
    value = {"share": 0.1, "percent": 10}[ours]
    r = synthetic(value, value)
    c, e = claim0(r), r.analysis["pe_estimates"][0]
    for row in (c, e):
        row.update(metric="poverty_rate", unit_concept=ours)
    c.update(value_raw="10%", quote="Poverty rate 10%", normalization=how[ours])
    rival = _variant(r, value)
    rival["unit_concept"] = theirs
    for size, over in rivals.items():
        rival.update(value=size, value_raw=str(size))
        assert errors_of(r) == []
        also = cmp.review_sheet(r, POLICY)[0]["also"]
        assert (also is not None) is over, size
        assert not over or also.startswith("over the threshold: 1 apart only in unit")


def test_a_rival_with_another_sense_has_no_gap():
    r = synthetic(-100, -100)
    rival = _variant(r, 100)
    rival["metric"] = "benefit_cost_change"
    also = cmp.review_sheet(r, POLICY)[0]["also"]
    assert also == "no gap to measure: 1 apart only in metric (variant)"
    # both are yield to the Exchequer, so the gap is measured
    rival["metric"] = "revenue_change"
    rival["period"] = 2029
    assert "over the threshold" in cmp.review_sheet(r, POLICY)[0]["also"]


def test_an_estimate_two_labels_away_is_no_rival():
    r = synthetic(-100, -100)
    rival = _variant(r, -500)
    rival["period"] = 2029
    assert "over the threshold" in cmp.review_sheet(r, POLICY)[0]["also"]
    rival["metric"] = "benefit_cost_change"
    assert cmp.review_sheet(r, POLICY)[0]["also"] is None


def test_a_chart_reading_may_not_flip_a_bare_label():
    r = synthetic(-434, -434)
    c = claim0(r)
    c.update(
        quote="Impact 434 | 500",
        value_raw="434",
        value_kind="approx_chart_reading",
        note="Read by eye off gridlines.",
        reading={"value": "-434", "reason": WHY},
    )
    c["publication"]["locator"] = "Figure 2"
    assert any("other sign or another scale" in e for e in errors_of(r))
    c["reading"]["value"] = "£434"
    c.update(quote="Net effect: −434¹", value_raw="£434", value=434)
    c.pop("reading")
    assert any("other sign or another scale" in e for e in errors_of(r))


def test_the_sheet_names_the_source_apart_from_who_found_it():
    r = synthetic(100, 100)
    claim0(r).update(source="ifs", found_by="open_search")
    source = cmp.review_sheet(r, POLICY)[0]["source"]
    assert "source ifs" in source and "by open_search" in source


def test_a_metric_with_no_orientation_is_not_marked_for_its_convention():
    r = synthetic(-100, -100)
    _uncompared(r)
    claim0(r)["conditions"]["sign_convention"] = "positive = whatever the source says"
    assert any("convention" in m for m in cmp.review_sheet(r, POLICY)[0]["marks"])
    claim0(r)["metric"] = "poverty_rate"
    assert not any("convention" in m for m in cmp.review_sheet(r, POLICY)[0]["marks"])


def test_every_place_the_figure_is_printed_is_marked():
    r = synthetic(100, 100)
    c = claim0(r)
    c.update(value_raw="£100", source_column="2028")
    c["quote"] = "Net impact 2027: −£100 | 2028: £100"
    assert errors_of(r) == []
    entry = cmp.review_sheet(r, POLICY)[0]
    assert entry["printed"].count("«£100»") == 2
    assert 'column "2028"' in entry["source"]
    assert any("sign" in m for m in entry["marks"])


def test_sheet_names_three_rivals_and_counts_the_rest():
    r = synthetic(-100, -100)
    e = _variant(r, -300)
    for n in range(4):
        other = copy.deepcopy(e)
        other["key"] = f"pe_state_{n}"
        other["provenance"]["field"] = f"state_{n}"
        other["conditions"]["geography"] = f"State {n}"
        r.analysis["pe_estimates"].append(other)
    r.analysis["pe_estimates"].remove(e)
    assert errors_of(r) == []
    also = cmp.review_sheet(r, POLICY)[0]["also"]
    assert "4 apart only in geography" in also
    assert "pe_state_2, …" in also and "pe_state_3" not in also


def test_sheet_range_rivals():
    r = _range_pair(200.0, 100.0, 300.0)
    e = _variant(r, 600.0)
    e["conditions"]["program"] = "other"
    assert errors_of(r) == []
    assert all("variant" in entry["also"] for entry in cmp.review_sheet(r, POLICY))
    r.analysis["pe_estimates"][0].update(value=100.0, value_raw="100.0")
    e.update(value=300.0, value_raw="300.0")
    assert not any(entry["also"] for entry in cmp.review_sheet(r, POLICY))


def test_sheet_uncompared_place():
    r = synthetic(-100, -5)
    c = claim0(r)
    c["conditions"]["geography"] = "Wales"
    c.update(
        compare_to=None,
        nearest_estimate="pe_cost_fy2027",
        pe_missing="PolicyEngine publishes no estimate for Wales.",
    )
    r.annotations.append(note("place", [c["key"]], "concept_mismatch"))
    assert errors_of(r) == []
    entry = cmp.review_sheet(r, POLICY)[0]
    assert entry["marks"] and "Wales" in entry["stored"]
    assert all(
        word in entry["beside"]
        for word in ["geography", "Wales", "-100", "pe_cost_fy2027", c["pe_missing"]]
    )


def test_mismatch_unit_in_feed(tmp_path, monkeypatch):
    r = synthetic(12, 0.1)
    c = claim0(r)
    c.update(
        metric="poverty_rate",
        unit_concept="share",
        value_raw="10%",
        quote="Poverty rate 10%",
        normalization="percent / 100 -> fraction",
        compare_to=None,
        nearest_estimate="pe_cost_fy2027",
        pe_missing="The estimate gives percent.",
    )
    e = r.analysis["pe_estimates"][0]
    e.update(metric="poverty_rate", unit_concept="percent")
    for row in [c, e]:
        row["conditions"]["geography"] = "Wales"
    old = copy.deepcopy(e)
    old.update(superseded_on="2026-10-21")
    old["provenance"].update(computed_at="2026-10-19", dataset="older")
    r.analysis["superseded_estimates"] = [old]
    r.annotations.append(note("units", [c["key"]], "concept_mismatch"))
    assert errors_of(r) == []
    (tmp_path / r.name).mkdir()
    monkeypatch.setattr(cmp, "load_analysis", lambda _: r)
    scores, results, _ = ingest_analysis_comparables.stage(tmp_path)
    for res in results:
        construction = json.loads(res.pe_construction)
        assert construction["unit_concept"] == "percent"
        assert construction["geography"] == "Wales"
    db = ScorecardDB(tmp_path / "mismatch.db")
    db.upsert_scores(scores)
    db.add_results(results)
    db.close()
    path = tmp_path / "out.json"
    export_populations.export(tmp_path / "mismatch.db", path)
    row = json.loads(path.read_text())["rows"][0]
    assert row["value_kind"] == "share" and row["external_value"] == 0.1
    for result in [row["latest"], *row["results"]]:
        assert result["value_kind"] == result["unit_concept"] == "percent"
        assert result["value"] == 12 and "ratio" not in result


def test_sheet_sorted_blocks(capsys, monkeypatch):
    r = _range_pair(150, 100, 250)
    for claim in r.claims:
        claim["quote"] = "Cost " + claim["value_raw"]
    r.claims[1]["range_reason"] = "These are the high and low scenarios."
    monkeypatch.setattr(cmp, "load_analysis", lambda _: r)
    assert cmp._main(["check", r.name]) == 0
    out = capsys.readouterr().out
    assert "2 claims, 1 marked" in out
    assert out.index(r.claims[1]["key"]) < out.index(r.claims[0]["key"])
    assert out.count("range gap +0.0%") == 2


def test_ratio_cannot_change_unit():
    r = synthetic(0.25, 0.25)
    c = claim0(r)
    for row in (c, r.analysis["pe_estimates"][0]):
        row.update(metric="poverty_rate", unit_concept="percent")
    c.update(
        quote="one in four",
        value_raw="one in four",
        reading={"value": "0.25", "reason": WHY},
    )
    assert any("proportion" in e for e in errors_of(r))
    c.update(value=25, normalization="fraction x 100 -> percent")
    r.analysis["pe_estimates"][0].update(value=25, value_raw="25")
    assert errors_of(r) == []


def test_sheet_window_and_percentage_points():
    r = _cumulative_record()
    c = claim0(r)
    c.update(unit_concept="percentage_points", value=-3.4)
    stored = cmp.review_sheet(r, POLICY)[0]["stored"]
    assert all(
        word in stored
        for word in (
            "-3.4 percentage_points",
            "2026-2035 annual",
            "total",
            "cumulative",
        )
    )


@pytest.mark.parametrize("chart", [False, True])
def test_percentage_points_survive_a_reading(chart):
    r = synthetic(3.4, 3.4)
    c = claim0(r)
    for row in (c, r.analysis["pe_estimates"][0]):
        row.update(metric="poverty_rate_change", unit_concept="percent")
        row["conditions"]["sign_convention"] = "positive = increase in poverty"
    c.update(quote="Change (3.4pp)", normalization="percent as printed")
    if chart:
        c.update(
            value_kind="approx_chart_reading",
            value_raw="3.4%",
            note="Read by eye off gridlines.",
        )
        c["publication"]["locator"] = "Figure 2"
    else:
        c.update(value_raw="(3.4pp)", reading={"value": "3.4%", "reason": WHY})
    assert any("scale" in e for e in errors_of(r))
    for row in (c, r.analysis["pe_estimates"][0]):
        row["unit_concept"] = "percentage_points"
    if chart:
        c["value_raw"] = "3.4pp"
    else:
        c["reading"]["value"] = "3.4pp"
    assert errors_of(r) == []


def test_long_opposite_convention():
    r = synthetic(-100, 100)
    c = claim0(r)
    c["conditions"]["sign_convention"] = (
        "positive = cost (a yield to the Exchequer over five years)"
    )
    assert any("turn the convention" in e for e in errors_of(r))
    c["conditions"]["sign_convention"] = (
        "positive = cost (the source shows this over five years)"
    )
    assert errors_of(r) == []

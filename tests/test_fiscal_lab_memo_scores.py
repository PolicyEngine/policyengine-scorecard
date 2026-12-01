"""Fiscal Lab Memo Bill Scores: extract, statuses and ingest gates."""

from __future__ import annotations

import copy
import errno
import functools
import hashlib
import importlib.util
import io
import json
import os
import sqlite3
import subprocess
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from scorecard_db import (
    CalibrationRelationship,
    ComparisonStatus,
    Metric,
    PEResult,
    ScorecardDB,
    TimeBasis,
    UnitConcept,
    signs,
)
from scorecard_db import ingest_fiscal_lab as mod
from scorecard_db.harvest import REPO

ADAPTER_PATH = mod.SOURCE_DIR / "adapter.py"
RAW_DASHBOARD = mod.SOURCE_DIR / "raw" / "dashboard.html"
COMMITTED = {"adapter.py", "source.json", "pe_status.json", "NOTES.md"}
RANGE_ROUNDED = {
    "H_J_Res_189",
    "H_R_3521",
    "H_R_5343",
    "H_R_7920",
    "H_R_7961",
    "S_1096",
}
# sha256 of the 248 total claims' ids, sorted and joined by newlines, as main
# staged them before the single-year claims (cfc22f95). Adding the years
# must leave every total's id where it was.
TOTAL_IDS_SHA256 = "8cedd4ed8afd7e6514913f68be105aa48fa05ef5a43b17bd5f63a03760454024"
# The policyengine-us 2.2.2 source the statuses were judged against; set
# FISCAL_LAB_PE_SOURCE to check pe_paths locally (CI has no copy).
PE_SOURCE = os.environ.get("FISCAL_LAB_PE_SOURCE")


@functools.cache
def _adapter():
    spec = importlib.util.spec_from_file_location("fiscal_lab_adapter", ADAPTER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def payload():
    return mod.load_extract()


@pytest.fixture(scope="module")
def status(payload):
    return mod.load_pe_status({r["slug"] for r in payload["bills"]})


@pytest.fixture(scope="module")
def scores():
    return mod.stage_scores()


def test_pinned_hashes_and_census(payload, status):
    assert _sha256(mod.EXTRACT_PATH) == mod.EXTRACT_SHA256
    assert _sha256(mod.PE_STATUS_PATH) == mod.PE_STATUS_SHA256
    bills = payload["bills"]
    assert len(bills) == 110
    assert sum(r["low"] is not None for r in bills) == 69
    assert Counter(r["kind"] for r in bills) == {
        "bill": 102,
        "proposal": 7,
        "resolution": 1,
    }
    assert Counter(r["effect"] for r in bills) == {
        "adds to deficits": 57,
        "no significant effect": 42,
        "reduces deficits": 11,
    }
    assert set(status["bills"]) == {r["slug"] for r in bills}
    assert Counter((e["status"], e["scope"]) for e in status["bills"].values()) == {
        ("not_computed", "partial"): 9,
        ("pe_gap", "none"): 92,
        ("pe_gap", "partial"): 9,
    }


def test_no_raw_fiscal_lab_file_is_tracked():
    """The terms allow links and short excerpts: the page, the CSV and the
    announcement are recorded by hash in source.json and never committed."""
    try:
        tracked = subprocess.run(
            ["git", "ls-files", "--", str(mod.SOURCE_DIR)],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    names = {p.split("/", 2)[2] for p in tracked}
    assert names <= COMMITTED, sorted(names - COMMITTED)
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", str(RAW_DASHBOARD)], cwd=REPO, check=False
    ).returncode
    assert ignored == 0, "raw/ must stay git-ignored"
    source = mod.load_source()
    assert {r["id"] for r in source["raw"]} >= {
        "dashboard_20261125",
        "csv_20261125",
        "dashboard_20261121",
        "announcement",
        "terms",
    }
    assert all(r["stored_in_repo"] is False for r in source["raw"])


def test_extract_carries_only_identifiers_labels_values_and_links(payload):
    allowed = set(mod._ROW_FIELDS) | {"superseded", "range_rounded"}
    for row in payload["bills"]:
        assert set(row) <= allowed
        assert row["url"].startswith("https://fiscallab.org/")
        assert row["url"].endswith("#" + row["slug"])
    superseded = [r["slug"] for r in payload["bills"] if "superseded" in r]
    assert superseded == ["H_R_4849"]
    rounded = {r["slug"] for r in payload["bills"] if r.get("range_rounded")}
    assert rounded == RANGE_ROUNDED == _adapter().RANGE_ROUNDED
    figures = sum(
        1
        + 2 * (r["low"] is not None)
        + len(r["annual"])
        + len(r.get("superseded", {}).keys() & {"central", "low", "high"})
        for r in payload["bills"]
    )
    assert figures == 1351


def test_extract_is_tied_to_the_page_source_json_pins(payload, scores):
    page = {r["id"]: r for r in mod.load_source()["raw"]}[mod.SOURCE_PIN]
    assert payload["source_sha256"] == page["sha256"]
    assert payload["build"] == page["build"]
    assert {s.publication["source_sha256"] for s in scores} == {page["sha256"]}


def test_rounded_ranges_carry_a_note_on_their_low_and_high_claims(scores):
    for s in scores:
        slug = s.publication["url"].rsplit("#", 1)[1]
        noted = "range_note" in s.publication
        assert noted == (
            slug in RANGE_ROUNDED and s.conditions["scenario"] != "central"
        )
        assert s.publication.get("range_rounded", False) is noted
        # the app shows source_column; the claim id does not hash it
        assert ("rounded by Fiscal Lab" in s.source_column) is noted


def test_rebuild_from_the_fetched_page_matches_the_extract():
    if not RAW_DASHBOARD.exists():
        pytest.skip(
            "raw/dashboard.html is never committed, so CI never runs this "
            "rebuild; run `adapter.py fetch` to check it locally"
        )
    adapter = _adapter()
    assert (
        _sha256(RAW_DASHBOARD)
        == adapter.pin(adapter.load_source(), "dashboard_20261125")["sha256"]
    )
    rebuilt = adapter.render(adapter.build(RAW_DASHBOARD, None))
    assert rebuilt == mod.EXTRACT_PATH.read_text()


def _totals(scores):
    return [s for s in scores if s.period_start is not None]


def _years(scores):
    return [s for s in scores if s.period_start is None]


def test_claim_mapping(scores, payload):
    assert len(scores) == mod.N_CLAIMS == 1348
    assert len({s.claim_id() for s in scores}) == 1348
    totals, years = _totals(scores), _years(scores)
    assert len(totals) == mod.N_TOTALS == 248
    assert Counter(s.conditions["scenario"] for s in totals) == {
        "central": 110,
        "low": 69,
        "high": 69,
    }
    assert len(years) == 1100
    by_url = {r["url"]: r for r in payload["bills"]}
    for s in scores:
        row = by_url[s.publication["url"]]
        scenario = s.conditions["scenario"]
        assert s.source == "fiscal_lab"
        assert s.metric is Metric.PRIMARY_DEFICIT_CHANGE
        assert s.unit_concept is UnitConcept.USD
        assert s.time_basis is TimeBasis.FISCAL_YEAR
        assert s.calibration_relationship is CalibrationRelationship.HELD_OUT
        assert s.reform.baseline is None
        assert s.publication["publish_without_result"] is True
        assert s.publication["registry"] == mod.REGISTRY_MARK
        assert s.reform.reform["policy"] == mod.policy_slug(row["slug"])
        if s.period_start is not None:
            assert (s.period, s.period_start, s.period_end) == (2036, 2027, 2036)
            assert s.conditions["window_kind"] == "total"
            assert s.value == float(Decimal(row[scenario]) * 10**9)
        else:
            assert 2027 <= s.period <= 2036 and s.period_end is None
            assert "window_kind" not in s.conditions and scenario == "central"
            assert s.value == float(Decimal(row["annual"][f"FY{s.period}"]) * 10**9)


def test_the_totals_keep_the_ids_main_gave_them(scores):
    ids = sorted(s.claim_id() for s in _totals(scores))
    assert hashlib.sha256("\n".join(ids).encode()).hexdigest() == TOTAL_IDS_SHA256


def test_each_bill_has_its_central_path_beside_its_total(scores, payload):
    """Ten single-year claims per bill, FY2027 to FY2036, each sharing the
    central total's reform and conditions less window_kind, as PWBM, JCT
    and NZ Treasury stage theirs. The years add exactly to the total."""
    central = {
        s.publication["url"]: s
        for s in _totals(scores)
        if s.conditions["scenario"] == "central"
    }
    path = {}
    for s in _years(scores):
        path.setdefault(s.publication["url"], []).append(s)
    assert set(path) == set(central) == {r["url"] for r in payload["bills"]}
    for row in payload["bills"]:
        total, years = central[row["url"]], path[row["url"]]
        assert [s.period for s in years] == list(range(2027, 2037))
        assert all(s.reform.key() == total.reform.key() for s in years)
        bare = {k: v for k, v in total.conditions.items() if k != "window_kind"}
        assert all(s.conditions == bare for s in years)
        printed = [Decimal(s.publication["value_verbatim"].split()[0]) for s in years]
        assert sum(printed) == Decimal(row["central"])
        assert printed == [Decimal(v) for v in row["annual"].values()]


def test_a_year_says_what_it_is_and_carries_no_range_or_release(scores, payload):
    """A year carries the ten-year label as ten_year_effect, never as its own
    effect: a $0 year can sit on a bill that adds to deficits. H.R. 4849's
    years say in the fields the feed exports (window, source_column) that
    they are the revised build's."""
    effect = {
        s.publication["url"]: s.publication["effect"]
        for s in _totals(scores)
        if s.conditions["scenario"] == "central"
    }
    zero_years_on_a_moving_bill = 0
    for s in _years(scores):
        pub = s.publication
        slug = pub["url"].rsplit("#", 1)[1]
        revised = slug in mod.SUPERSEDED_SLUGS
        printed = pub["value_verbatim"].split()[0]
        assert pub["window"] == (
            mod.REVISED_WINDOW.format(year=s.period) if revised else f"FY{s.period}"
        )
        assert pub["scenario"] == "central"
        assert pub["scope_note"] == mod._YEAR_SCOPE
        assert "no low or high case by year" in pub["scope_note"]
        assert "effect" not in pub
        assert pub["ten_year_effect"] == effect[pub["url"]]
        vintage = (
            f"; {payload['build']} build, revised after the release" if revised else ""
        )
        assert s.source_column == (
            f"FY{s.period}, central case: {printed} ($bn{vintage})"
        )
        assert not pub.keys() & {"superseded", "range_rounded", "range_note"}
        assert ("path_note" in pub) == revised
        if Decimal(printed) == 0 and pub["ten_year_effect"] != "no significant effect":
            zero_years_on_a_moving_bill += 1
    # the case round 1 found: $0 years on bills whose total moves deficits
    assert zero_years_on_a_moving_bill > 0
    for s in _totals(scores):
        assert s.publication["window"] == "FY2027-2036"
        assert s.publication["scope_note"] == mod._TOTAL_SCOPE
        assert "ten_year_effect" not in s.publication
        assert "path_note" not in s.publication


def test_the_scope_notes_claim_only_what_every_page_shows():
    """Every bill's page shows interest in its glance table; spending
    subject to appropriation is shown on only some, so the notes say only
    that the figure leaves it out."""
    for note in (mod._TOTAL_SCOPE, mod._YEAR_SCOPE):
        assert "Interest, which the page shows separately" in note
        assert "neither is spending subject to appropriation" in note
        assert "shown separately" not in note


def test_only_the_central_case_has_a_path(payload, status):
    row = payload["bills"][0]
    source = mod.load_source()
    entry = status["bills"][row["slug"]]
    with pytest.raises(ValueError, match="central case only"):
        mod._publication(row, "low", entry, payload, source, year=2027)


def test_sign_reads_as_policyengine_orientation(scores):
    for s in scores[:3]:
        relation, basis = signs.classify(
            {
                "metric": s.metric.value,
                "conditions": s.conditions,
                "latest": {"annotations": []},
                "country": "US",
                "source": s.source,
            }
        )
        assert (relation, basis) == (signs.SAME, "stated:borrowing:same")


def test_comparison_bills_stay_not_computed(status):
    for slug in mod.COMPARISON_BILLS:
        entry = status["bills"][slug]
        assert entry["status"] == "not_computed"
        assert mod.COMPARISON_REPO in entry["counterpart"]


def test_ingest_writes_claims_gap_rows_and_no_values(tmp_path, monkeypatch, status):
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    summary = mod.ingest(path)
    gaps = {s for s, e in status["bills"].items() if e["status"] == "pe_gap"}
    db = ScorecardDB(path)
    try:
        assert db.unregistered_baselines() == []
        n = db.conn.execute(
            "SELECT COUNT(*) FROM external_scores WHERE source = 'fiscal_lab'"
        ).fetchone()[0]
        assert n == summary["claims"] == 1348
        results = db.conn.execute(
            "SELECT status, computed_value, run_id, pe_construction FROM pe_results"
        ).fetchall()
        assert {r["status"] for r in results} <= {ComparisonStatus.PE_GAP.value}
        assert all(r["computed_value"] is None for r in results)
        assert {r["pe_construction"].rsplit(":", 1)[1] for r in results} == gaps
        assert db.conn.execute("SELECT COUNT(*) FROM diagnoses").fetchone()[0] == 0
        lane = db.conn.execute(
            "SELECT stage, detail FROM lanes WHERE lane = ?", (mod.LANE_ID,)
        ).fetchone()
        assert lane["stage"] == "ingested" == summary["lane_stage"]
        assert "none computed" in lane["detail"]
        assert summary["computed_claims"] == 0
        first = db.conn.execute(
            "SELECT claim_id, value, publication FROM external_scores ORDER BY 1"
        ).fetchall()
    finally:
        db.close()
    assert mod.ingest(path) == summary
    db = ScorecardDB(path)
    try:
        again = db.conn.execute(
            "SELECT claim_id, value, publication FROM external_scores ORDER BY 1"
        ).fetchall()
        assert [tuple(r) for r in again] == [tuple(r) for r in first]
        assert (
            db.conn.execute("SELECT COUNT(*) FROM pe_results").fetchone()[0]
            == summary["pe_gap_results"]
        )
    finally:
        db.close()


def test_feed_shows_every_claim_before_any_result(tmp_path, monkeypatch):
    from scorecard_db.export_populations import export

    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    db_path = tmp_path / "scorecard.db"
    out = tmp_path / "populations.json"
    mod.ingest(db_path)
    stats = export(db_path, out_path=out, built="2026-11-26")
    feed = json.loads(out.read_text())
    assert stats["rows"] == 1348
    assert feed["summary"]["by_source"] == {"fiscal_lab": 1348}
    assert sum(row["window"] == "FY2027-2036" for row in feed["rows"]) == 248
    # H.R. 4849's years say in the exported window that they are the
    # revised build's; the feed carries no path_note
    years = range(2027, 2037)
    assert Counter(
        row["window"] for row in feed["rows"] if row["period_start"] is None
    ) == {
        **{f"FY{year}": 109 for year in years},
        **{mod.REVISED_WINDOW.format(year=year): 1 for year in years},
    }
    revised = [r for r in feed["rows"] if "(revised build)" in r["window"]]
    assert {r["url"].rsplit("#", 1)[1] for r in revised} == set(mod.SUPERSEDED_SLUGS)
    assert all("revised after the release" in r["source_column"] for r in revised)
    assert set(feed["summary"]["by_latest_status"]) == {"not_computed", "pe_gap"}
    assert "Claims without a recorded result" in feed["note"]
    assert all(
        bool(row["results"]) == (row["latest"]["status_effective"] == "pe_gap")
        for row in feed["rows"]
    )
    assert all(row["latest"]["value"] is None for row in feed["rows"])
    assert all(row["url"].startswith("https://fiscallab.org/") for row in feed["rows"])


# Mutation gates: a single changed cell must fail validation.


def _mutate(payload, fn):
    bad = copy.deepcopy(payload)
    fn(bad)
    with pytest.raises(ValueError):
        mod.validate_extract(bad, mod.load_source())


def _row(p, slug):
    return next(r for r in p["bills"] if r["slug"] == slug)


def test_validation_rejects_drift(payload):
    def flip_effect(p):
        row = next(r for r in p["bills"] if r["effect"] == "adds to deficits")
        row["effect"] = "reduces deficits"

    def unbracket(p):
        row = next(r for r in p["bills"] if r["low"] is not None)
        row["low"] = str(Decimal(row["central"]) + 1)

    def extra_field(p):
        p["bills"][0]["summary"] = "prose"

    def drop_bill(p):
        p["bills"].pop()

    def relink(p):
        p["bills"][0]["url"] = "https://example.org/"

    def blank_title(p):
        p["bills"][0]["title"] = " "

    def blank_model(p):
        p["bills"][0]["models"] = [""]

    def relabel(p):
        row = next(r for r in p["bills"] if r["bill"] is not None)
        row["bill"] = "H.R. 1"

    def supersede_another(p):
        other = next(r for r in p["bills"] if r["slug"] != "H_R_4849" and r["low"])
        other["superseded"] = copy.deepcopy(_row(p, "H_R_4849")["superseded"])

    def bad_superseded_value(p):
        _row(p, "H_R_4849")["superseded"]["central"] = "2008.1"

    def rebuild(p):
        p["build"] = "November 21, 2026"

    def repin(p):
        p["source_sha256"] = "0" * 64

    def reunit(p):
        p["unit"] = "millions of dollars"

    def drop_congress(p):
        row = next(r for r in p["bills"] if r["version"] == "introduced")
        row["congress"] = None
        row["bill_url"] = None

    def round_a_point(p):
        row = next(r for r in p["bills"] if r["low"] is None)
        row["range_rounded"] = True

    def rekind(p):
        _row(p, "H_R_4849")["kind"] = "resolution"

    def trail_a_newline(p):
        # Decimal reads "70.736\n" as 70.736, so only the format check sees it
        row = _row(p, "H_R_4849")
        row["central"] += "\n"

    for fn in (
        flip_effect,
        unbracket,
        extra_field,
        drop_bill,
        relink,
        blank_title,
        blank_model,
        relabel,
        supersede_another,
        bad_superseded_value,
        rebuild,
        repin,
        reunit,
        drop_congress,
        round_a_point,
        rekind,
        trail_a_newline,
    ):
        _mutate(payload, fn)


def test_a_trailing_newline_is_refused_as_a_value(payload):
    bad = copy.deepcopy(payload)
    _row(bad, "H_R_4849")["central"] += "\n"
    with pytest.raises(ValueError, match="values must print as the CSV's 3 decimals"):
        mod.validate_extract(bad, mod.load_source())


@pytest.mark.parametrize("case", ["central", "low", "high"])
def test_a_trailing_newline_is_refused_as_a_released_value(payload, case):
    """The superseded check has its own fullmatch; the current values'
    tests cannot see it reverted (round 2)."""
    bad = copy.deepcopy(payload)
    _row(bad, "H_R_4849")["superseded"][case] += "\n"
    with pytest.raises(ValueError, match="superseded values must print as 3 decimals"):
        mod.validate_extract(bad, mod.load_source())


def _drop_a_year(row):
    row["annual"].pop("FY2036")


def _reorder_years(row):
    row["annual"] = dict(reversed(list(row["annual"].items())))


def _path_as_list(row):
    row["annual"] = list(row["annual"].values())


def _pad_a_year(row):
    # four decimals: the same number, so only the print check can catch it
    row["annual"]["FY2027"] += "0"


def _newline_a_year(row):
    row["annual"]["FY2027"] += "\n"


def _shift_a_year(row):
    row["annual"]["FY2030"] = (
        f"{Decimal(row['annual']['FY2030']) + Decimal('0.001'):.3f}"
    )


@pytest.mark.parametrize(
    "fn, message",
    [
        (_drop_a_year, "annual path must be FY2027-2036"),
        (_reorder_years, "annual path must be FY2027-2036"),
        (_path_as_list, "annual path must be FY2027-2036"),
        (_pad_a_year, "annual values must print as the CSV's 3 decimals"),
        (_newline_a_year, "annual values must print as the CSV's 3 decimals"),
        (_shift_a_year, "annual path does not add to the total"),
    ],
)
def test_each_annual_check_catches_its_own_drift(payload, fn, message):
    bad = copy.deepcopy(payload)
    fn(_row(bad, "H_R_4849"))
    with pytest.raises(ValueError, match=message):
        mod.validate_extract(bad, mod.load_source())


def test_status_validation_rejects_a_gap_without_a_reason(payload, status):
    slugs = {r["slug"] for r in payload["bills"]}
    bad = copy.deepcopy(status)
    gap = next(s for s, e in bad["bills"].items() if e["status"] == "pe_gap")
    bad["bills"][gap]["reason"] = " "
    with pytest.raises(ValueError):
        mod.validate_pe_status(bad, slugs)
    bad = copy.deepcopy(status)
    bad["bills"]["H_R_4849"]["status"] = "pe_gap"
    with pytest.raises(ValueError):
        mod.validate_pe_status(bad, slugs)
    bad = copy.deepcopy(status)
    bad["judged"] = "2026-11-25"
    with pytest.raises(ValueError):
        mod.validate_pe_status(bad, slugs)
    for quoted in (
        "costs $3 billion",
        "about 1.2B a year",
        "a 300 mn line",
        "4bn",
        "12B a year",
        "a 300M line",
        "4,000 dollars",
        "USD 4,000",
    ):
        bad = copy.deepcopy(status)
        bad["bills"][gap]["reason"] = f"PolicyEngine misses {quoted}."
        with pytest.raises(ValueError):
            mod.validate_pe_status(bad, slugs)


@pytest.mark.parametrize("name", ["340B", "H-1B", "Part B", "Title 42", "Sec. 71116"])
def test_program_names_are_not_read_as_dollar_figures(name):
    assert not mod._quotes_dollars(f"PolicyEngine has no {name} rule.")


def test_pe_paths_exist_in_the_judged_source(status):
    if not PE_SOURCE:
        pytest.skip(
            "set FISCAL_LAB_PE_SOURCE to the policyengine-us 2.2.2 source "
            "directory (the one holding policyengine_us/) to check pe_paths"
        )
    root = Path(PE_SOURCE)
    missing = sorted(
        (slug, path)
        for slug, entry in status["bills"].items()
        for path in entry["pe_paths"]
        if not (root / path).exists()
    )
    assert missing == []


# Refresh: a rerun prunes only stale claims, keeps other runs' attachments,
# leaves other registries alone and sets the lane the way the NZ ingest does.


_DEFAULT = object()


def _result(
    score, *, run_id="counterpart-run", status=None, when="2026-12-01", value=_DEFAULT
):
    if value is _DEFAULT:
        value = 1.0 if status is None else None
    return PEResult(
        claim_id=score.claim_id(),
        computed_value=value,
        status=status or ComparisonStatus.CONSTRUCTED,
        engine_version="test-engine",
        data_bundle="test-bundle",
        run_id=run_id,
        computed_at=when,
        baseline_key=score.reform.baseline_key(),
    )


def _count(db, table, claim_id):
    return db.conn.execute(
        f"SELECT COUNT(*) FROM {table} WHERE claim_id = ?", (claim_id,)
    ).fetchone()[0]


def _lane(db):
    return db.conn.execute(
        "SELECT stage, detail FROM lanes WHERE lane = ?", (mod.LANE_ID,)
    ).fetchone()


def test_refresh_prunes_stale_claims_and_keeps_other_attachments(
    tmp_path, monkeypatch, scores
):
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    mod.ingest(path)
    kept = next(s for s in scores if s.publication["url"].endswith("#H_R_4849"))
    stale = replace(
        kept,
        conditions={**kept.conditions, "scenario": "stale_scenario"},
        publication={**kept.publication, "name": "stale"},
    )
    other = replace(
        kept,
        source="other_source",
        publication={"registry": "other_registry", "name": "unrelated"},
    )
    db = ScorecardDB(path)
    db.upsert_scores([stale, other])
    db.add_results([_result(kept), _result(stale), _result(other)])
    for score in (kept, stale, other):
        db.diagnose(score.claim_id(), "vintage", "test")
    db.close()

    summary = mod.ingest(path)
    assert summary["computed_claims"] == 1
    assert summary["lane_stage"] == "computed"
    db = ScorecardDB(path)
    try:
        for table in ("external_scores", "pe_results", "diagnoses"):
            assert _count(db, table, kept.claim_id()) == 1
            assert _count(db, table, stale.claim_id()) == 0
            assert _count(db, table, other.claim_id()) == 1
        lane = _lane(db)
        assert lane["stage"] == "computed"
        assert "1 of 1348 claims computed" in lane["detail"]
    finally:
        db.close()


def test_a_rerun_binds_under_sqlites_oldest_variable_limit(
    tmp_path, monkeypatch, scores
):
    """SQLite before 3.32 caps a statement at 999 bound variables. A rerun
    keeps 1,348 claims and here also prunes 1,000 stale ones, so both
    deletes must go in chunks."""

    class Capped(ScorecardDB):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 999)

    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    monkeypatch.setattr(mod, "ScorecardDB", Capped)
    path = tmp_path / "scorecard.db"
    mod.ingest(path)
    kept = next(s for s in scores if s.publication["url"].endswith("#H_R_4849"))
    stale = [
        replace(kept, conditions={**kept.conditions, "scenario": f"stale_{i}"})
        for i in range(1000)
    ]
    db = Capped(path)
    db.upsert_scores(stale)
    db.close()
    summary = mod.ingest(path)
    assert summary["claims"] == 1348
    db = Capped(path)
    try:
        n = db.conn.execute(
            "SELECT COUNT(*) FROM external_scores WHERE source = 'fiscal_lab'"
        ).fetchone()[0]
        assert n == 1348
    finally:
        db.close()


def test_a_status_flip_removes_that_bills_gap_rows(tmp_path, monkeypatch, status):
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    mod.ingest(path)
    gap = next(
        s
        for s, e in status["bills"].items()
        if e["status"] == "pe_gap" and e["pe_paths"]
    )
    flipped = copy.deepcopy(status)
    flipped["bills"][gap].update(status="not_computed", scope="partial")
    monkeypatch.setattr(mod, "load_pe_status", lambda slugs, **k: flipped)

    def gap_rows_for(db, slug):
        return db.conn.execute(
            "SELECT COUNT(*) FROM pe_results WHERE pe_construction LIKE ?",
            (f"%:{slug}",),
        ).fetchone()[0]

    db = ScorecardDB(path)
    before = gap_rows_for(db, gap)
    db.close()
    assert before >= 1
    summary = mod.ingest(path)
    db = ScorecardDB(path)
    try:
        assert gap_rows_for(db, gap) == 0
        total = db.conn.execute("SELECT COUNT(*) FROM pe_results").fetchone()[0]
        assert total == summary["pe_gap_results"]
    finally:
        db.close()


def test_a_later_dated_reclassification_leaves_no_stale_gap(
    tmp_path, monkeypatch, status
):
    """A reclassification judged on a later date writes under a new run id.
    The rerun must replace the earlier run's gap rows too, so a bill moved
    to not_computed keeps no pe_gap row and the database matches a fresh
    ingest of the same classification."""
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    mod.ingest(path)
    gap = next(s for s, e in status["bills"].items() if e["status"] == "pe_gap")
    revised = copy.deepcopy(status)
    revised["bills"][gap].update(status="not_computed", scope="partial")
    revised["judged"] = "2026-12-05"
    monkeypatch.setattr(mod, "load_pe_status", lambda slugs, **k: revised)
    monkeypatch.setattr(mod, "STATUS_RUN_ID", mod.STATUS_RUN_PREFIX + "2026-12-05")
    monkeypatch.setattr(mod, "STATUS_COMPUTED_AT", "2026-12-05T00:00:00+00:00")
    rerun = mod.ingest(path)
    fresh_path = tmp_path / "fresh.db"
    fresh = mod.ingest(fresh_path)

    def results(p):
        db = ScorecardDB(p)
        try:
            return sorted(
                tuple(r)
                for r in db.conn.execute(
                    "SELECT claim_id, run_id, computed_at, status, pe_construction "
                    "FROM pe_results"
                )
            )
        finally:
            db.close()

    after = results(path)
    assert after == results(fresh_path)
    assert not [r for r in after if r[4].endswith(":" + gap)]
    assert {r[1] for r in after} == {mod.STATUS_RUN_PREFIX + "2026-12-05"}
    assert rerun["pe_gap_results"] == fresh["pe_gap_results"] == len(after)


_SHAPED = mod.STATUS_RUN_PREFIX + "2026-12-01"


@pytest.mark.parametrize(
    "run_id, result_status, value, bundle",
    [
        pytest.param(
            mod.STATUS_RUN_PREFIX + "counterpart-2026-12-01",
            ComparisonStatus.CONSTRUCTED,
            1.0,
            "test-bundle",
            id="run-id-word-then-date",
        ),
        pytest.param(
            mod.STATUS_RUN_PREFIX + "2026-12-01-counterpart",
            ComparisonStatus.CONSTRUCTED,
            1.0,
            "test-bundle",
            id="run-id-date-then-word",
        ),
        pytest.param(
            _SHAPED, ComparisonStatus.CONSTRUCTED, 1.0, "test-bundle", id="constructed"
        ),
        # Each case below differs from a classifier row in one column only,
        # so it pins that column's clause in the delete.
        pytest.param(
            _SHAPED, ComparisonStatus.PE_GAP, None, "test-bundle", id="other-bundle"
        ),
        pytest.param(
            _SHAPED,
            ComparisonStatus.NOT_COMPUTED,
            None,
            mod.NO_RUN_BUNDLE,
            id="other-status",
        ),
        pytest.param(
            _SHAPED, ComparisonStatus.PE_GAP, 1.0, mod.NO_RUN_BUNDLE, id="has-value"
        ),
        pytest.param(
            mod.STATUS_RUN_PREFIX + "2026-12-1",
            ComparisonStatus.PE_GAP,
            None,
            mod.NO_RUN_BUNDLE,
            id="other-run-id-shape",
        ),
        pytest.param(
            mod.STATUS_RUN_PREFIX + "2026-12-0x",
            ComparisonStatus.PE_GAP,
            None,
            mod.NO_RUN_BUNDLE,
            id="run-id-date-not-digits",
        ),
    ],
)
def test_a_rerun_keeps_a_counterpart_whose_run_id_shares_the_prefix(
    tmp_path, monkeypatch, scores, status, run_id, result_status, value, bundle
):
    """A rerun deletes only rows of the classifier's own shape: a valueless
    pe_gap under the "no run" bundle and a run id of the prefix and an ISO
    date. Another step's result survives whatever its run id, the
    classifier's exact run-id shape included, when any one of the other
    columns differs, and a row matching on every other column survives when
    its run id is off that shape."""
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    mod.ingest(path)
    score = _gap_score(scores, status)
    other = replace(
        _result(score, run_id=run_id, status=result_status, value=value),
        data_bundle=bundle,
    )
    db = ScorecardDB(path)
    try:
        db.add_results([other])
    finally:
        db.close()
    mod.ingest(path)
    db = ScorecardDB(path)
    try:
        rows = db.conn.execute(
            "SELECT run_id, status, computed_value, data_bundle FROM pe_results "
            "WHERE claim_id = ?",
            (score.claim_id(),),
        ).fetchall()
    finally:
        db.close()
    assert sorted(map(tuple, rows), key=repr) == sorted(
        [
            (mod.STATUS_RUN_ID, "pe_gap", None, mod.NO_RUN_BUNDLE),
            (run_id, result_status.value, value, bundle),
        ],
        key=repr,
    )


@pytest.mark.parametrize(
    "run_id",
    [
        mod.STATUS_RUN_PREFIX + "rerun",
        mod.STATUS_RUN_PREFIX + "2026-11-27",
        "fiscal-lab-pe-status-2026-11-26-b",
    ],
)
def test_a_status_run_id_off_the_rerun_pattern_is_refused(
    tmp_path, monkeypatch, run_id
):
    """A run id the rerun delete would not find, or one off the stamp's
    date, is refused before anything is written."""
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    monkeypatch.setattr(mod, "STATUS_RUN_ID", run_id)
    path = tmp_path / "scorecard.db"
    with pytest.raises(ValueError, match="status run id"):
        mod.ingest(path)
    assert not path.exists()


def test_lane_keeps_later_stages_and_regresses_when_results_go(
    tmp_path, monkeypatch, scores
):
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    mod.ingest(path)
    score = next(s for s in scores if s.publication["url"].endswith("#H_R_1428"))
    db = ScorecardDB(path)
    db.add_results([_result(score, when="2026-12-01")])
    db.close()
    assert mod.ingest(path)["lane_stage"] == "computed"

    db = ScorecardDB(path)
    db.add_results(
        [
            _result(
                score,
                run_id="newer-run",
                status=ComparisonStatus.NOT_COMPUTED,
                when="2026-12-02",
            )
        ]
    )
    db.close()
    summary = mod.ingest(path)
    assert (summary["lane_stage"], summary["computed_claims"]) == ("regressed", 0)
    db = ScorecardDB(path)
    try:
        assert "0 of 1348 claims retain a PolicyEngine value" in _lane(db)["detail"]
        db.conn.execute(
            "UPDATE lanes SET stage = 'published' WHERE lane = ?", (mod.LANE_ID,)
        )
        db.conn.commit()
    finally:
        db.close()
    assert mod.ingest(path)["lane_stage"] == "published"


@pytest.mark.parametrize("stage", ["diagnosing", "published", "regressed"])
def test_a_refresh_never_rolls_back_a_later_lane_stage(tmp_path, monkeypatch, stage):
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    mod.ingest(path)
    db = ScorecardDB(path)
    db.conn.execute("UPDATE lanes SET stage = ? WHERE lane = ?", (stage, mod.LANE_ID))
    db.conn.commit()
    db.close()
    assert mod.ingest(path)["lane_stage"] == stage


def _feed_latest(path, tmp_path, claim_ids):
    from scorecard_db.export_populations import export

    out = tmp_path / "populations.json"
    export(path, out_path=out, built="2026-11-26")
    return {
        r["claim_id"]: (r["latest"]["status"], r["latest"]["value"])
        for r in json.loads(out.read_text())["rows"]
        if r["claim_id"] in claim_ids
    }


def _gap_score(scores, status, n=0):
    slugs = sorted(s for s, e in status["bills"].items() if e["status"] == "pe_gap")
    return next(s for s in scores if s.publication["url"].endswith("#" + slugs[n]))


@pytest.mark.parametrize(
    "when, counted",
    [("2026-11-25", False), ("2026-11-26", False), ("2026-12-01", True)],
)
def test_lane_counts_a_counterpart_only_where_the_feed_shows_it(
    tmp_path, monkeypatch, scores, status, when, counted
):
    """On a pe_gap claim the feed shows the latest row by (computed_at, id).
    This module's own row is dated 2026-11-26T00:00:00+00:00, so an earlier
    counterpart, or one dated by day alone on the 26th, sits behind it; the
    lane must not count what the feed does not show as a value."""
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    mod.ingest(path)
    score = _gap_score(scores, status)
    db = ScorecardDB(path)
    db.add_results([_result(score, when=when)])
    db.close()
    summary = mod.ingest(path)
    assert summary["computed_claims"] == int(counted)
    latest = _feed_latest(path, tmp_path, {score.claim_id()})[score.claim_id()]
    assert (latest[1] is not None) is counted


@pytest.mark.parametrize(
    "status_, value, counted",
    [
        (ComparisonStatus.PE_GAP, None, False),
        (ComparisonStatus.CONCEPT_MISMATCH, None, False),
        (ComparisonStatus.CONCEPT_MISMATCH, 2.0, True),
        (ComparisonStatus.CONSTRUCTED, 1.0, True),
    ],
)
def test_lane_counts_only_a_latest_result_with_a_value(
    tmp_path, monkeypatch, scores, status, status_, value, counted
):
    """A later result from another run counts only when it carries a
    PolicyEngine value, the feed's and the app's "with a value" rule; a
    valueless gap or mismatch from another run does not make the lane
    computed."""
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    mod.ingest(path)
    score = _gap_score(scores, status)
    db = ScorecardDB(path)
    db.add_results([_result(score, run_id="later-run", status=status_, value=value)])
    db.close()
    summary = mod.ingest(path)
    assert summary["computed_claims"] == int(counted)
    assert summary["lane_stage"] == ("computed" if counted else "ingested")
    latest = _feed_latest(path, tmp_path, {score.claim_id()})[score.claim_id()]
    assert latest == (status_.value, value)


def test_a_counterpart_dated_on_the_status_stamp_is_refused(
    tmp_path, monkeypatch, scores, status
):
    """A result tied with this module's row on computed_at would be ordered
    by insert id, which a rerun changes; the rerun refuses it and writes
    nothing."""
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    mod.ingest(path)
    score = _gap_score(scores, status)
    db = ScorecardDB(path)
    db.add_results([_result(score, when=mod.STATUS_COMPUTED_AT)])
    snapshot = db.conn.execute(
        "SELECT id, claim_id, run_id, computed_at FROM pe_results ORDER BY id"
    ).fetchall()
    db.close()
    with pytest.raises(ValueError, match="two results at"):
        mod.ingest(path)
    db = ScorecardDB(path)
    try:
        after = db.conn.execute(
            "SELECT id, claim_id, run_id, computed_at FROM pe_results ORDER BY id"
        ).fetchall()
    finally:
        db.close()
    assert [tuple(r) for r in after] == [tuple(r) for r in snapshot]


def test_a_rerun_keeps_what_the_feed_shows(tmp_path, monkeypatch, scores, status):
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    mod.ingest(path)
    picked = [_gap_score(scores, status, n) for n in range(3)]
    db = ScorecardDB(path)
    db.add_results(
        [
            _result(s, when=when)
            for s, when in zip(picked, ["2026-11-25", "2026-11-26", "2026-12-01"])
        ]
    )
    db.close()
    ids = {s.claim_id() for s in picked}
    before = _feed_latest(path, tmp_path, ids)
    mod.ingest(path)
    mod.ingest(path)
    assert _feed_latest(path, tmp_path, ids) == before
    assert sorted(v[0] for v in before.values()) == ["constructed", "pe_gap", "pe_gap"]


_REGISTRY_READ = (
    "SELECT claim_id FROM external_scores "
    "WHERE json_extract(publication, '$.registry') = ?"
)


def test_overlapping_ingests_write_one_gap_row_per_claim(tmp_path, monkeypatch, status):
    """Two first ingests whose registry reads would both land before either
    writes must still leave one pe_gap row per claim. Each waits up to a
    second for the other's read, so an ingest that holds the write lock
    before reading cannot deadlock here. The lane mirror is stubbed, so
    this covers the database rows, not the shared lanes.json write (#262)."""
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    ScorecardDB(path).close()
    read = [threading.Event(), threading.Event()]
    local = threading.local()

    class PausingConn:
        def __init__(self, conn):
            self._conn = conn

        def __getattr__(self, name):
            return getattr(self._conn, name)

        def __enter__(self):
            return self._conn.__enter__()

        def __exit__(self, *exc):
            return self._conn.__exit__(*exc)

        def execute(self, sql, *args):
            cursor = self._conn.execute(sql, *args)
            if sql == _REGISTRY_READ:
                rows = cursor.fetchall()
                read[local.i].set()
                read[1 - local.i].wait(timeout=1)
                return iter(rows)
            return cursor

    class PausingDB(ScorecardDB):
        def __init__(self, p):
            super().__init__(p)
            self.conn = PausingConn(self.conn)

    monkeypatch.setattr(mod, "ScorecardDB", PausingDB)

    def run(i):
        local.i = i
        return mod.ingest(path)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run, i) for i in (0, 1)]
        for future in futures:
            future.result()
    db = ScorecardDB(path)
    try:
        rows = Counter(
            r[0]
            for r in db.conn.execute(
                "SELECT claim_id FROM pe_results WHERE run_id = ?",
                (mod.STATUS_RUN_ID,),
            )
        )
    finally:
        db.close()
    gaps = {s for s, e in status["bills"].items() if e["status"] == "pe_gap"}
    assert set(rows.values()) == {1}
    assert len(rows) == sum(
        1
        for s in mod.stage_scores(mod.load_extract(), status, mod.load_source())
        if s.publication["url"].rsplit("#", 1)[1] in gaps
    )


def test_lane_mirror_failure_is_recoverable_by_idempotent_retry(tmp_path, monkeypatch):
    path = tmp_path / "scorecard.db"

    def fail_sync(*args, **kwargs):
        raise OSError("simulated lane mirror failure")

    monkeypatch.setattr(mod, "sync_lane_feed", fail_sync)
    with pytest.raises(OSError, match="lane mirror failure"):
        mod.ingest(path)
    db = ScorecardDB(path)
    try:
        n = db.conn.execute(
            "SELECT COUNT(*) FROM external_scores WHERE source = 'fiscal_lab'"
        ).fetchone()[0]
        assert n == 1348
        assert _lane(db)["stage"] == "ingested"
    finally:
        db.close()
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    assert mod.ingest(path)["claims"] == 1348


def test_write_failure_rolls_back_the_whole_registry(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    first_summary = mod.ingest(path)

    def snapshot():
        db = ScorecardDB(path)
        try:
            return [
                tuple(r)
                for r in db.conn.execute(
                    "SELECT claim_id, value, publication FROM external_scores "
                    "ORDER BY claim_id"
                )
            ] + [
                tuple(r)
                for r in db.conn.execute(
                    "SELECT claim_id, status, run_id FROM pe_results ORDER BY claim_id"
                )
            ]
        finally:
            db.close()

    first = snapshot()
    real = ScorecardDB.result_row
    calls = {"n": 0}

    def sabotaged(result):
        row = real(result)
        calls["n"] += 1
        if calls["n"] == 5:
            raise sqlite3.IntegrityError("simulated write failure")
        return row

    monkeypatch.setattr(ScorecardDB, "result_row", staticmethod(sabotaged))
    with pytest.raises(sqlite3.IntegrityError):
        mod.ingest(path)
    assert snapshot() == first
    monkeypatch.setattr(ScorecardDB, "result_row", staticmethod(real))
    assert mod.ingest(path) == first_summary


# The adapter on synthetic data: the CSV it rebuilds, the footer it reads
# from the page's code and each QC gate.


def _bill(**overrides):
    bill = {
        "slug": "H_R_1",
        "label": "H.R. 1",
        "title": "A test bill, with a comma",
        "sponsor": None,
        "section_no": "II",
        "section": "Test section",
        "timing": None,
        "is_concept": False,
        "glance": {
            "deficit": [1.0] * 10,
            "direct": [1.5] * 10,
            "revenue": [0.5] * 10,
            "notes": "",
        },
        "figure": 10.0,
        "low": 9.0,
        "high": 11.0,
        "has_range": True,
        "zero": False,
        "t2": {
            "rows": [
                {
                    "label": "line",
                    "low": 9.0,
                    "central": 10.0,
                    "high": 11.0,
                    "total": False,
                },
                {
                    "label": "Total",
                    "low": 9.0,
                    "central": 10.0,
                    "high": 11.0,
                    "total": True,
                },
            ]
        },
    }
    bill.update(overrides)
    return bill


def test_summary_csv_rebuilds_the_pages_layout():
    adapter = _adapter()
    concept = _bill(
        slug="Concept_X",
        label="Concept X",
        is_concept=True,
        section_no=None,
        figure=0.0,
        zero=True,
        has_range=False,
        low=None,
        high=None,
        glance={"deficit": [0.0] * 10, "direct": [0.0] * 10, "revenue": [0.0] * 10},
    )
    data = {"years": list(range(2027, 2037)), "bills": [concept, _bill()]}
    out = adapter.summary_csv(data, 'Footer, "quoted"')
    assert out.startswith("\ufeff".encode())
    lines = out.decode("utf-8")[1:].split("\r\n")
    assert lines[0].startswith("Bill,Title,Sponsor,Memo section,Memo timing,FY2027,")
    assert lines[0].endswith(",FY2036,FY2027-2036,Low,High,Effect")
    # memo order puts section II ahead of the unnumbered proposal
    assert lines[1] == (
        'H.R. 1,"A test bill, with a comma",,II. Test section,,'
        + ",".join(["1.000"] * 10)
        + ",10.000,9.000,11.000,adds to deficits"
    )
    assert lines[2].startswith("Proposal,")
    assert lines[2].endswith(",0.000,,,no significant effect")
    assert lines[3:] == ["", '"Footer, ""quoted"""', ""]


def test_csv_footer_is_read_from_the_pages_code():
    adapter = _adapter()
    html = (
        "function summaryCsv() {\n"
        '  lines.push("", q(`Estimates as of ${DATA.built}. `\n'
        "    + `Second part.`));\n"
        "}\n"
    )
    assert adapter.csv_footer(html, "May 1") == "Estimates as of May 1. Second part."
    for broken in (
        html.replace("${DATA.built}", "${DATA.other}"),
        html.replace("`Second part.`", "`Second ${DATA.built}`"),
        html.replace("+ `Second part.`", ", `Second part.`"),
    ):
        with pytest.raises(ValueError):
            adapter.csv_footer(broken, "May 1")


@pytest.mark.parametrize(
    "value, text",
    [
        (0.0625, "0.063"),
        (-0.0625, "-0.063"),
        (-0.0001, "-0.000"),
        (-0.0, "0.000"),
        (1.0005, "1.000"),
        (None, ""),
    ],
)
def test_to_fixed3_matches_javascript_on_ties_and_signs(value, text):
    assert _adapter().to_fixed3(value) == text


def test_qc_bill_rejects_each_broken_identity():
    adapter = _adapter()
    adapter.qc_bill(_bill())
    deficit = [1.0] * 9 + [2.0]
    broken = [
        _bill(figure=10.5),
        _bill(glance={**_bill()["glance"], "deficit": deficit}, figure=11.0, high=12.0),
        _bill(low=10.5),
        _bill(zero=True),
    ]
    for bill in broken:
        with pytest.raises(ValueError):
            adapter.qc_bill(bill)


def test_qc_annual_rejects_each_broken_identity():
    adapter = _adapter()
    good = _bill(t1={"total": [1.0] * 10})
    years = {f"FY{y}": "1.000" for y in range(2027, 2037)}
    adapter.qc_annual(good, {"central": "10.000", "annual": years})
    short = dict(list(years.items())[:9])
    off = {**years, "FY2031": "1.001"}
    for bill, row in (
        (good, {"central": "10.000", "annual": short}),
        (good, {"central": "10.000", "annual": dict(reversed(years.items()))}),
        (good, {"central": "10.000", "annual": off}),
        (
            _bill(t1={"total": [1.0] * 9 + [1.5]}),
            {"central": "10.000", "annual": years},
        ),
        (_bill(), {"central": "10.000", "annual": years}),
    ):
        with pytest.raises(ValueError, match="QC failed"):
            adapter.qc_annual(bill, row)


def _two_bill_csv():
    adapter = _adapter()
    first = _bill(
        glance={**_bill()["glance"], "deficit": [0.5 + i for i in range(10)]},
        figure=sum(0.5 + i for i in range(10)),
        low=None,
        high=None,
        has_range=False,
    )
    second = _bill(slug="H_R_2", label="H.R. 2")
    data = {"years": list(range(2027, 2037)), "bills": [first, second]}
    csv = adapter.summary_csv(data, "Footer")
    rows = [
        {
            "slug": b["slug"],
            "annual": {
                f"FY{y}": adapter.to_fixed3(v)
                for y, v in zip(range(2027, 2037), b["glance"]["deficit"])
            },
        }
        for b in data["bills"]
    ]
    return adapter, data, csv, rows


def test_qc_csv_years_ties_each_year_to_its_own_csv_cell():
    """QC 10's CSV leg. With distinct years, a permutation keeps the keys,
    the order of keys and the sum, so only the cell-by-cell check sees it."""
    adapter, data, csv, rows = _two_bill_csv()
    adapter.qc_csv_years(data, csv, rows)
    values = list(rows[0]["annual"].values())
    assert len(set(values)) == 10
    permuted = copy.deepcopy(rows)
    shuffled = values[1:] + values[:1]
    permuted[0]["annual"] = dict(zip(rows[0]["annual"], shuffled))
    assert sum(map(Decimal, shuffled)) == sum(map(Decimal, values))
    with pytest.raises(ValueError, match="H_R_1 years are not the CSV's FY cells"):
        adapter.qc_csv_years(data, csv, permuted)
    swapped = copy.deepcopy(rows)
    swapped[0]["annual"], swapped[1]["annual"] = rows[1]["annual"], rows[0]["annual"]
    with pytest.raises(ValueError, match="years are not the CSV's FY cells"):
        adapter.qc_csv_years(data, csv, swapped)


def test_qc_annual_catches_a_permuted_score_table():
    adapter = _adapter()
    path = [0.5 + i for i in range(10)]
    years = {f"FY{2027 + i}": adapter.to_fixed3(v) for i, v in enumerate(path)}
    central = adapter.to_fixed3(sum(path))
    bill = _bill(glance={**_bill()["glance"], "deficit": path}, t1={"total": path})
    adapter.qc_annual(bill, {"central": central, "annual": years})
    turned = _bill(
        glance={**_bill()["glance"], "deficit": path},
        t1={"total": path[1:] + path[:1]},
    )
    with pytest.raises(ValueError, match="score table total path"):
        adapter.qc_annual(turned, {"central": central, "annual": years})


def test_the_extract_path_is_the_csvs_fy_columns():
    """_row prints the path with the same to_fixed3 the CSV rebuild uses, so
    the pinned CSV hash covers every committed year."""
    adapter = _adapter()
    assert adapter.ROW_FIELDS == mod._ROW_FIELDS
    bill = _bill(
        glance={**_bill()["glance"], "deficit": [0.0625, -0.0625] + [1.0] * 8},
        figure=8.0,
        low=7.0,
        high=9.0,
        t2={},
        has_range=False,
    )
    bill["glance"]["notes"] = "H.R. 1, as introduced; more"
    bill.update(
        url=None, thing="bill", models=["m"], t1={"total": bill["glance"]["deficit"]}
    )
    row = adapter._row(bill)
    assert list(row["annual"].values()) == ["0.063", "-0.063"] + ["1.000"] * 8


def test_qc_range_table_flags_rounding_and_rejects_drift():
    adapter = _adapter()

    def with_total(low, central, high):
        rows = [
            {
                "label": "Total",
                "low": low,
                "central": central,
                "high": high,
                "total": True,
            }
        ]
        return {"rows": rows}

    assert adapter.qc_range_table(_bill()) is False
    assert adapter.qc_range_table(_bill(t2=with_total(9.04, 10.0, 10.96))) is True
    assert (
        adapter.qc_range_table(_bill(has_range=False, low=None, high=None, t2={}))
        is False
    )
    for t2 in (
        with_total(9.0, 10.1, 11.0),  # central disagrees
        with_total(9.06, 10.0, 11.0),  # more than a rounding away
        {},  # a range with no total row
        {
            "rows": [
                with_total(9.0, 10.0, 11.0)["rows"][0],
                {"label": "x", "total": False},
            ]
        },
    ):
        with pytest.raises(ValueError):
            adapter.qc_range_table(_bill(t2=t2))
    with pytest.raises(ValueError):
        adapter.qc_range_table(_bill(low=9.02, t2=with_total(9.04, 10.0, 11.0)))


def test_qc_superseded_and_release_check_the_changelog_and_the_old_page():
    adapter = _adapter()
    sup = adapter.SUPERSEDED["H_R_4849"]
    row = {
        "slug": "H_R_4849",
        "bill": "H.R. 4849",
        "central": "2100.000",
        "low": "1600.000",
        "high": "2300.000",
    }
    entry = {
        "id": sup["changelog_id"],
        "bill": "H.R. 4849",
        "before": {"central": 2008.1, "low": 1551.1, "high": 2225.4},
        "after": {"central": 2100.0, "low": 1600.0, "high": 2300.0},
    }
    adapter.qc_superseded({"changelog": [entry]}, [row])
    for bad in (
        {**entry, "after": {**entry["after"], "central": 2200.0}},
        {**entry, "before": {**entry["before"], "low": 1500.0}},
        {**entry, "bill": "H.R. 1"},
        {**entry, "after": {"central": 2100.0}},
    ):
        with pytest.raises(ValueError):
            adapter.qc_superseded({"changelog": [bad]}, [row])
    with pytest.raises(ValueError):
        adapter.qc_superseded({"changelog": []}, [row])

    old = {"slug": "H_R_4849", "figure": 2008.089, "low": 1551.1, "high": 2225.425}
    page = "const DATA = " + json.dumps({"bills": [old]}) + ";"
    adapter.qc_release(page)
    with pytest.raises(ValueError):
        adapter.qc_release(page.replace("2008.089", "2008.0"))


@settings(max_examples=300, deadline=None)
@given(
    st.decimals(
        min_value=Decimal(-100000),
        max_value=Decimal(100000),
        places=6,
        allow_nan=False,
        allow_infinity=False,
    )
)
def test_to_fixed3_matches_half_up_and_reparses(value):
    adapter = _adapter()
    text = adapter.to_fixed3(float(value))
    assert mod._VALUE.match(text)
    assert abs(Decimal(text) - Decimal(float(value))) <= Decimal("0.0005")
    if Decimal(text) != 0:
        assert mod._sign(text) == (1 if value > 0 else -1)


@given(
    st.sampled_from(["H_R_4849", "H_J_Res_189", "S_1105", "Concept_Medicare_for_Kids"])
)
def test_policy_slug_is_stable_and_namespaced(slug):
    out = mod.policy_slug(slug)
    assert out.startswith("federal.")
    assert out == out.lower()
    assert mod.policy_slug(slug) == out


# Fetch: the live URL serves only Fiscal Lab's latest build, so a fetch must
# never overwrite the pinned copy with a page that differs from it.


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _serve(adapter, monkeypatch, body, pinned):
    """The live URL serves ``body``; the pin is the sha256 of ``pinned``."""
    source = copy.deepcopy(adapter.load_source())
    page = adapter.pin(source, "dashboard_20261125")
    page["sha256"] = hashlib.sha256(pinned).hexdigest()
    monkeypatch.setattr(adapter, "load_source", lambda: source)
    seen = []

    def fake_urlopen(req, timeout=None):
        seen.append(req.full_url)
        return _Resp(body)

    monkeypatch.setattr(adapter.urllib.request, "urlopen", fake_urlopen)
    return page["url"], seen


def test_fetch_of_a_changed_page_keeps_the_pinned_copy(tmp_path, monkeypatch, capsys):
    adapter = _adapter()
    pinned, newer = b"<html>pinned build</html>", b"<html>newer build</html>"
    url, seen = _serve(adapter, monkeypatch, newer, pinned)
    dest = tmp_path / "raw" / "dashboard.html"
    dest.parent.mkdir()
    dest.write_bytes(pinned)
    assert adapter.main(["fetch", "--dashboard", str(dest)]) == 1
    assert seen == [url]
    assert dest.read_bytes() == pinned
    digest = hashlib.sha256(newer).hexdigest()
    beside = dest.with_name(f"dashboard.{digest[:12]}.html")
    assert sorted(dest.parent.iterdir()) == sorted([dest, beside])
    assert beside.read_bytes() == newer
    assert "differs from the pinned build" in capsys.readouterr().err


def test_fetch_of_a_changed_page_with_no_copy_writes_nothing_at_dest(
    tmp_path, monkeypatch
):
    adapter = _adapter()
    _serve(adapter, monkeypatch, b"<html>newer</html>", b"<html>pinned</html>")
    dest = tmp_path / "raw" / "dashboard.html"
    assert adapter.main(["fetch", "--dashboard", str(dest)]) == 1
    assert not dest.exists()
    assert len(list(dest.parent.iterdir())) == 1


def test_fetch_of_the_pinned_page_replaces_dest(tmp_path, monkeypatch):
    adapter = _adapter()
    pinned = b"<html>pinned build</html>"
    _serve(adapter, monkeypatch, pinned, pinned)
    dest = tmp_path / "raw" / "dashboard.html"
    dest.parent.mkdir()
    dest.write_bytes(b"stale or truncated")
    assert adapter.main(["fetch", "--dashboard", str(dest)]) == 0
    assert dest.read_bytes() == pinned
    assert list(dest.parent.iterdir()) == [dest]


def test_fetch_stages_under_a_short_name_whatever_dest_is_called(tmp_path, monkeypatch):
    """The staging file's name does not grow with dest's, so a pinned page
    can be fetched to any name the filesystem accepts, the 255-byte limit
    included, and the fetch leaves nothing else behind."""
    adapter = _adapter()
    pinned = b"<html>pinned build</html>"
    _serve(adapter, monkeypatch, pinned, pinned)
    dest = tmp_path / "raw" / ("d" * 250 + ".html")
    assert len(dest.name.encode()) == 255
    assert adapter.fetch(dest) == (hashlib.sha256(pinned).hexdigest(), dest)
    assert dest.read_bytes() == pinned
    assert list(dest.parent.iterdir()) == [dest]


@settings(max_examples=300, deadline=None)
@given(
    name=st.text("dx.0123456789abcdef", min_size=1, max_size=40).filter(
        lambda n: n not in (".", "..")
    ),
    pad=st.integers(0, 240),
    digest=st.text("0123456789abcdef", min_size=64, max_size=64),
    odd=st.sampled_from(["", "\u00e9", os.fsdecode(b"\xff")]),
)
def test_the_kept_copy_is_never_dest(name, pad, digest, odd):
    """The kept copy's name is dest's with ".<sha256[:12]>" before the
    suffix, so it is exactly 13 bytes longer, as the filesystem counts
    them, and never dest itself, even when dest's own name already carries
    the digest prefix. Dest names run up to 255 bytes, and some carry a
    two-byte character or a byte that is not UTF-8."""
    adapter = _adapter()
    for base in (odd + name, odd + name + "." + digest[:12] + ".html"):
        dest_name = "d" * pad + base
        if len(os.fsencode(dest_name)) > 255:
            continue
        dest = Path("raw") / dest_name
        got = adapter.beside(dest, digest)
        assert got.parent == dest.parent
        assert got != dest
        assert len(os.fsencode(got.name)) == len(os.fsencode(dest.name)) + 13


def test_a_changed_page_never_overwrites_dest_whatever_it_is_called(
    tmp_path, monkeypatch
):
    """Round 4's case: a 255-byte dest whose stem ends in the new page's own
    digest prefix. The kept copy's name is 268 bytes, never dest's, so the
    filesystem refuses it; the fetch raises, and the pinned copy is left as
    it was, with nothing else written."""
    adapter = _adapter()
    pinned, newer = b"<html>pinned build</html>", b"<html>newer build</html>"
    _serve(adapter, monkeypatch, newer, pinned)
    tail = f".{hashlib.sha256(newer).hexdigest()[:12]}.html"
    dest = tmp_path / "raw" / ("d" * (255 - len(tail)) + tail)
    assert len(dest.name.encode()) == 255
    dest.parent.mkdir()
    dest.write_bytes(pinned)
    with pytest.raises(ValueError, match="differs from the pinned build"):
        adapter.fetch(dest)
    assert dest.read_bytes() == pinned
    assert list(dest.parent.iterdir()) == [dest]


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("d" * 237 + ".html", id="242-bytes"),
        pytest.param("d" * 238 + ".html", id="243-bytes"),
        pytest.param("d." + "x" * 242, id="long-suffix"),
        pytest.param("\u00e9" * 118 + "d.html", id="242-bytes-utf8"),
        pytest.param("\u00e9" * 119 + ".html", id="243-bytes-utf8"),
    ],
)
def test_a_changed_page_is_kept_beside_wherever_the_filesystem_takes_the_name(
    tmp_path, monkeypatch, name
):
    """A changed page is kept beside dest whenever the filesystem takes the
    13-byte-longer name, and refused otherwise. Fetch predicts nothing: ext4
    allows 255 bytes and APFS 255 UTF-16 units, so the two-byte 243-byte
    name, whose copy is 256 bytes, fits on APFS alone. Either way dest keeps
    the pinned copy and the fetch leaves no staging file."""
    adapter = _adapter()
    pinned, newer = b"<html>pinned build</html>", b"<html>newer build</html>"
    _serve(adapter, monkeypatch, newer, pinned)
    digest = hashlib.sha256(newer).hexdigest()
    dest = tmp_path / "raw" / name
    dest.parent.mkdir()
    dest.write_bytes(pinned)
    kept = adapter.beside(dest, digest)
    if len(os.fsencode(kept.name)) <= 255:
        fits = True
    else:
        fits = sys.platform == "darwin" and not name.isascii()
    if fits:
        assert adapter.fetch(dest) == (digest, kept)
        assert kept.read_bytes() == newer
        assert sorted(dest.parent.iterdir()) == sorted([dest, kept])
    else:
        with pytest.raises(ValueError, match="differs from the pinned build"):
            adapter.fetch(dest)
        assert list(dest.parent.iterdir()) == [dest]
    assert dest.read_bytes() == pinned


@pytest.mark.parametrize("changed", [False, True], ids=["pinned", "changed"])
def test_fetch_takes_a_name_whose_bytes_are_not_utf8(tmp_path, monkeypatch, changed):
    """Linux filesystems take file names whose bytes are not UTF-8, which
    Python decodes with surrogateescape, and fetch saves the page, or its
    kept copy, under such a name. APFS refuses those names with EILSEQ,
    which fetch raises as it is, leaving nothing behind."""
    adapter = _adapter()
    pinned, newer = b"<html>pinned build</html>", b"<html>newer build</html>"
    body = newer if changed else pinned
    _serve(adapter, monkeypatch, body, pinned)
    dest = tmp_path / "raw" / os.fsdecode(b"dashboard-\xff.html")
    digest = hashlib.sha256(body).hexdigest()
    want = adapter.beside(dest, digest) if changed else dest
    try:
        got = adapter.fetch(dest)
    except OSError as exc:
        assert sys.platform == "darwin" and exc.errno == errno.EILSEQ
        assert list(dest.parent.iterdir()) == []
    else:
        assert sys.platform != "darwin"
        assert got == (digest, want)
        assert want.read_bytes() == body
        assert list(dest.parent.iterdir()) == [want]


def test_a_pinned_fetch_to_an_overlong_name_is_not_called_changed(
    tmp_path, monkeypatch
):
    """A 256-byte ASCII name is too long for ext4 and APFS alike. For a page
    that matches the pin, the filesystem's own ENAMETOOLONG stops the fetch;
    only the kept copy's refusal is put as the page differing."""
    adapter = _adapter()
    pinned = b"<html>pinned build</html>"
    _serve(adapter, monkeypatch, pinned, pinned)
    dest = tmp_path / "raw" / ("d" * 251 + ".html")
    assert len(dest.name.encode()) == 256
    with pytest.raises(OSError) as info:
        adapter.fetch(dest)
    assert info.value.errno == errno.ENAMETOOLONG
    assert list(dest.parent.iterdir()) == []


def test_overlapping_fetches_keep_their_own_bodies(tmp_path, monkeypatch):
    """A second fetch that lands between the first's staging and rename must
    not swap its bytes into the first's place: the pinned body goes to dest
    and the newer one beside it."""
    adapter = _adapter()
    pinned, newer = b"<html>pinned build</html>", b"<html>newer build</html>"
    _serve(adapter, monkeypatch, pinned, pinned)
    bodies = iter([pinned, newer])
    monkeypatch.setattr(
        adapter.urllib.request,
        "urlopen",
        lambda req, timeout=None: _Resp(next(bodies)),
    )
    dest = tmp_path / "raw" / "dashboard.html"
    real_replace = os.replace
    nested = []

    def staged_replace(src, dst):
        if not nested:
            nested.append(None)
            nested[0] = adapter.fetch(dest)
        return real_replace(src, dst)

    monkeypatch.setattr(adapter.os, "replace", staged_replace)
    outer = adapter.fetch(dest)
    newer_digest = hashlib.sha256(newer).hexdigest()
    beside = dest.with_name(f"dashboard.{newer_digest[:12]}.html")
    assert outer == (hashlib.sha256(pinned).hexdigest(), dest)
    assert nested == [(newer_digest, beside)]
    assert dest.read_bytes() == pinned
    assert beside.read_bytes() == newer
    assert sorted(dest.parent.iterdir()) == sorted([dest, beside])

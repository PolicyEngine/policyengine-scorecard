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
import re
import sqlite3
import subprocess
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
COMMITTED = {
    "adapter.py",
    "source.json",
    "pe_status.json",
    "NOTES.md",
    "pe_lines.py",
    "pe_lines.json",
}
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


@pytest.fixture(scope="module")
def pe_lines(payload):
    return mod.load_pe_lines(payload["lines"])


@pytest.fixture(scope="module")
def lines():
    return mod.stage_lines()


@pytest.fixture
def no_line_results(monkeypatch):
    """The lane tests below count from no PolicyEngine value; the 15 line
    results would otherwise make every lane computed."""
    monkeypatch.setattr(mod, "line_rows", lambda *a, **k: [])


def test_pinned_hashes_and_census(payload, status):
    assert _sha256(mod.EXTRACT_PATH) == mod.EXTRACT_SHA256
    assert _sha256(mod.PE_STATUS_PATH) == mod.PE_STATUS_SHA256
    assert _sha256(mod.PE_LINES_PATH) == mod.PE_LINES_SHA256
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
    """No raw Fiscal Lab file is committed: the page, the CSV, the
    announcement and the terms are recorded by hash in source.json."""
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
    for line in payload["lines"]:
        assert tuple(line) == mod._LINE_FIELDS
    figures = sum(
        1
        + 2 * (r["low"] is not None)
        + len(r["annual"])
        + len(r.get("superseded", {}).keys() & {"central", "low", "high"})
        for r in payload["bills"]
    ) + sum(1 + 2 * (x["low"] is not None) for x in payload["lines"])
    assert figures == 1366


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
    assert len(scores) == mod.N_BILL_CLAIMS == 1348
    assert mod.N_CLAIMS == mod.N_BILL_CLAIMS + mod.N_LINE_CLAIMS == 1363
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


def test_ingest_writes_claims_gap_rows_and_the_line_results(
    tmp_path, monkeypatch, status, pe_lines
):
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
        assert n == summary["claims"] == 1363
        results = db.conn.execute(
            "SELECT status, computed_value, run_id, pe_construction FROM pe_results"
        ).fetchall()
        gap = [r for r in results if r["run_id"] == mod.STATUS_RUN_ID]
        line = [r for r in results if r["run_id"] == mod.line_run_id(pe_lines)]
        assert len(gap) + len(line) == len(results)
        assert {r["status"] for r in gap} == {ComparisonStatus.PE_GAP.value}
        assert all(r["computed_value"] is None for r in gap)
        assert {r["pe_construction"].rsplit(":", 1)[1] for r in gap} == gaps
        assert len(line) == summary["line_results"] == mod.N_LINE_CLAIMS == 15
        assert all(r["computed_value"] is not None for r in line)
        assert db.conn.execute("SELECT COUNT(*) FROM diagnoses").fetchone()[0] == 0
        lane = db.conn.execute(
            "SELECT stage, detail FROM lanes WHERE lane = ?", (mod.LANE_ID,)
        ).fetchone()
        assert lane["stage"] == "computed" == summary["lane_stage"]
        assert lane["detail"].startswith("15 of 1363 claims computed")
        assert summary["computed_claims"] == 15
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
            == summary["pe_gap_results"] + summary["line_results"]
        )
    finally:
        db.close()


def test_feed_shows_every_claim_and_the_line_values(tmp_path, monkeypatch):
    from scorecard_db.export_populations import export

    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    db_path = tmp_path / "scorecard.db"
    out = tmp_path / "populations.json"
    mod.ingest(db_path)
    stats = export(db_path, out_path=out, built="2026-11-26")
    feed = json.loads(out.read_text())
    assert stats["rows"] == 1363
    assert feed["summary"]["by_source"] == {"fiscal_lab": 1363}
    assert sum(row["window"] == "FY2027-2036" for row in feed["rows"]) == 263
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
    assert set(feed["summary"]["by_latest_status"]) == {
        "not_computed",
        "pe_gap",
        "concept_mismatch",
        "constructed",
    }
    assert "Claims without a recorded result" in feed["note"]
    assert all(
        bool(r["results"]) == (r["latest"]["status_effective"] != "not_computed")
        for r in feed["rows"]
    )
    valued = [r for r in feed["rows"] if r["latest"]["value"] is not None]
    assert len(valued) == 15
    assert all(r["source_column"].startswith("FY2027-2036 total, ") for r in valued)
    assert all("Fiscal Lab's line" in r["source_column"] for r in valued)
    assert {r["url"].rsplit("#", 1)[1] for r in valued} == mod.COMPARISON_BILLS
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
    tmp_path, monkeypatch, scores, no_line_results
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
        assert "1 of 1363 claims computed" in lane["detail"]
    finally:
        db.close()


def test_a_rerun_binds_under_sqlites_oldest_variable_limit(
    tmp_path, monkeypatch, scores
):
    """SQLite before 3.32 caps a statement at 999 bound variables. A rerun
    keeps 1,363 claims and here also prunes 1,000 stale ones, so the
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
    assert summary["claims"] == 1363
    db = Capped(path)
    try:
        n = db.conn.execute(
            "SELECT COUNT(*) FROM external_scores WHERE source = 'fiscal_lab'"
        ).fetchone()[0]
        assert n == 1363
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
        assert total == summary["pe_gap_results"] + summary["line_results"]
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
                    "FROM pe_results WHERE run_id GLOB ?",
                    (mod.STATUS_RUN_GLOB,),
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
    tmp_path, monkeypatch, scores, no_line_results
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
        assert "0 of 1363 claims retain a PolicyEngine value" in _lane(db)["detail"]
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
    tmp_path, monkeypatch, scores, status, when, counted, no_line_results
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
    tmp_path, monkeypatch, scores, status, status_, value, counted, no_line_results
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
        assert n == 1363
        assert _lane(db)["stage"] == "computed"
    finally:
        db.close()
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    assert mod.ingest(path)["claims"] == 1363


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


def _probe_name(path):
    """Return the actual filesystem error, removing a successful probe."""
    try:
        path.touch(exist_ok=False)
    except OSError as exc:
        if exc.errno not in (errno.ENAMETOOLONG, errno.EILSEQ, errno.EINVAL):
            raise
        return exc.errno
    path.unlink()
    return None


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
    13-byte-longer name, and refused otherwise. Either way dest keeps the
    pinned copy and the fetch leaves no staging file."""
    adapter = _adapter()
    pinned, newer = b"<html>pinned build</html>", b"<html>newer build</html>"
    _serve(adapter, monkeypatch, newer, pinned)
    digest = hashlib.sha256(newer).hexdigest()
    dest = tmp_path / "raw" / name
    dest.parent.mkdir()
    dest.write_bytes(pinned)
    kept = adapter.beside(dest, digest)
    refusal = _probe_name(kept)
    if refusal is None:
        assert adapter.fetch(dest) == (digest, kept)
        assert kept.read_bytes() == newer
        assert sorted(dest.parent.iterdir()) == sorted([dest, kept])
    elif refusal == errno.ENAMETOOLONG:
        with pytest.raises(ValueError, match="differs from the pinned build"):
            adapter.fetch(dest)
        assert list(dest.parent.iterdir()) == [dest]
    else:
        with pytest.raises(OSError) as exc:
            adapter.fetch(dest)
        assert exc.value.errno == refusal
        assert list(dest.parent.iterdir()) == [dest]
    assert dest.read_bytes() == pinned


@pytest.mark.parametrize("changed", [False, True], ids=["pinned", "changed"])
def test_fetch_takes_a_name_whose_bytes_are_not_utf8(tmp_path, monkeypatch, changed):
    """Fetch follows the temporary filesystem's handling of non-UTF-8 bytes."""
    adapter = _adapter()
    pinned, newer = b"<html>pinned build</html>", b"<html>newer build</html>"
    body = newer if changed else pinned
    _serve(adapter, monkeypatch, body, pinned)
    dest = tmp_path / "raw" / os.fsdecode(b"dashboard-\xff.html")
    digest = hashlib.sha256(body).hexdigest()
    want = adapter.beside(dest, digest) if changed else dest
    dest.parent.mkdir()
    refusal = _probe_name(want)
    if refusal is not None:
        with pytest.raises(OSError) as exc:
            adapter.fetch(dest)
        assert exc.value.errno == refusal
        assert list(dest.parent.iterdir()) == []
    else:
        assert adapter.fetch(dest) == (digest, want)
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


# Line claims: Fiscal Lab's score-table lines that
# PolicyEngine/fiscal-lab-comparison computes, and its results beside them.


def _bill_totals(scores):
    return {
        (s.publication["url"], s.conditions["scenario"]): s for s in _totals(scores)
    }


def test_line_claims_sit_beside_their_bills_totals(lines, scores, payload, status):
    """Each line claim has its bill's total's reform, period and conditions,
    plus the comparison's line name as provision, so it never shares a
    claim id with the total or another line."""
    assert len(lines) == mod.N_LINE_CLAIMS == 15
    assert Counter(
        (s.publication["url"].rsplit("#", 1)[1], s.conditions["scenario"])
        for s in lines
    ) == {
        ("H_R_4849", "central"): 3,
        ("H_R_4849", "low"): 3,
        ("H_R_4849", "high"): 3,
        ("H_R_1428", "central"): 6,
    }
    counterpart = status["bills"]["H_R_4849"]["counterpart"]
    assert "nine line claims" in counterpart
    assert "low, central and high" in counterpart
    ids = {s.claim_id() for s in lines}
    assert len(ids) == 15 and not ids & {s.claim_id() for s in scores}
    totals = _bill_totals(scores)
    by_line = {(x["slug"], x["line"]): x for x in payload["lines"]}
    for s in lines:
        scenario = s.conditions["scenario"]
        slug = s.publication["url"].rsplit("#", 1)[1]
        line = by_line[(slug, s.conditions["provision"])]
        total = totals[(s.publication["url"], scenario)]
        assert s.reform.key() == total.reform.key()
        assert {k: v for k, v in s.conditions.items() if k != "provision"} == (
            total.conditions
        )
        assert (s.period, s.period_start, s.period_end) == (2036, 2027, 2036)
        assert s.value == float(Decimal(line[scenario]) * 10**9)
        assert s.publication["window"] == mod.WINDOW
        bill = next(r["bill"] for r in payload["bills"] if r["slug"] == slug)
        assert s.publication["name"] == f"{bill}: {line['line']} line"
        assert s.publication["fiscal_lab_lines"] == line["fiscal_lab_lines"]
        assert "effect" not in s.publication and "pe_status" not in s.publication
        labels = line["fiscal_lab_lines"]
        named = "; ".join(f'"{label}"' for label in labels)
        assert s.source_column == (
            f"{mod.WINDOW} total, {scenario} case: {line[scenario]} ($bn): "
            + (
                f"the sum of Fiscal Lab's lines {named}"
                if len(labels) > 1
                else f"Fiscal Lab's line {named}"
            )
        )


def test_the_extract_and_pe_lines_name_the_same_lines(payload, pe_lines):
    assert [
        (x["slug"], x["line"], x["fiscal_lab_lines"]) for x in payload["lines"]
    ] == [(p["slug"], p["line"], p["fiscal_lab_lines"]) for p in pe_lines["lines"]]
    assert Counter(x["slug"] for x in payload["lines"]) == mod.N_LINES


def _line_results(path, pe_lines):
    db = ScorecardDB(path)
    try:
        return {
            r["claim_id"]: r
            for r in db.conn.execute(
                "SELECT * FROM pe_results WHERE run_id = ?",
                (mod.line_run_id(pe_lines),),
            )
        }
    finally:
        db.close()


def test_each_line_result_is_the_comparisons_sum(
    tmp_path, monkeypatch, lines, pe_lines
):
    """One result per line claim: its line's FY2027-2036 sum from
    pe_lines.json, the status from the same-input verdict, the run's
    versions and data build, and the commit's own time."""
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    mod.ingest(path)
    results = _line_results(path, pe_lines)
    assert set(results) == {s.claim_id() for s in lines}
    by_line = {(p["slug"], p["line"]): p for p in pe_lines["lines"]}
    runs = pe_lines["runs"]
    for s in lines:
        slug = s.publication["url"].rsplit("#", 1)[1]
        pe = by_line[(slug, s.conditions["provision"])]
        r = results[s.claim_id()]
        assert r["computed_value"] == float(Decimal(pe["total_bn"]) * 10**9)
        assert sum(Decimal(v) for v in pe["policyengine_cost_bn"].values()) == (
            Decimal(pe["total_bn"])
        )
        assert r["status"] == mod.LINE_STATUS[pe["same_input"]].value
        assert r["engine_version"] == runs["policyengine-us"] == "2.2.2"
        assert r["data_bundle"] == runs["data_build"]
        assert r["computed_at"] == pe_lines["committed_at"]
        notes = json.loads(r["annotations"])
        assert notes[0] == pe["annotation"]
        assert pe_lines["commit"][:8] in notes[1]
        assert ("one run" in notes[-1]) is mod.LINE_RANGES[slug]
        assert not any(re.search(r"\b(?:billion|trillion)s?\b", n) for n in notes)
        assert mod._quoted_figure(notes[0]) is None
    # one PolicyEngine figure on each of H.R. 4849's three cases
    by_provision = {}
    for s in lines:
        by_provision.setdefault(
            (s.publication["url"], s.conditions["provision"]), set()
        ).add(results[s.claim_id()]["computed_value"])
    assert all(len(v) == 1 for v in by_provision.values())


def test_the_verdicts_set_each_lines_status(pe_lines):
    assert {
        (p["slug"], p["line"].split(" (")[0]): mod.LINE_STATUS[p["same_input"]].value
        for p in pe_lines["lines"]
    } == {
        ("H_R_4849", "Federal Medicaid and CHIP spending"): "concept_mismatch",
        ("H_R_4849", "Premium tax credits"): "concept_mismatch",
        ("H_R_4849", "Basic Health Program"): "constructed",
        ("H_R_1428", "Federal Medicaid and CHIP spending"): "concept_mismatch",
        ("H_R_1428", "Premium tax credits"): "constructed",
        ("H_R_1428", "Basic Health Program"): "constructed",
        ("H_R_1428", "Medicare Savings Programs"): "concept_mismatch",
        ("H_R_1428", "SNAP"): "constructed",
        ("H_R_1428", "School meals"): "constructed",
    }


def test_line_signs_read_as_the_claims_sign(lines, pe_lines, payload):
    """pe_lines.json's costs are positive when they add to deficits, the
    claims' own sign, so H.R. 1428's premium tax credits stay a PolicyEngine
    cost beside Fiscal Lab's saving rather than being flipped to agree."""
    assert pe_lines["sign_convention"] == mod.SIGN_CONVENTION
    for s in lines:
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
    ptc = next(
        p
        for p in pe_lines["lines"]
        if (p["slug"], p["line"]) == ("H_R_1428", "Premium tax credits")
    )
    fl = next(
        x
        for x in payload["lines"]
        if (x["slug"], x["line"]) == ("H_R_1428", "Premium tax credits")
    )
    assert Decimal(ptc["total_bn"]) == Decimal("44.088")
    assert Decimal(fl["central"]) == Decimal("-49.275")


def test_a_rerun_changes_nothing_and_drops_an_earlier_commits_rows(
    tmp_path, monkeypatch, lines, pe_lines, scores
):
    """A rerun on the same pin leaves the database as it was. A later pin
    replaces the earlier commit's rows on the line claims and preserves
    other writers' results, even when they share a run-id shape or a
    construction, and rows of the comparison's shape on a bill claim."""
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    first = mod.ingest(path)

    def snapshot():
        db = ScorecardDB(path)
        try:
            return [
                tuple(r)
                for r in db.conn.execute(
                    "SELECT claim_id, status, computed_value, run_id, computed_at, "
                    "annotations FROM pe_results ORDER BY claim_id, run_id"
                )
            ]
        finally:
            db.close()

    before = snapshot()
    assert mod.ingest(path) == first
    assert snapshot() == before
    other = _result(lines[0], run_id=mod.LINE_RUN_PREFIX + "local", when="2026-12-03")
    classifier_shaped = replace(
        _result(
            lines[0],
            run_id=mod.STATUS_RUN_ID,
            status=ComparisonStatus.PE_GAP,
            when="2026-12-04",
        ),
        data_bundle=mod.NO_RUN_BUNDLE,
    )
    comparison_shaped = replace(
        _result(lines[0], run_id=mod.LINE_RUN_PREFIX + "b" * 12, when="2026-12-05"),
        pe_construction="other-writer",
    )
    # Each half of the delete's rule alone: the comparison's construction
    # under a run id off the glob, and the comparison's whole shape on a
    # bill claim, which the delete does not cover.
    construction_only = replace(
        _result(lines[0], run_id=mod.LINE_RUN_PREFIX + "copy", when="2026-12-06"),
        pe_construction="fiscal-lab-comparison:hand-made",
    )
    on_a_bill = replace(
        _result(scores[0], run_id=mod.LINE_RUN_PREFIX + "c" * 12, when="2026-12-07"),
        pe_construction="fiscal-lab-comparison:hand-made",
    )
    db = ScorecardDB(path)
    db.add_results(
        [other, classifier_shaped, comparison_shaped, construction_only, on_a_bill]
    )
    db.close()
    later = copy.deepcopy(pe_lines)
    later["commit"] = "a" * 40
    later["committed_at"] = "2026-12-02T00:00:00+00:00"
    monkeypatch.setattr(mod, "load_pe_lines", lambda *a, **k: later)
    summary = mod.ingest(path)
    assert summary["line_results"] == 15
    db = ScorecardDB(path)
    try:
        runs = Counter(
            r[0]
            for r in db.conn.execute(
                "SELECT run_id FROM pe_results WHERE run_id LIKE ?",
                (mod.LINE_RUN_PREFIX + "%",),
            )
        )
        attached = {
            r[0]
            for r in db.conn.execute(
                "SELECT run_id FROM pe_results WHERE claim_id = ?",
                (lines[0].claim_id(),),
            )
        }
    finally:
        db.close()
    assert {
        classifier_shaped.run_id,
        comparison_shaped.run_id,
        other.run_id,
        construction_only.run_id,
    } <= attached
    assert runs == {
        mod.line_run_id(later): 15,
        comparison_shaped.run_id: 1,
        other.run_id: 1,
        construction_only.run_id: 1,
        on_a_bill.run_id: 1,
    }


def test_a_line_run_id_off_the_rerun_pattern_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    monkeypatch.setattr(mod, "LINE_RUN_PREFIX", "fiscal-lab-lines-")
    path = tmp_path / "scorecard.db"
    with pytest.raises(ValueError, match="line run id"):
        mod.ingest(path)
    assert not path.exists()


def _line(p, slug, n=0):
    return [x for x in p["lines"] if x["slug"] == slug][n]


@pytest.mark.parametrize(
    "fn, message",
    [
        (lambda p: p["lines"].pop(), "line census"),
        (lambda p: p["lines"].append(copy.deepcopy(p["lines"][0])), "twice"),
        (lambda p: _line(p, "H_R_4849").update(slug="H_R_1"), "not a comparison"),
        (lambda p: _line(p, "H_R_4849").update(line=""), "comparison name"),
        (lambda p: _line(p, "H_R_4849").update(fiscal_lab_lines=[]), "labels"),
        (
            lambda p: _line(p, "H_R_1428", 3)["fiscal_lab_lines"].append(
                _line(p, "H_R_1428", 3)["fiscal_lab_lines"][0]
            ),
            "labels",
        ),
        (lambda p: _line(p, "H_R_1428").update(low="1.000"), "low and high"),
        (lambda p: _line(p, "H_R_4849").update(high=None), "low and high"),
        (lambda p: _line(p, "H_R_4849").update(central="1.00"), "3 decimals"),
        (lambda p: _line(p, "H_R_4849").update(central="1.000\n"), "3 decimals"),
        (lambda p: _line(p, "H_R_4849").update(extra=1), "schema drifted"),
        (lambda p: p.update(lines=[]), "non-empty list"),
    ],
)
def test_each_line_check_catches_its_own_drift(payload, fn, message):
    bad = copy.deepcopy(payload)
    fn(bad)
    with pytest.raises(ValueError, match=message):
        mod.validate_extract(bad, mod.load_source())


def _pe_line(doc, n=0):
    return doc["lines"][n]


def _off_by_a_thousandth(doc):
    cost = _pe_line(doc)["policyengine_cost_bn"]
    cost["FY2030"] = str(Decimal(cost["FY2030"]) + Decimal("0.001"))


@pytest.mark.parametrize(
    "fn, message",
    [
        (lambda d: d.update(commit="3894b8ca"), "pin a commit"),
        (lambda d: d.update(repository="https://example.org/x"), "pin a commit"),
        (lambda d: d.update(committed_at="2026-11-27"), "UTC stamp"),
        (lambda d: d.update(committed_at="2026-11-27T00:16:32Z"), "UTC stamp"),
        (lambda d: d["runs"].update({"policyengine-us": "2.2.3"}), "ran"),
        (lambda d: d["runs"].update(commit="9f854e6"), "runs record"),
        (lambda d: d["table"].update(sha256="0" * 63), "table pin"),
        (lambda d: d.update(sign_convention="positive = saving"), "sign"),
        (lambda d: _pe_line(d).update(same_input="yes"), "verdict"),
        (lambda d: _pe_line(d).update(fiscal_year_rule="calendar"), "rule"),
        (lambda d: _pe_line(d).update(policyengine_variables=[]), "variables"),
        (
            lambda d: _pe_line(d).update(
                annotation=_pe_line(d)["annotation"] + " The model: $1 billion."
            ),
            "Fiscal Lab figure",
        ),
        (
            lambda d: _pe_line(d).update(
                annotation=_pe_line(d)["annotation"]
                + " The model assumes 33 percent take-up."
            ),
            "Fiscal Lab figure",
        ),
        (lambda d: _pe_line(d).update(annotation=""), "annotation empty"),
        (lambda d: _pe_line(d).update(simulation="hr1428_poverty_line"), "simulation"),
        (lambda d: d["runs"].update(data_build=""), "runs record"),
        (lambda d: d["runs"].update({"policyengine-core": ""}), "runs record"),
        (lambda d: _pe_line(d).update(slug="H_R_9999"), "simulation"),
        (lambda d: _pe_line(d)["policyengine_cost_bn"].pop("FY2036"), "FY2027-2036"),
        (_off_by_a_thousandth, "do not add"),
        (lambda d: d["lines"].reverse(), "different lines"),
        (
            lambda d: _pe_line(d)["fiscal_lab_lines"].append("Another line"),
            "different lines",
        ),
        (lambda d: _pe_line(d).update(extra=1), "fields drifted"),
    ],
)
def test_each_pe_lines_check_catches_its_own_drift(payload, pe_lines, fn, message):
    bad = copy.deepcopy(pe_lines)
    fn(bad)
    with pytest.raises(ValueError, match=message):
        mod.validate_pe_lines(bad, payload["lines"])


def test_lane_counts_the_line_results(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    summary = mod.ingest(path)
    assert (summary["lane_stage"], summary["computed_claims"]) == ("computed", 15)
    db = ScorecardDB(path)
    try:
        lane = _lane(db)
        assert lane["detail"].startswith("15 of 1363 claims computed — 1363 claims")
        assert "; 9 bills classed not_computed, 101 mostly" in lane["detail"]
        assert (
            "15 score-table line claims on H.R. 4849 and H.R. 1428" in (lane["detail"])
        )
    finally:
        db.close()


@functools.cache
def _pe_lines_builder():
    spec = importlib.util.spec_from_file_location(
        "fiscal_lab_pe_lines", mod.SOURCE_DIR / "pe_lines.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_pe_lines_rebuilds_from_the_pinned_commit():
    builder = _pe_lines_builder()
    repo = Path(os.environ.get("FISCAL_LAB_COMPARISON", builder.DEFAULT_REPO))
    present = (
        repo.exists()
        and subprocess.run(
            ["git", "-C", str(repo), "cat-file", "-e", builder.COMMIT + "^{commit}"],
            capture_output=True,
            check=False,
        ).returncode
        == 0
    )
    if not present:
        pytest.skip(
            "no PolicyEngine/fiscal-lab-comparison checkout with the pinned "
            "commit; set FISCAL_LAB_COMPARISON to check pe_lines.json locally"
        )
    assert builder.render(builder.build(repo)) == mod.PE_LINES_PATH.read_text()
    stale = {**builder.REWORDED, ("hr4849_coverage", "No such line"): []}
    original = builder.REWORDED
    builder.REWORDED = stale
    try:
        with pytest.raises(ValueError, match="does not model"):
            builder.build(repo)
    finally:
        builder.REWORDED = original


_NOTE = (
    "no: The coverage model puts $12.5 billion on restoring "
    "immigrants' credits, and more. If that sum is inside this line, "
    "PolicyEngine is about 60 percent above Fiscal Lab on the rest (inferred)"
)


def test_pe_lines_rewords_each_quoted_figure_and_holds_none_itself():
    builder = _pe_lines_builder()
    verdict, text = builder.annotation("hr4849_coverage", "Premium tax credits", _NOTE)
    assert verdict == "no"
    assert text == (
        "Same policy input as Fiscal Lab's line: no. The coverage model puts "
        "part of its figure on restoring immigrants' credits, and more. If "
        "that part is inside this line, PolicyEngine is well above Fiscal Lab "
        "on the rest (inferred)."
    )
    with pytest.raises(ValueError, match="matched 0 times"):
        builder.annotation("hr4849_coverage", "Premium tax credits", "no: other")
    with pytest.raises(ValueError, match="not well above"):
        builder.annotation(
            "hr4849_coverage",
            "Premium tax credits",
            _NOTE.replace("about 60 percent", "about 7 percent"),
        )
    with pytest.raises(ValueError, match="quote a Fiscal Lab figure"):
        builder.annotation("hr1428_poverty_line", "SNAP", "partly: $3 billion")
    with pytest.raises(ValueError, match="same_input"):
        builder.annotation("hr1428_poverty_line", "SNAP", "maybe: a note")
    source = (mod.SOURCE_DIR / "pe_lines.py").read_text()
    assert not re.search(r"\d+\.\d+ billion|\d+ percent above|about \d", source)


def test_pe_lines_rewords_only_a_lower_medicare_savings_factor():
    builder = _pe_lines_builder()
    sim = "hr1428_poverty_line"
    line = "Medicare Savings Programs (federal Medicaid share)"
    note = (
        "no: Fiscal Lab's line for a Medicare couple averages about 1.50 times "
        "today's line; PolicyEngine applies 1.97 to everyone"
    )
    text = builder.annotation(sim, line, note)[1]
    assert (
        "Fiscal Lab's line for a Medicare couple is lower on average than "
        "PolicyEngine's; PolicyEngine applies 1.97 to everyone"
    ) in text
    assert "1.50" not in text and "less than" not in text
    for factor in ("1.97", "2.00"):
        with pytest.raises(ValueError, match="under PolicyEngine's multiple"):
            builder.annotation(sim, line, note.replace("1.50", factor))
    with pytest.raises(ValueError, match="matched 0 times"):
        builder.annotation(sim, line, note.replace("applies 1.97", "applies 1.98"))


def test_pe_lines_allows_only_the_statutory_dollar_literals():
    builder = _pe_lines_builder()
    note = "An annual income of $6,960, or $580-a-month"
    assert (
        note in builder.annotation("hr1428_poverty_line", "SNAP", f"partly: {note}")[1]
    )
    for amount in ("$13.7B", "$42", "$580M", "$6,960 M", "$580.00"):
        with pytest.raises(ValueError, match="quote a Fiscal Lab figure"):
            builder.annotation("hr1428_poverty_line", "SNAP", f"partly: Costs {amount}")


def test_pe_lines_reads_literal_assignments_but_rejects_calls():
    builder = _pe_lines_builder()
    constants = "\n".join(
        f"{name} = 'note'" for name in sorted(builder._CONSTANTS - {"LINES"})
    )
    script = constants + "\nLINES = {'test': [(MEDICAID_PRICE + ' text', None)]}"
    assert builder.read_lines(script.encode()) == {"test": [("note text", None)]}
    with pytest.raises(TypeError, match="LINES.*Call"):
        builder.read_lines(script.replace("' text'", "' TEXT'.lower()").encode())


# Ways of writing a figure that the reviews found or named. The numbers are
# stand-ins, chosen to match no Fiscal Lab figure, and no case says a
# number is Fiscal Lab's: the guard does not need it to. Only the rewording
# tests name Fiscal Lab, because REWORDED matches compare.py's own phrases.
_FIGURES = (
    "Costs 123.4bn",
    "Costs 123.4B",
    "Costs 123.4 billions",
    "Costs tens of billions",
    "Costs a few bn",
    "Costs a few tn",
    "Costs 9.6tn",
    "Costs 123,400 million",
    "Costs 123 thousand million dollars",
    "Costs USD 13.7B",
    "Costs $13.7B",
    "Costs $47.9 million",
    "The model spends it at 47.9 a year",
    "The model adds 1234 enrollees",
    "The model covers .42 of households",
    "Costs .580 more",
    "Costs 2030.5 million",
    "Costs 580M",
    "Costs $580 billions",
    "Costs $580bn",
    "Costs $580 thousand",
    "Costs $6,960 billion",
    "PolicyEngine is 37% above the other model",
    "PolicyEngine is 37 percent higher than the other model",
    "PolicyEngine exceeds the other model by 37 percent",
    "The other model is 37 percent below PolicyEngine",
    "PolicyEngine is 37 per cent above the other model",
    "The line averages 1.44 times today's line",
    "an average of about 1.44",
    "averaging roughly 1.44",
    "The model applies a 150 percent limit to people 65 and older",
    "The model assumes 33 percent take-up of newly eligible households",
    "The model raises premiums 16.5 percent",
    "The factors, averaging 1.0, vary by state",
    "The line averages roughly 1.1 times today's",
)


@pytest.mark.parametrize(
    "text",
    [
        "PolicyEngine models BHP in MN, NY and TN",
        "under 42 U.S.C. 1396a(a)(25) from 2031",
        "an income test of $580 a month, or $6,960 a year",
        "PolicyEngine applies 1.97 everywhere, in every year",
    ],
)
def test_both_guards_pass_the_law_and_policyengine_numbers(text):
    assert _pe_lines_builder().quoted_figure(text) is None
    assert mod._quoted_figure(text) is None


@pytest.mark.parametrize("figure", _FIGURES)
def test_both_guards_fail_closed_on_a_figure(figure):
    builder = _pe_lines_builder()
    assert builder.quoted_figure(figure) is not None
    assert mod._quoted_figure(figure) is not None
    with pytest.raises(ValueError, match="quote a Fiscal Lab figure"):
        builder.annotation("hr1428_poverty_line", "SNAP", f"partly: {figure}")


def test_both_guards_pass_every_committed_note_and_share_one_list(pe_lines):
    builder = _pe_lines_builder()
    assert builder.ALLOWED_NUMBERS == mod._ALLOWED_NUMBERS
    assert builder._QUOTES_A_FIGURE.pattern == mod._QUOTES_A_FIGURE.pattern
    assert builder._YEAR.pattern == mod._YEAR_TOKEN.pattern
    assert builder._NUMBER_TOKEN.pattern == mod._NUMBER_TOKEN.pattern
    for pe in pe_lines["lines"]:
        assert builder.quoted_figure(pe["annotation"]) is None
        assert mod._quoted_figure(pe["annotation"]) is None


def test_pe_lines_rewords_the_age_65_limit_and_the_factor_average():
    builder = _pe_lines_builder()
    sim, line = "hr1428_poverty_line", "Federal Medicaid and CHIP spending"
    factor = (
        "The coverage model applies one factor by state (averaging "
        "1.85) to every household; PolicyEngine applies 1.97 everywhere"
    )
    age = (
        "Fiscal Lab applies a 150 percent limit to people 65 and older in "
        "every state, PolicyEngine each state's own aged and disabled limit "
        "times 1.97"
    )
    text = builder.annotation(sim, line, f"no: {factor}. {age}")[1]
    assert text == (
        "Same policy input as Fiscal Lab's line: no. The coverage model "
        "applies one factor by state to every household; PolicyEngine "
        "applies 1.97 everywhere. Fiscal Lab applies a single limit to people "
        "65 and older in every state, PolicyEngine each state's own aged and "
        "disabled limit times 1.97."
    )
    for other in ("Premium tax credits", "Basic Health Program"):
        assert "averaging" not in builder.annotation(sim, other, f"partly: {factor}")[1]
    with pytest.raises(ValueError, match="matched 0 times"):
        builder.annotation(sim, line, f"no: {age}")
    with pytest.raises(ValueError, match="matched 0 times"):
        builder.annotation(sim, line, f"no: {factor}")


def test_pe_lines_refuses_a_rewording_for_an_unmodeled_line():
    builder = _pe_lines_builder()
    modeled = [{"simulation": sim, "line": line} for sim, line in builder.REWORDED]
    builder.check_rewordings_used(modeled)
    with pytest.raises(ValueError, match="does not model"):
        builder.check_rewordings_used(modeled[1:])
    # Each half of the key alone does not count as used.
    for half in (
        {**modeled[0], "line": "No such line"},
        {**modeled[0], "simulation": "hr1428_poverty_line"},
    ):
        with pytest.raises(ValueError, match="does not model"):
            builder.check_rewordings_used([half, *modeled[1:]])


@pytest.mark.parametrize(
    "later",
    [
        "LINES['test'] = []",
        "LINES |= {}",
        "LINES.update({})",
        "LINES['test'].append(1)",
        "LINES = {}",
        "LINES: dict = {}",
        "del LINES['test']",
        "for LINES in []:\n    pass",
        "MEDICAID_PRICE += 'x'",
        "(LINES := {})",
        "x, (LINES, y) = 1, (2, 3)",
        "def f():\n    global LINES\n    LINES = {}",
        "with open('x') as LINES:\n    pass",
        "_ = [0 for LINES['x'] in range(3)]",
        "a, *LINES = [1]",
        "def f():\n    global LINES\n    import json as LINES",
        "def f(LINES):\n    def g():\n        nonlocal LINES",
        "LINES.get('test').__imul__(2)",
        "LINES.__init__(test=[])",
        "[*[LINES]] = [{}]",
        "def f():\n    global LINES",
        "if True:\n    LINES = {}",
        "[LINES] = [{}]",
        "LINES.x = 1",
        "async def f():\n    async for LINES in g():\n        pass",
        "LINES.get('test').append('new')",
        "LINES.__setitem__('test', [])",
        "import json as LINES",
        "from json import loads as LINES",
    ],
)
def test_pe_lines_refuses_a_later_change_to_a_constant(later):
    builder = _pe_lines_builder()
    constants = "\n".join(
        f"{name} = 'note'" for name in sorted(builder._CONSTANTS - {"LINES"})
    )
    script = constants + "\nLINES = {'test': [MEDICAID_PRICE]}\n"
    assert builder.read_lines(script.encode()) == {"test": ["note"]}
    with pytest.raises(ValueError, match="compare.py"):
        builder.read_lines((script + later + "\n").encode())


def _line_bill(slug, rows, ranged):
    t2 = [
        {
            "label": label,
            "low": (central - 1) if ranged else None,
            "central": central,
            "high": (central + 1) if ranged else None,
            "total": False,
        }
        for label, central, _ in rows
    ]
    return {
        "slug": slug,
        "t2": {"rows": t2},
        "t1": {"rows": [{"label": label, "values": years} for label, _, years in rows]},
    }


def _line_data():
    four = [("A", 10.0, [1.0] * 10), ("B", 5.0, [0.5] * 10)]
    one = [("C", 2.0, [0.2] * 10), ("D", -1.0, [-0.1] * 10), ("E", 3.0, [0.3] * 10)]
    data = {
        "bills": [
            _line_bill("H_R_4849", four, True),
            _line_bill("H_R_1428", one, False),
        ]
    }
    spec = {
        "lines": [
            {"slug": "H_R_4849", "line": "a", "fiscal_lab_lines": ["A"]},
            {"slug": "H_R_1428", "line": "cd", "fiscal_lab_lines": ["C", "D"]},
        ]
    }
    return data, spec


def test_qc_lines_sums_the_named_score_table_lines():
    adapter = _adapter()
    data, spec = _line_data()
    assert adapter.extract_lines(data, spec) == [
        {
            "slug": "H_R_4849",
            "line": "a",
            "fiscal_lab_lines": ["A"],
            "central": "10.000",
            "low": "9.000",
            "high": "11.000",
        },
        {
            "slug": "H_R_1428",
            "line": "cd",
            "fiscal_lab_lines": ["C", "D"],
            "central": "1.000",
            "low": None,
            "high": None,
        },
    ]

    def broken(fn, message):
        d, s = _line_data()
        fn(d, s)
        with pytest.raises(ValueError, match=message):
            adapter.extract_lines(d, s)

    broken(lambda d, s: s["lines"][0].update(fiscal_lab_lines=["Z"]), "no line 'Z'")
    broken(lambda d, s: s["lines"][0].update(slug="H_R_1"), "line 'a' on H_R_1")
    broken(
        lambda d, s: d["bills"][0]["t1"]["rows"][0]["values"].__setitem__(0, 1.5),
        "years do not add up",
    )
    broken(
        lambda d, s: d["bills"][1]["t2"]["rows"][0].update(low=1.0, high=3.0),
        "line ranges",
    )
    broken(lambda d, s: d["bills"][0]["t1"]["rows"].pop(), "not unique")


def test_qc_release_compares_each_comparison_line_across_builds():
    adapter = _adapter()
    data, spec = _line_data()
    old = copy.deepcopy(data)
    for b in old["bills"]:
        sup = adapter.SUPERSEDED.get(b["slug"])
        b["figure"] = float(sup["central"]) if sup else 0.0
        b["low"] = float(sup["low"]) if sup else None
        b["high"] = float(sup["high"]) if sup else None

    def release(bills):
        return "const DATA = " + json.dumps({"bills": bills}) + ";"

    adapter.qc_release(release(old["bills"]), data, spec)
    changed = copy.deepcopy(old)
    changed["bills"][1]["t2"]["rows"][1]["central"] = -2.0
    with pytest.raises(ValueError, match="'D' differs in the release"):
        adapter.qc_release(release(changed["bills"]), data, spec)
    yearly = copy.deepcopy(old)
    yearly["bills"][0]["t1"]["rows"][0]["values"][3] = 1.5
    with pytest.raises(ValueError, match="'A' differs in the release"):
        adapter.qc_release(release(yearly["bills"]), data, spec)
    for case in ("low", "high"):
        ranged = copy.deepcopy(old)
        ranged["bills"][0]["t2"]["rows"][0][case] += 0.5
        with pytest.raises(ValueError, match="'A' differs in the release"):
            adapter.qc_release(release(ranged["bills"]), data, spec)
    missing = copy.deepcopy(old)
    del missing["bills"][0]["t2"]["rows"][0]
    del missing["bills"][0]["t1"]["rows"][0]
    with pytest.raises(ValueError, match="'A' differs in the release"):
        adapter.qc_release(release(missing["bills"]), data, spec)


def test_qc_lines_rejects_duplicate_annual_labels():
    data, spec = _line_data()
    annual = data["bills"][0]["t1"]["rows"]
    annual.insert(0, {"label": "A", "values": [0.0] * 10})
    with pytest.raises(ValueError, match="not unique"):
        _adapter().extract_lines(data, spec)


@pytest.mark.parametrize("endpoint", ["low", "high"])
def test_qc_lines_rejects_zero_range_endpoints_on_unranged_lines(endpoint):
    data, spec = _line_data()
    data["bills"][1]["t2"]["rows"][0][endpoint] = 0.0
    with pytest.raises(ValueError, match="line ranges"):
        _adapter().extract_lines(data, spec)


def test_comparison_rename_keeps_other_writer(tmp_path, monkeypatch, payload, pe_lines):
    monkeypatch.setattr(mod, "sync_lane_feed", lambda *a, **k: 1)
    path = tmp_path / "scorecard.db"
    mod.ingest(path)
    original = mod.stage_lines()
    assert original[0].claim_id() == "590f162e239a7fe966ec"
    db = ScorecardDB(path)
    try:
        db.add_results([_result(original[0], run_id="other", when="2026-12-03")])
    finally:
        db.close()

    extract, comparison = copy.deepcopy(payload), copy.deepcopy(pe_lines)
    for doc in (extract, comparison):
        doc["lines"][0]["line"] = "Renamed coverage"
    monkeypatch.setattr(mod, "load_extract", lambda **kw: extract)
    monkeypatch.setattr(mod, "load_pe_lines", lambda lines: comparison)
    assert mod.ingest(path)["line_results"] == 15
    with sqlite3.connect(path) as conn:
        assert conn.execute(
            "SELECT claim_id FROM pe_results WHERE run_id = 'other'"
        ).fetchall() == [(original[0].claim_id(),)]
    renamed = mod.stage_lines()
    assert "Renamed coverage" in renamed[0].publication["pe_counterpart"]
    assert [s.claim_id() for s in renamed] == [s.claim_id() for s in original]


def test_changed_page_rename_explains_name_refusal(tmp_path, monkeypatch):
    adapter = _adapter()
    _serve(adapter, monkeypatch, b"changed", b"pinned")
    dest = tmp_path / "dashboard.html"
    dest.write_bytes(b"pinned")

    def refuse(part, saved):
        assert Path(part).read_bytes() == b"changed"
        assert saved != dest
        raise OSError(errno.ENAMETOOLONG, "injected rename failure")

    monkeypatch.setattr(adapter.os, "replace", refuse)
    with pytest.raises(ValueError, match="differs from the pinned build") as exc:
        adapter.fetch(dest)
    assert exc.value.__cause__.errno == errno.ENAMETOOLONG
    assert dest.read_bytes() == b"pinned"
    assert list(tmp_path.iterdir()) == [dest]

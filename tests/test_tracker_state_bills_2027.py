"""Lane tracker-state-bills-2027: each state bill the state legislative
tracker approves and scores reaches the scorecard by a daily pull request.

Everything runs offline, on fixtures shaped like the tracker's REST answers
(tests/fixtures/tracker_state_bills_2027/): a published, scored bill becomes
claims; a bill in review, unapproved or unscored is skipped, as is one the
2026 snapshot holds; a multi-year comparison is staged but not compared; a
changed bill is updated with its earlier estimate kept; a rerun stages
nothing; and neither the tracker's address nor its key is written anywhere.
The workflow's shape is pinned at the end."""

import copy
import hashlib
import importlib.util
import io
import json
import re
import shutil
import sqlite3
import urllib.error
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from scorecard_db import ingest_tracker_state_bills_2027 as lane
from scorecard_db import sync_tracker_state_bills as sync
from scorecard_db.db import LATEST_RESULT_ID_SQL, LOCAL_AREA_DATASET
from scorecard_db.models import CalibrationRelationship as CR
from scorecard_db.models import STANDARD_CONDITIONS, ComparisonStatus, Metric

REPO = Path(__file__).resolve().parent.parent
FIXTURES = REPO / "tests" / "fixtures" / "tracker_state_bills_2027"
SRC = REPO / "sources" / "tracker-state-bills-2027"
EXTRACT = REPO / "data" / "externals" / "tracker-state-bills-2027.json"
WORKFLOW = REPO / ".github" / "workflows" / "tracker-state-bills-pr.yml"
SCRIPT = REPO / ".github" / "scripts" / "tracker_state_bills_pr.sh"
TRACKER_WORKFLOWS = REPO.parent / "state-legislative-tracker" / ".github" / "workflows"

URL = "https://sentinelproject.supabase.co"
KEY = "sb_publishable_SENTINEL_tracker_key_0123456789"
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoiYW5vbiJ9.SENTINELsignature0123456789"
FIRST = datetime(2027, 1, 21, 15, 0, 7, tzinfo=timezone.utc)
SECOND = datetime(2027, 1, 22, 15, 0, 9, tzinfo=timezone.utc)
RELEASE = "populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def adapter():
    return _load("tracker_state_bills_2027_adapter", SRC / "adapter.py")


def tables(edit=None):
    out = {
        name: json.loads((FIXTURES / f"{name}.json").read_text())
        for name in ("research", "reform_impacts", "validation_metadata")
    }
    if edit:
        edit(out)
    return out


class Tracker:
    """Answers the REST requests fetch makes from fixture tables, and
    records each request."""

    def __init__(self, data):
        self.data, self.requests = data, []

    def __call__(self, request, timeout):
        self.requests.append(request)
        parts = urllib.parse.urlsplit(request.full_url)
        table = parts.path.rsplit("/", 1)[-1]
        query = dict(urllib.parse.parse_qsl(parts.query))
        rows = self.data[table]
        if "id" in query:
            ids = query["id"].removeprefix("in.(").removesuffix(")").split(",")
            rows = [r for r in rows if r["id"] in ids]
        offset, limit = int(query.get("offset", 0)), int(query["limit"])
        return io.BytesIO(json.dumps(rows[offset : offset + limit]).encode())


def fetched(data=None, now=FIRST, key=KEY):
    tracker = Tracker(data or tables())
    env = {sync.URL_ENV: URL, sync.KEY_ENV: key}
    return sync.fetch(env=env, opener=tracker, now=now), tracker


@pytest.fixture
def repo(tmp_path):
    """A repository with the 2026 snapshot and the lane's committed files."""
    root = tmp_path / "repo"
    shutil.copytree(
        REPO / "sources" / "tracker-state-bills" / "raw",
        root / "sources" / "tracker-state-bills" / "raw",
    )
    (root / "sources" / "tracker-state-bills-2027").mkdir(parents=True)
    for name in ("source.json", "annotations.json", "adapter.py"):
        shutil.copy(SRC / name, root / "sources" / "tracker-state-bills-2027" / name)
    return root


def staged_rows(adapter, root):
    src = root / "sources" / "tracker-state-bills-2027"
    return adapter.parse(adapter.load(src / "raw", src / "source.json"))


def changed(data):
    """The tracker re-scores Georgia HB12 on a newer engine, and its fiscal
    note is revised."""
    impact = next(r for r in data["reform_impacts"] if r["id"] == "ga-hb12-2027")
    impact.update(
        computed_at="2027-01-22T10:30:00+00:00",
        policyengine_us_version="2.2.2",
        budgetary_impact={"stateRevenueImpact": -702500000.0},
    )
    vm = next(r for r in data["validation_metadata"] if r["id"] == "ga-hb12-2027")
    vm["comparisons"][0]["estimate"] = -690000000.0


# ============== fetch ==============


def test_fetch_takes_approved_scored_state_bills_only():
    out, tracker = fetched()
    ids = [b["id"] for b in out["bills"]]
    # published, approved and scored; al-hb527 is dropped later, by stage
    assert ids == ["al-hb527", "ga-hb12-2027", "ks-sb1-2027", "ny-s100-2027"]
    # in review (oh), not approved (tx) and federal rows never come through;
    # an approved bill without a computed result is named, not taken
    assert out["skipped"] == [
        {"id": "mi-hb9-2027", "reason": "no computed reform_impacts row"}
    ]
    assert out["taken_at"] == "2027-01-21T15:00:07Z"
    first = urllib.parse.urlsplit(tracker.requests[0].full_url)
    query = dict(urllib.parse.parse_qsl(first.query))
    assert first.path == "/rest/v1/research"
    assert query["status"] == "eq.published"
    assert query["approved_at"] == "not.is.null"
    assert query["state"] == "not.in.(US,all)"


def test_a_record_holds_only_the_columns_the_lane_uses():
    out, _ = fetched()
    ga = next(b for b in out["bills"] if b["id"] == "ga-hb12-2027")
    assert set(ga) == {"id", "research", "reform_impacts", "validation_metadata"}
    assert tuple(ga["research"]) == sync.RESEARCH_COLUMNS
    assert "key_findings" not in ga["research"]
    assert ga["reform_impacts"]["budgetary_impact"] == {
        "stateRevenueImpact": -697798094.0
    }
    # model_notes is TEXT holding JSON; only the year and route are kept
    assert ga["reform_impacts"]["model_notes"] == {
        "analysis_year": 2027,
        "scored_via": "public_api",
    }
    assert "reform_params" not in ga["reform_impacts"]
    for row in ga["validation_metadata"]["comparisons"]:
        assert tuple(row) == sync.COMPARISON_KEYS


def test_a_new_key_goes_in_apikey_only_and_an_old_one_in_both():
    _, tracker = fetched()
    headers = {k.lower(): v for k, v in tracker.requests[0].header_items()}
    assert headers["apikey"] == KEY and "authorization" not in headers
    _, tracker = fetched(key=JWT)
    headers = {k.lower(): v for k, v in tracker.requests[0].header_items()}
    assert headers["authorization"] == f"Bearer {JWT}"


def test_fetch_pages_through_long_answers(monkeypatch):
    monkeypatch.setattr(sync, "PAGE", 2)
    out, tracker = fetched()
    assert len(out["bills"]) == 4
    offsets = [
        dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.full_url).query))["offset"]
        for r in tracker.requests
        if "/research?" in r.full_url
    ]
    assert offsets == ["0", "2", "4", "6", "8"]


# ============== no secret is written ==============


def _no_secret(text: str):
    assert URL not in text and "sentinelproject" not in text
    assert KEY not in text and JWT not in text
    assert "SENTINEL" not in text


def test_no_secret_reaches_the_records_the_snapshot_or_the_logs(
    repo, tmp_path, monkeypatch, capsys
):
    tracker = Tracker(tables())
    monkeypatch.setattr(sync.urllib.request, "urlopen", tracker)
    monkeypatch.setattr(
        sync, "datetime", type("D", (), {"now": staticmethod(lambda tz: FIRST)})
    )
    monkeypatch.setenv(sync.URL_ENV, URL)
    monkeypatch.setenv(sync.KEY_ENV, KEY)
    out = tmp_path / "out" / "bills.json"
    assert sync.main(["fetch", "--out", str(out)]) == 0
    plan, summary = tmp_path / "plan.json", tmp_path / "summary.md"
    args = ["stage", "--repo", str(repo), "--fetched", str(out)]
    assert sync.main(args + ["--plan", str(plan), "--summary", str(summary)]) == 0
    logs = capsys.readouterr()
    written = [p for p in repo.rglob("*") if p.is_file()] + [out, plan, summary]
    for text in [logs.out, logs.err] + [p.read_text() for p in written]:
        _no_secret(text)


@pytest.mark.parametrize(
    "error",
    [
        urllib.error.HTTPError(
            f"{URL}/rest/v1/research?apikey={KEY}", 401, KEY, {}, None
        ),
        urllib.error.URLError(f"cannot reach {URL} with {KEY}"),
        ValueError(f"unknown url type: {URL}?{KEY}"),
    ],
)
def test_an_error_names_the_table_and_status_only(error, capsys, monkeypatch):
    def opener(request, timeout):
        raise error

    with pytest.raises(sync.SyncError) as caught:
        sync.fetch(env={sync.URL_ENV: URL, sync.KEY_ENV: KEY}, opener=opener)
    _no_secret(str(caught.value))
    assert caught.value.__cause__ is None and caught.value.__suppress_context__
    monkeypatch.setattr(sync.urllib.request, "urlopen", opener)
    monkeypatch.setenv(sync.URL_ENV, URL)
    monkeypatch.setenv(sync.KEY_ENV, KEY)
    assert sync.main(["fetch", "--out", "/nonexistent/never-written.json"]) == 1
    logs = capsys.readouterr()
    _no_secret(logs.out + logs.err)
    assert "reading research failed" in logs.err


def test_fetch_refuses_a_missing_key_or_a_plain_http_address():
    with pytest.raises(sync.SyncError, match="must both be set"):
        sync.fetch(env={sync.URL_ENV: URL}, opener=Tracker(tables()))
    with pytest.raises(sync.SyncError, match="not an https address") as caught:
        sync.fetch(
            env={sync.URL_ENV: URL.replace("https", "http"), sync.KEY_ENV: KEY},
            opener=Tracker(tables()),
        )
    _no_secret(str(caught.value))


def test_the_committed_snapshots_carry_no_credentials_or_address():
    for path in sorted((SRC / "raw").glob("*.json")) if (SRC / "raw").is_dir() else []:
        text = path.read_text()
        assert "supabase.co" not in text
        assert "service_role" not in text
        assert not re.search(r"eyJ[A-Za-z0-9_-]{20,}", text)
        assert not re.search(r"\bsb_(?:publishable|secret)_", text)


# ============== stage ==============


def test_a_published_scored_bill_is_staged_and_the_2026_lane_skipped(repo):
    out, _ = fetched()
    plan, summary = sync.stage(repo, out)
    assert plan["action"] == "stage"
    assert plan["new"] == ["ga-hb12-2027", "ks-sb1-2027", "ny-s100-2027"]
    assert plan["updated"] == [] and plan["withdrawn"] == []
    # al-hb527 is in the 2026 snapshot, so it stays in tracker-state-bills
    assert plan["in_2026_lane"] == 1 and "al-hb527" not in summary
    assert plan["not_scored"] == ["mi-hb9-2027"]
    assert plan["title"] == "Add 3 state bills the tracker approved to the scorecard"
    path = repo / plan["snapshot"]
    assert path.name == "tracker-state-bills-2027-20270121T150007Z.json"
    pins = json.loads((repo / sync.LANE_DIR / "source.json").read_text())["raw_sha256"]
    assert pins == {path.name: hashlib.sha256(path.read_bytes()).hexdigest()}
    snapshot = json.loads(path.read_text())
    assert [b["change"] for b in snapshot["bills"]] == ["new"] * 3
    assert snapshot["_snapshot"]["counts"] == {"new": 3, "updated": 0}
    assert "| [`ga-hb12-2027`](https://policyengine.org/us/report/" in summary


def test_a_rerun_stages_nothing(repo):
    out, _ = fetched()
    sync.stage(repo, out)
    before = sorted(p.relative_to(repo) for p in repo.rglob("*"))
    source = (repo / sync.LANE_DIR / "source.json").read_bytes()
    again, _ = fetched(now=SECOND)
    plan, summary = sync.stage(repo, again)
    assert plan["action"] == "none" and summary is None
    assert plan["new"] == plan["updated"] == []
    assert sorted(p.relative_to(repo) for p in repo.rglob("*")) == before
    assert (repo / sync.LANE_DIR / "source.json").read_bytes() == source


def test_a_changed_bill_is_staged_as_an_update_showing_old_and_new(repo):
    sync.stage(repo, fetched()[0])
    plan, summary = sync.stage(repo, fetched(tables(changed), now=SECOND)[0])
    assert plan["action"] == "stage"
    assert plan["new"] == [] and plan["updated"] == ["ga-hb12-2027"]
    assert plan["title"] == "Update 1 state bill from the tracker in the scorecard"
    snapshot = json.loads((repo / plan["snapshot"]).read_text())
    assert [(b["id"], b["change"]) for b in snapshot["bills"]] == [
        ("ga-hb12-2027", "updated")
    ]
    assert "PolicyEngine estimate −$697.8M → −$702.5M" in summary
    assert "engine policyengine-us 2.2.1 → policyengine-us 2.2.2" in summary
    assert "(FY2028) −$680.0M → −$690.0M" in summary
    pins = json.loads((repo / sync.LANE_DIR / "source.json").read_text())["raw_sha256"]
    assert len(pins) == 2


def test_a_withdrawn_bill_is_named_and_kept(repo, capsys):
    sync.stage(repo, fetched()[0])

    def unpublish(data):
        data["research"] = [r for r in data["research"] if r["id"] != "ks-sb1-2027"]

    plan, _ = sync.stage(repo, fetched(tables(unpublish), now=SECOND)[0])
    assert plan["action"] == "none" and plan["withdrawn"] == ["ks-sb1-2027"]


def test_stage_refuses_records_it_cannot_trust(repo):
    out, _ = fetched()
    bad = copy.deepcopy(out)
    bad["bills"][1]["id"] = "GA HB12; rm -rf"
    with pytest.raises(sync.SyncError):
        sync.stage(repo, bad)
    bad = copy.deepcopy(out)
    bad["bills"][1]["extra"] = 1
    with pytest.raises(sync.SyncError):
        sync.stage(repo, bad)
    bad = copy.deepcopy(out)
    bad["taken_at"] = "yesterday"
    with pytest.raises(sync.SyncError):
        sync.stage(repo, bad)


def test_tracker_text_cannot_mention_anyone_in_the_pull_request(repo):
    def mention(data):
        data["research"][0]["title"] = "Georgia HB12 | by @someone"
        data["research"][1]["app_report_url"] = "https://evil.example/x) [click"

    _, summary = sync.stage(repo, fetched(tables(mention))[0])
    assert "@someone" not in summary and "\\| by @​someone" in summary
    assert "evil.example" not in summary and "| `ks-sb1-2027` |" in summary


# ============== adapter ==============


def test_each_comparison_row_becomes_a_claim(adapter, repo):
    sync.stage(repo, fetched()[0])
    rows = staged_rows(adapter, repo)
    got = [
        (
            r["bill"],
            r["claim_source"],
            r["tier"],
            r["kind"],
            r["period_basis"],
            r["period"],
            r["tax_year"],
            r["value"],
        )
        for r in rows
    ]
    assert got == [
        (
            "ga-hb12-2027",
            "ga_fiscal_note",
            "official",
            "fiscal_note",
            "state_fiscal_year",
            2028,
            2027,
            -680e6,
        ),
        (
            "ga-hb12-2027",
            "gbpi",
            "think_tank",
            "third_party",
            "year_unstated",
            2027,
            2027,
            -720e6,
        ),
        (
            "ga-hb12-2027",
            "itep",
            "think_tank",
            "third_party",
            "fiscal_years_total",
            2031,
            None,
            -3.6e9,
        ),
        # no comparison rows: a fiscal-note claim without a value
        (
            "ks-sb1-2027",
            "ks_fiscal_note",
            "official",
            "fiscal_note",
            "no_estimate",
            2027,
            2027,
            None,
        ),
        (
            "ny-s100-2027",
            "ny_legislature",
            "approximation",
            "third_party",
            "tax_year",
            2028,
            2028,
            -400e6,
        ),
        (
            "ny-s100-2027",
            "ny_executive",
            "official",
            "revenue_estimate",
            "state_fiscal_year",
            2028,
            2027,
            -550e6,
        ),
        (
            "ny-s100-2027",
            "fiscal_policy_institute",
            "think_tank",
            "third_party",
            "multi_year_unstated",
            2027,
            None,
            -2.5e9,
        ),
        (
            "ny-s100-2027",
            "ny_fiscal_note",
            "official",
            "fiscal_note",
            "no_estimate",
            2027,
            2027,
            None,
        ),
    ]
    # the kind-scorecard row is the scorecard's own claim for another bill
    assert not any("HB1001" in r["source_name"] for r in rows)
    itep = rows[2]
    assert (itep["period_start"], itep["period_end"], itep["window_kind"]) == (
        2027,
        2031,
        "total",
    )
    assert rows[0]["fy"] == "2027-28" and rows[0]["time_basis"] == "fiscal_year"
    assert all(
        r["status"] == ("suppressed" if r["value"] is None else "ok") for r in rows
    )


@pytest.mark.parametrize(
    "window, multi, year, expected",
    [
        (None, False, 2027, ("year_unstated", 2027, 2027)),
        ("FY2028", False, 2027, ("state_fiscal_year", 2028, 2027)),
        ("FY2027-28", False, 2027, ("state_fiscal_year", 2028, 2027)),
        ("FY 2027 - 2028", False, 2027, ("state_fiscal_year", 2028, 2027)),
        ("2028", False, 2027, ("tax_year", 2028, 2028)),
        ("TY2027", False, 2027, ("tax_year", 2027, 2027)),
        ("first full year", False, 2027, ("window_unread", 2027, 2027)),
        ("FY2027-2031", True, 2027, ("fiscal_years_total", 2031, None)),
        ("2027-2036", True, 2027, ("window_total", 2036, None)),
        ("biennium", True, 2027, ("multi_year_unstated", 2027, None)),
        ("10 years", True, 2028, ("multi_year_unstated", 2028, None)),
    ],
)
def test_windows_become_periods(adapter, window, multi, year, expected):
    p = adapter.claim_period(window, multi, year)
    assert (p["period_basis"], p["period"], p["tax_year"]) == expected


@pytest.mark.parametrize(
    "row, slug",
    [
        (
            {
                "source": "Iowa Legislative Services Agency",
                "tier": "official",
                "kind": "revenue_estimate",
            },
            "ia_fiscal_note",
        ),
        (
            {
                "source": "Michigan House Fiscal Agency",
                "tier": "official",
                "kind": "revenue_estimate",
            },
            "ia_fiscal_note",
        ),
        (
            {
                "source": "Governor's Office of Planning and Budget",
                "tier": "official",
                "kind": "revenue_estimate",
            },
            "ia_executive",
        ),
        (
            {
                "source": "Senate Republican caucus",
                "tier": "official",
                "kind": "revenue_estimate",
            },
            "ia_legislature",
        ),
        (
            {
                "source": "Oklahoma Tax Commission",
                "tier": "official",
                "kind": "revenue_estimate",
            },
            "ia_fiscal_note",
        ),
        (
            {"source": "Anything", "tier": "think_tank", "kind": "fiscal_note"},
            "ia_fiscal_note",
        ),
        (
            {
                "source": "Georgia Budget and Policy Institute (with ITEP)",
                "tier": "think_tank",
                "kind": "third_party",
            },
            "gbpi",
        ),
        (
            {
                "source": "Institute on Taxation and Economic Policy",
                "tier": "think_tank",
                "kind": "third_party",
            },
            "itep",
        ),
        (
            {
                "source": "Iowa Policy Project",
                "tier": "approximation",
                "kind": "third_party",
            },
            "iowa_policy_project",
        ),
        ({"source": "JCT", "tier": "approximation", "kind": "third_party"}, "ia_jct"),
    ],
)
def test_sources_take_the_slugs_earlier_lanes_use(adapter, row, slug):
    assert adapter.claim_source("IA", row) == slug


def test_the_adapter_refuses_an_unpinned_or_altered_snapshot(adapter, repo):
    sync.stage(repo, fetched()[0])
    src = repo / "sources" / "tracker-state-bills-2027"
    (path,) = (src / "raw").glob("*.json")
    path.write_text(path.read_text().replace("-680000000.0", "-1.0"))
    with pytest.raises(ValueError, match="pinned SHA-256"):
        adapter.load(src / "raw", src / "source.json")
    shutil.copy(path, src / "raw" / "tracker-state-bills-2027-20270130T000000Z.json")
    with pytest.raises(ValueError, match="not the pinned"):
        adapter.load(src / "raw", src / "source.json")


# ============== ingest ==============


def _ingest(adapter, root, tmp_path, monkeypatch, name="s.db"):
    rows = staged_rows(adapter, root)
    externals = tmp_path / "externals.json"
    externals.write_text(json.dumps(rows))
    feed = tmp_path / "data" / "lanes.json"
    feed.parent.mkdir(exist_ok=True)
    if not feed.exists():
        shutil.copy(REPO / "data" / "lanes.json", feed)
    monkeypatch.setattr(lane, "REPO", tmp_path)
    db = tmp_path / name
    counts = lane.ingest(db, externals)
    return rows, db, counts


def _latest(db):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    out = conn.execute(
        f"""SELECT s.*, r.computed_value, r.status AS pe_status, r.engine_version,
                   r.data_bundle, r.dataset, r.annotations, r.pe_construction
            FROM external_scores s JOIN pe_results r ON r.id = {LATEST_RESULT_ID_SQL}
            ORDER BY s.source, s.period"""
    ).fetchall()
    conn.close()
    return out


def test_claims_carry_the_tracker_s_published_estimate(
    adapter, repo, tmp_path, monkeypatch
):
    sync.stage(repo, fetched()[0])
    rows, db, counts = _ingest(adapter, repo, tmp_path, monkeypatch)
    assert counts == {"claims": 8, "results": 8}
    scores = lane.stage(rows)
    assert {s.metric for s in scores} == {Metric.REVENUE_CHANGE}
    assert {s.calibration_relationship for s in scores} == {CR.HELD_OUT}
    for s in scores:
        assert set(s.conditions) <= STANDARD_CONDITIONS
        assert s.publication["registry"] == lane.REGISTRY_MARK
        assert s.source_model == lane.SOURCE_MODEL
    latest = {(r["source"], r["period"]): r for r in _latest(db)}
    fiscal = latest[("ga_fiscal_note", 2028)]
    # FY2028 is filed from tax year 2027, the tracker's analysis year
    assert fiscal["value"] == -680e6 and fiscal["computed_value"] == -697798094.0
    assert fiscal["pe_status"] == ComparisonStatus.CONSTRUCTED.value
    assert (fiscal["engine_version"], fiscal["data_bundle"], fiscal["dataset"]) == (
        "2.2.1",
        RELEASE,
        LOCAL_AREA_DATASET,
    )
    assert "Individual income tax line only" in fiscal["annotations"]
    assert "policyengine.org/us/report/" in fiscal["annotations"]
    # a multi-year row is staged, and not compared
    itep = latest[("itep", 2031)]
    assert itep["value"] == -3.6e9 and itep["computed_value"] is None
    assert itep["pe_status"] == ComparisonStatus.NOT_COMPUTED.value
    assert "Not compared" in itep["annotations"]
    fpi = latest[("fiscal_policy_institute", 2027)]
    assert fpi["computed_value"] is None and fpi["pe_status"] == "not_computed"
    # a bill with no comparison rows: a fiscal-note claim without a value
    ks = latest[("ks_fiscal_note", 2027)]
    assert ks["value"] is None and ks["status"] == "suppressed"
    assert ks["computed_value"] == -41250000.0 and ks["pe_status"] == "constructed"
    assert "through API v2" in ks["pe_construction"]
    # a sponsor's 2028 figure against the tracker's 2027 estimate
    sponsor = latest[("ny_legislature", 2028)]
    assert sponsor["pe_status"] == ComparisonStatus.CONCEPT_MISMATCH.value
    ny = latest[("ny_executive", 2028)]
    assert ny["data_bundle"] == "policyengine-us-data@1.48.0" and ny["dataset"] is None


def test_an_update_keeps_the_earlier_estimate_in_the_history(
    adapter, repo, tmp_path, monkeypatch
):
    sync.stage(repo, fetched()[0])
    sync.stage(repo, fetched(tables(changed), now=SECOND)[0])
    rows, db, counts = _ingest(adapter, repo, tmp_path, monkeypatch)
    # Georgia's three claims each hold both scoring runs
    assert counts == {"claims": 8, "results": 11}
    latest = {(r["source"], r["period"]): r for r in _latest(db)}
    fiscal = latest[("ga_fiscal_note", 2028)]
    assert fiscal["value"] == -690e6
    assert (fiscal["computed_value"], fiscal["engine_version"]) == (
        -702500000.0,
        "2.2.2",
    )
    # the tracker compared the row with its earlier estimate
    assert "compared this row with -$697.8M" in fiscal["annotations"]
    conn = sqlite3.connect(db)
    history = conn.execute(
        "SELECT computed_value FROM pe_results WHERE claim_id = ? ORDER BY computed_at",
        (fiscal["claim_id"],),
    ).fetchall()
    conn.close()
    assert history == [(-697798094.0,), (-702500000.0,)]


def test_the_ingest_is_idempotent_and_owns_only_its_rows(
    adapter, repo, tmp_path, monkeypatch
):
    sync.stage(repo, fetched()[0])
    _, db, counts = _ingest(adapter, repo, tmp_path, monkeypatch)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO external_scores (claim_id, source, publication, reform_key, "
        "reform_json, metric, unit_concept, period, time_basis, value_kind, status, "
        "calibration_relationship) VALUES ('other', 'ga_fiscal_note', "
        "'{\"registry\": \"state_legislative_tracker\"}', 'k', '{}', "
        "'revenue_change', 'usd', 2026, 'annual', 'usd', 'ok', 'held_out')"
    )
    conn.commit()
    before = conn.execute("SELECT COUNT(*) FROM pe_results").fetchone()
    conn.close()
    _, db, again = _ingest(adapter, repo, tmp_path, monkeypatch)
    assert again == counts
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM pe_results").fetchone() == before
    assert conn.execute(
        "SELECT COUNT(*) FROM external_scores WHERE claim_id = 'other'"
    ).fetchone() == (1,)
    lanes = dict(conn.execute("SELECT lane, stage FROM lanes"))
    conn.close()
    assert lanes[lane.LANE_ID] == "computed"
    feed = json.loads((tmp_path / "data" / "lanes.json").read_text())
    entry = next(e for e in feed["lanes"] if e["id"] == lane.LANE_ID)
    assert entry["updated"] == "2027-01-21" and entry["country"] == "US"


def test_an_empty_lane_is_registered(tmp_path, monkeypatch):
    externals = tmp_path / "externals.json"
    externals.write_text("[]")
    (tmp_path / "data").mkdir()
    shutil.copy(REPO / "data" / "lanes.json", tmp_path / "data" / "lanes.json")
    monkeypatch.setattr(lane, "REPO", tmp_path)
    assert lane.ingest(tmp_path / "s.db", externals) == {"claims": 0, "results": 0}
    conn = sqlite3.connect(tmp_path / "s.db")
    assert conn.execute(
        "SELECT stage, updated_at FROM lanes WHERE lane = ?", (lane.LANE_ID,)
    ).fetchone() == ("registered", lane.REGISTERED)
    conn.close()


def test_every_annotation_has_a_basis():
    spec = json.loads((SRC / "annotations.json").read_text())
    ids = [a["id"] for a in spec["annotations"]]
    assert len(ids) == len(set(ids))
    assert all(a["basis"] and a["text"] for a in spec["annotations"])


# ============== the committed lane ==============


def test_the_committed_extract_is_the_adapters_output(adapter):
    assert adapter.parse() == json.loads(EXTRACT.read_text())


def test_the_committed_snapshots_are_pinned():
    pins = json.loads((SRC / "source.json").read_text())["raw_sha256"]
    raw = sorted((SRC / "raw").glob("*.json")) if (SRC / "raw").is_dir() else []
    assert sorted(p.name for p in raw) == sorted(pins)
    for path in raw:
        assert hashlib.sha256(path.read_bytes()).hexdigest() == pins[path.name]


def test_the_lane_in_the_built_database():
    db = REPO / "data" / "scorecard.db"
    if not db.exists():
        pytest.skip("scorecard.db not built")
    rows = json.loads(EXTRACT.read_text())
    conn = sqlite3.connect(db)
    marked = conn.execute(
        "SELECT COUNT(*) FROM external_scores WHERE json_extract(publication, "
        "'$.registry') = ?",
        (lane.REGISTRY_MARK,),
    ).fetchone()[0]
    stage = conn.execute(
        "SELECT stage FROM lanes WHERE lane = ?", (lane.LANE_ID,)
    ).fetchone()[0]
    conn.close()
    assert marked == len(rows)
    assert stage == ("computed" if rows else "registered")
    feed = json.loads((REPO / "data" / "lanes.json").read_text())
    assert lane.LANE_ID in {e["id"] for e in feed["lanes"]}


# ============== the workflow ==============


def workflow():
    return yaml.safe_load(WORKFLOW.read_text())


def _secrets(node) -> set[str]:
    return set(re.findall(r"secrets\.([A-Z_]+)", json.dumps(node)))


def test_the_workflow_runs_on_a_schedule_and_by_hand_only():
    on = workflow()[True]
    assert set(on) == {"schedule", "workflow_dispatch"}
    assert workflow()["permissions"] == {"contents": "read"}
    for job in workflow()["jobs"].values():
        assert job["permissions"] == {"contents": "read"}


def test_it_runs_after_the_tracker_s_daily_pipeline():
    (entry,) = workflow()[True]["schedule"]
    minute, hour = map(int, entry["cron"].split()[:2])
    tracker = TRACKER_WORKFLOWS / "bill-refresh.yml"
    if tracker.exists():
        crons = re.findall(r'cron:\s*"(\d+) (\d+) ', tracker.read_text())
        assert crons and all((hour, minute) > (int(h), int(m)) for m, h in crons)
    assert (hour, minute) > (13, 30)  # and after the tracker's auto-encode run


def test_each_secret_is_named_by_one_step_of_the_job_that_needs_it():
    jobs = workflow()["jobs"]
    assert _secrets(jobs["build"]) == set()
    (fetch,) = [s for s in jobs["fetch"]["steps"] if _secrets(s)]
    assert _secrets(fetch) == {"TRACKER_SUPABASE_URL", "TRACKER_SUPABASE_ANON_KEY"}
    assert "python3 -I scorecard_db/sync_tracker_state_bills.py fetch" in fetch["run"]
    (token,) = [s for s in jobs["propose"]["steps"] if _secrets(s)]
    assert _secrets(token) == {"APP_ID", "APP_PRIVATE_KEY"}
    assert token["uses"].startswith("actions/create-github-app-token@")
    assert token["with"]["permission-contents"] == "write"
    assert token["with"]["permission-pull-requests"] == "write"
    assert "permission-workflows" not in token["with"]
    for name, job in jobs.items():
        assert "secrets." not in json.dumps(job.get("env", {})), name
    assert "secrets." not in json.dumps(workflow().get("env", {}))


def test_the_jobs_that_hold_credentials_pin_their_actions():
    jobs = workflow()["jobs"]
    for name in ("fetch", "propose"):
        for step in jobs[name]["steps"]:
            if "uses" in step:
                assert re.match(r"^[\w-]+/[\w-]+@[0-9a-f]{40}$", step["uses"]), step
            if step.get("uses", "").startswith("actions/checkout@"):
                assert step["with"]["persist-credentials"] is False
    checkout = jobs["build"]["steps"][0]
    assert checkout["with"]["persist-credentials"] is False


def test_the_build_runs_ci_s_checks_with_ci_s_python():
    ci = yaml.safe_load((REPO / ".github" / "workflows" / "ci.yml").read_text())
    ci_steps = ci["jobs"]["python"]["steps"]
    script = SCRIPT.read_text()
    ruff = next(s["run"] for s in ci_steps if "ruff format" in s.get("run", ""))
    suite = next(s["run"] for s in ci_steps if "pytest tests/" in s.get("run", ""))
    assert " ".join(ruff.split()[1:]) in script.replace("\n", " ")
    assert " ".join(suite.split()[2:]) in " ".join(script.split())
    setup = next(
        s
        for s in workflow()["jobs"]["build"]["steps"]
        if s.get("uses", "").startswith("astral-sh/setup-uv")
    )
    ci_setup = next(
        s for s in ci_steps if s.get("uses", "").startswith("astral-sh/setup-uv")
    )
    assert setup["with"]["python-version"] == ci_setup["with"]["python-version"]


def test_a_proposal_may_change_only_the_lane_and_derived_data():
    script = SCRIPT.read_text()
    derived = re.search(r"^DERIVED='([^']+)'", script, re.M).group(1)
    for path in (
        "data/populations.json",
        "data/lanes.json",
        "data/externals/tracker-state-bills-2027.json",
        "app/public/data/lanes.json",
    ):
        assert re.match(derived, path), path
    for path in (
        ".github/workflows/ci.yml",
        "scorecard_db/build_db.py",
        "tests/test_ci_gates.py",
        "app/src/data.ts",
        "data/scorecard.db",
    ):
        assert not re.match(derived, path), path
    assert '[[ "$path" != *..* ]]' in script
    assert "never merges" in script and "gh pr merge" not in script

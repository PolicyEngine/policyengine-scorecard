"""Reruns, overlapping writers and latest-value lane accounting (#264)."""

import shutil
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from scorecard_db import (
    ingest_aspe_welfare_indicators,
    ingest_ca_fiscal_notes,
    ingest_census_stc,
    ingest_fns_snap_rates,
    ingest_harvest,
    ingest_irs_eitc_participation,
    ingest_platform,
    ingest_solo,
    ingest_uk_childcare_100k,
    ingest_urban,
)
from scorecard_db import ingest_uk_ab2025 as ab
from scorecard_db.db import ScorecardDB
from scorecard_db.models import ComparisonStatus, PEResult

DATA = Path(__file__).resolve().parents[1] / "data"


def watch_writers(monkeypatch, path, statement):
    """Try a second writer at exactly the vulnerable SQL boundary."""
    connect = sqlite3.connect
    blocked = []

    class Connection(sqlite3.Connection):
        def probe(self, sql):
            if sql.strip().upper().startswith(statement):
                other = connect(path, timeout=0)
                try:
                    other.execute("BEGIN IMMEDIATE")
                except sqlite3.OperationalError as exc:
                    assert "locked" in str(exc)
                    blocked.append(True)
                else:
                    blocked.append(False)
                finally:
                    other.close()

        def execute(self, sql, *args):
            self.probe(sql)
            return super().execute(sql, *args)

        def executemany(self, sql, rows):
            self.probe(sql)
            return super().executemany(sql, rows)

    monkeypatch.setattr(sqlite3, "connect", lambda p: connect(p, factory=Connection))
    return blocked


def test_constructor_serializes_view_check_without_header_churn(tmp_path, monkeypatch):
    path = tmp_path / "db"
    blocked = watch_writers(
        monkeypatch, path, "SELECT SQL FROM SQLITE_MASTER WHERE TYPE='VIEW'"
    )
    ScorecardDB(path).close()
    before = path.read_bytes()
    ScorecardDB(path).close()
    assert path.read_bytes() == before
    assert blocked == [True, True]


@pytest.mark.parametrize("module", [ingest_urban, ingest_platform])
def test_rerun_preserves_other_runs(module, tmp_path, monkeypatch):
    path = tmp_path / "db"
    ingest_urban.ingest(path)
    db = ScorecardDB(path)
    cid = db.conn.execute("SELECT claim_id FROM pe_results LIMIT 1").fetchone()[0]
    db.add_results(
        [PEResult(cid, 0, ComparisonStatus.COMPARABLE, "v", "b", run_id="other")]
    )
    db.close()
    statement = (
        "SELECT CLAIM_ID FROM EXTERNAL_SCORES"
        if module is ingest_platform
        else "INSERT INTO PE_RESULTS"
    )
    blocked = watch_writers(monkeypatch, path, statement)

    def totals():
        module.ingest(path)
        with sqlite3.connect(path) as conn:
            return dict(
                conn.execute("SELECT run_id, count(*) FROM pe_results GROUP BY run_id")
            )

    first = totals()
    assert first["other"] == 1
    assert first["sotsn-first-cut"] == 678
    if module is ingest_platform:
        assert first["platform-grid-2024"] == 7909
    assert totals() == first
    assert blocked == [True, True]


def test_solo_holds_delete_lock_through_insert(tmp_path, monkeypatch):
    path = tmp_path / "db"
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(ingest_solo, "REPO", tmp_path)
    ingest_solo.ingest(path)
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE pe_exhibits SET run_id = 'other'")
    blocked = watch_writers(monkeypatch, path, "INSERT INTO PE_EXHIBITS")
    for _ in range(2):
        count = ingest_solo.ingest(path)["exhibit_rows"]
        with sqlite3.connect(path) as conn:
            totals = dict(
                conn.execute("SELECT run_id, count(*) FROM pe_exhibits GROUP BY run_id")
            )
            assert totals == {"other": count, "solo-takeup-2024": count}
    assert blocked == [True, True]


@pytest.mark.parametrize(
    "module",
    [
        ingest_aspe_welfare_indicators,
        ingest_ca_fiscal_notes,
        ingest_census_stc,
        ingest_fns_snap_rates,
        ingest_irs_eitc_participation,
        ingest_uk_childcare_100k,
    ],
)
def test_lane_ignores_null_results(module, tmp_path, monkeypatch):
    path = tmp_path / "db"
    monkeypatch.setattr(ingest_harvest, "sync_lane_feed", lambda *a, **kw: None)
    serialize = ScorecardDB.result_row

    def null_value(result):
        return serialize(
            replace(result, computed_value=None, status=ComparisonStatus.PE_GAP)
        )

    monkeypatch.setattr(ScorecardDB, "result_row", staticmethod(null_value))
    module.ingest(path)
    with sqlite3.connect(path) as conn:
        detail = conn.execute(
            "SELECT detail FROM lanes WHERE lane = ?", (module.LANE_ID,)
        ).fetchone()[0]
    assert detail.startswith("0 of ")


def test_ab_latest_tie_and_recovery(tmp_path):
    path = tmp_path / "db"
    feed = tmp_path / "lanes.json"
    shutil.copy(DATA / "lanes.json", feed)
    db = ScorecardDB(path)
    ab.ingest(path, feed)
    cid = db.conn.execute(
        "SELECT claim_id FROM external_scores WHERE json_extract(publication, '$.family') = 'uk_ifs_ab2025' LIMIT 1"
    ).fetchone()[0]
    result = PEResult(cid, 0, ComparisonStatus.COMPARABLE, "v", "b", computed_at="2025")
    gap = replace(result, computed_value=None, status=ComparisonStatus.PE_GAP)
    db.add_results([result, gap, replace(result, computed_at="2024")])
    lane = "uk-ab2025-microsim"
    assert ab.advance_lanes(path, feed)[lane]["answered"] == 0
    db.add_results([replace(result, status=ComparisonStatus.CONCEPT_MISMATCH)])
    assert ab.advance_lanes(path, feed)[lane]["answered"] == 1
    db.close()


def test_final_lane_notes_include_dependent_runs():
    with sqlite3.connect(DATA / "scorecard.db") as conn:
        notes = dict(conn.execute("SELECT lane, detail FROM lanes"))
    assert "369 claims with" in notes["uk-ab2025-official"]
    assert "633 claims with" in notes["uk-ab2025-microsim"]
    assert "certified bundle" not in notes["uk-ab2025-official"]
    assert "certified bundle" not in notes["uk-ab2025-microsim"]
    assert "139 of 140 current claims" in notes["uk-two-child-limit-poverty"]

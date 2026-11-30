"""The re-homed backfill automation (calibration-diagnostics #112 -> here):
registering a harvested artifact into the source tree, and ingesting a
genuinely-new release whose engine pin is carried in the artifact rather than
hand-coded in ENGINE_VERSIONS."""

import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

from scorecard_db.ingest_reform_validation import (
    ENGINE_VERSIONS,
    RAW,
    RUN_PREFIX,
    _non_rv_fingerprint,
    ingest,
)

TOOLS = Path(__file__).resolve().parent.parent / "tools" / "reform_validation"
sys.path.insert(0, str(TOOLS))
import register_release  # noqa: E402

BUILDO = "populace-us-2024-buildo-sparse-rmloss100-22bd902-20260722T232627Z"
# A plausible next release: not in ENGINE_VERSIONS / OBBBA_SCORING_MODE, with a
# parseable trailing timestamp.
NEW_RELEASE = "populace-us-2024-buildp-sparse-rmloss100-deadbeef-20260801T000000Z"


def _new_release_artifact() -> dict:
    """The buildo artifact re-stamped as a brand-new release that carries its
    own engine pin (as the updated backfill.py now emits)."""
    artifact = json.loads((RAW / f"{BUILDO}.json").read_text())
    artifact["release_id"] = NEW_RELEASE
    artifact["engine"] = {
        "policyengine_us": "1.799.9",
        "policyengine_core": "3.0.0",
    }
    # backfill.py stamps the scoring mode explicitly; the ingest fails loudly
    # without it (no silent default).
    artifact["obbba_scoring_mode"] = "jcx_stacked"
    # The ingest consumes the attestation for a non-historical release and
    # rejects a missing/unknown one (blocker 6), so a valid block is required.
    artifact["_attestation"] = {
        "release_id": NEW_RELEASE,
        "producer_commit": "abc1234",
        "driver_commit": "def5678",
        "h5_sha256": "0" * 64,
        "policyengine_us": "1.799.9",
        "policyengine_core": "3.0.0",
    }
    return artifact


# --------------------------------------------------------------------------- #
# register_release
# --------------------------------------------------------------------------- #
def _source_json(tmp_path: Path, releases: list[str]) -> Path:
    p = tmp_path / "source.json"
    p.write_text(
        json.dumps({"id": "x", "releases": releases}, indent=2) + "\n",
        encoding="utf-8",
    )
    return p


def test_register_release_lands_artifact_and_orders_releases(tmp_path):
    raw_dir = tmp_path / "raw"
    artifact_path = tmp_path / "in.json"
    artifact_path.write_text(json.dumps(_new_release_artifact()))
    # An existing older release already registered; the new one sorts after it.
    source_json = _source_json(tmp_path, [BUILDO])

    summary = register_release.register(
        NEW_RELEASE, artifact_path, raw_dir=raw_dir, source_json=source_json
    )

    assert (raw_dir / f"{NEW_RELEASE}.json").exists()
    assert summary["added_to_source"] is True
    # Ordered oldest-first by release timestamp (buildo 2026-07-22 < new 08-01).
    assert json.loads(source_json.read_text())["releases"] == [BUILDO, NEW_RELEASE]


def test_register_release_is_idempotent(tmp_path):
    raw_dir = tmp_path / "raw"
    artifact_path = tmp_path / "in.json"
    artifact_path.write_text(json.dumps(_new_release_artifact()))
    source_json = _source_json(tmp_path, [BUILDO, NEW_RELEASE])

    summary = register_release.register(
        NEW_RELEASE, artifact_path, raw_dir=raw_dir, source_json=source_json
    )
    assert summary["added_to_source"] is False
    assert json.loads(source_json.read_text())["releases"] == [BUILDO, NEW_RELEASE]


def test_register_release_rejects_id_mismatch(tmp_path):
    artifact_path = tmp_path / "in.json"
    artifact_path.write_text(json.dumps(_new_release_artifact()))
    with pytest.raises(SystemExit):
        register_release.register(
            "some-other-release-20260101T000000Z",
            artifact_path,
            raw_dir=tmp_path / "raw",
            source_json=_source_json(tmp_path, []),
        )


# --------------------------------------------------------------------------- #
# Ingesting a new release without a hand-coded engine pin
# --------------------------------------------------------------------------- #
def test_new_release_ingests_using_the_artifacts_engine_block(tmp_path):
    # The whole point of the automation: a release the code has never seen
    # ingests without a SystemExit, taking its engine pin from the artifact.
    assert NEW_RELEASE not in ENGINE_VERSIONS
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / f"{NEW_RELEASE}.json").write_text(json.dumps(_new_release_artifact()))
    db_path = tmp_path / "scorecard.db"

    summary = ingest(db_path, raw_dir=raw_dir)
    assert summary["releases"] == 1
    assert summary["results"] > 0

    conn = sqlite3.connect(db_path)
    # Every result for this release is stamped with the artifact's pin.
    engines = {
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT engine_version FROM pe_results WHERE run_id LIKE ?",
            (f"{RUN_PREFIX}%",),
        )
    }
    assert engines == {"1.799.9"}
    # OBBBA rows default to the current producer's scoring mode. Their
    # construction is reform_delta:<measure>:<mode>:cy2026_for_fy<fy>; other
    # reform_delta rows (state bills, repeals) carry no mode segment.
    modes = {
        r[0].split(":")[2]
        for r in conn.execute(
            "SELECT pe_construction FROM pe_results"
            " WHERE pe_construction LIKE '%cy2026_for_fy%'"
        )
    }
    assert modes == {"jcx_stacked"}
    conn.close()


def test_new_release_without_engine_block_fails_loudly(tmp_path):
    # No pin anywhere -> a clear SystemExit, not a KeyError or a silent
    # mis-stamp.
    artifact = _new_release_artifact()
    del artifact["engine"]
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / f"{NEW_RELEASE}.json").write_text(json.dumps(artifact))
    with pytest.raises(SystemExit, match="no engine pin"):
        ingest(tmp_path / "scorecard.db", raw_dir=raw_dir)


def test_new_release_without_scoring_mode_fails_loudly(tmp_path):
    # A release the OBBBA_SCORING_MODE table doesn't name, with OBBBA rows but
    # no explicit mode, must fail loudly rather than default (re-gate blocker
    # 5) — a silent wrong mode reads as release-over-release drift.
    artifact = _new_release_artifact()
    del artifact["obbba_scoring_mode"]
    assert any(r["category"] == "OBBBA" for r in artifact["reforms"])
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / f"{NEW_RELEASE}.json").write_text(json.dumps(artifact))
    with pytest.raises(SystemExit, match="OBBBA scoring mode"):
        ingest(tmp_path / "scorecard.db", raw_dir=raw_dir)


# --------------------------------------------------------------------------- #
# Non-RV table invariant (re-gate blocker 6)
# --------------------------------------------------------------------------- #
def _fresh_db(tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / f"{NEW_RELEASE}.json").write_text(json.dumps(_new_release_artifact()))
    db_path = tmp_path / "scorecard.db"
    ingest(db_path, raw_dir=raw_dir)
    return db_path, raw_dir


def test_non_rv_fingerprint_ignores_rv_but_catches_others(tmp_path):
    db_path, _ = _fresh_db(tmp_path)
    conn = sqlite3.connect(db_path)
    base = _non_rv_fingerprint(conn)
    # Mutating the RV lane must NOT move the fingerprint (it's the ingest's
    # own row).
    conn.execute(
        "UPDATE lanes SET detail = 'touched' WHERE lane = 'populace-reform-validation'"
    )
    conn.commit()
    assert _non_rv_fingerprint(conn) == base
    # Inserting an unrelated (harvest-style) lane MUST move it.
    conn.execute(
        "INSERT INTO lanes (lane, stage, detail, updated_at)"
        " VALUES ('harvest-x', 'ingested', 'seed', '2026-01-01')"
    )
    conn.commit()
    assert _non_rv_fingerprint(conn) != base
    conn.close()


def test_reingest_preserves_non_rv_rows(tmp_path):
    # A row this ingest must never touch (a foreign lane) survives a rebuild,
    # and the rebuild completes (the invariant assertion passes).
    db_path, raw_dir = _fresh_db(tmp_path)
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO lanes (lane, stage, detail, updated_at)"
        " VALUES ('harvest-x', 'ingested', 'seed', '2026-01-01')"
    )
    conn.commit()
    conn.close()
    ingest(db_path, raw_dir=raw_dir)  # rebuild
    conn = sqlite3.connect(db_path)
    assert conn.execute(
        "SELECT stage FROM lanes WHERE lane = 'harvest-x'"
    ).fetchone() == ("ingested",)
    conn.close()


def test_reingest_preserves_non_rv_pe_results_row(tmp_path):
    # A harvest-style pe_results row (run_id NOT populace-rv-%) must survive the
    # rebuild — pins the delete-scope so broadening the DELETE (or dropping the
    # fingerprint abort) can't silently wipe non-RV results with all else green
    # (re-gate blocker 6 / test-gap note).
    db_path, raw_dir = _fresh_db(tmp_path)
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO pe_results (claim_id, status, engine_version, data_bundle,"
        " pe_construction, run_id, computed_at, annotations)"
        " VALUES ('harvest-claim', 'comparable', '1.0.0', 'harvest-bundle',"
        " 'direct', 'harvest-run-123', '2026-01-01', '{}')"
    )
    conn.commit()
    conn.close()
    ingest(db_path, raw_dir=raw_dir)  # rebuild must not touch the seeded row
    conn = sqlite3.connect(db_path)
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM pe_results WHERE run_id = 'harvest-run-123'"
        ).fetchone()[0]
        == 1
    )
    conn.close()


def test_new_release_without_attestation_fails_loudly(tmp_path):
    # A non-historical release must carry a complete provenance attestation;
    # the ingest CONSUMES it and rejects a missing/unknown one rather than
    # ingesting un-attested provenance (re-gate blocker 6).
    artifact = _new_release_artifact()
    del artifact["_attestation"]
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / f"{NEW_RELEASE}.json").write_text(json.dumps(artifact))
    with pytest.raises(SystemExit, match="attestation"):
        ingest(tmp_path / "scorecard.db", raw_dir=raw_dir)

    # An `unknown`-stamped field is likewise rejected.
    artifact = _new_release_artifact()
    artifact["_attestation"]["producer_commit"] = "unknown"
    (raw_dir / f"{NEW_RELEASE}.json").write_text(json.dumps(artifact))
    with pytest.raises(SystemExit, match="missing/unknown"):
        ingest(tmp_path / "scorecard.db", raw_dir=raw_dir)


def test_attestation_is_verified_not_just_present(tmp_path):
    # Presence isn't enough (re-gate blocker 2/6): a forged block with junk
    # format or an engine that disagrees with the artifact must be rejected.
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()

    def _ingest(mutate, match):
        art = _new_release_artifact()
        mutate(art)
        (raw_dir / f"{NEW_RELEASE}.json").write_text(json.dumps(art))
        with pytest.raises(SystemExit, match=match):
            ingest(tmp_path / "scorecard.db", raw_dir=raw_dir)

    # h5_sha256 that isn't a 64-char hex digest.
    _ingest(lambda a: a["_attestation"].update(h5_sha256="x"), "h5_sha256")
    # a commit id that isn't hex.
    _ingest(lambda a: a["_attestation"].update(producer_commit="not-a-sha!"), "git sha")
    # an engine version that disagrees with the artifact's own engine block
    # (the forged `engine=9.9.9` Max reproduced).
    _ingest(
        lambda a: a["_attestation"].update(policyengine_us="9.9.9"),
        "inconsistent",
    )
    # an attested release id that is absent or names a different release
    # (re-gate round 3: absence used to pass the cross-check vacuously).
    _ingest(lambda a: a["_attestation"].pop("release_id"), "release_id")
    _ingest(
        lambda a: a["_attestation"].update(release_id=BUILDO),
        "release_id",
    )

    # The clean fixture still ingests (cross-consistent block).
    art = _new_release_artifact()
    (raw_dir / f"{NEW_RELEASE}.json").write_text(json.dumps(art))
    summary = ingest(tmp_path / "scorecard.db", raw_dir=raw_dir)
    assert summary["results"] > 0


# --------------------------------------------------------------------------- #
# backfill.merge revision refusal (re-gate blocker 4) — pure stdlib
# --------------------------------------------------------------------------- #
import backfill  # noqa: E402


def test_refuse_if_mixed_revisions(tmp_path):
    part_dir = tmp_path / "partials"
    part_dir.mkdir()
    (part_dir / "a.json").write_text("{}")  # something to purge

    # Mixed producer revisions -> refuse AND purge the workdir partials.
    with pytest.raises(SystemExit, match="multiple or unstamped"):
        backfill._refuse_if_mixed({"aaa", "bbb"}, {"drv"}, part_dir)
    assert not part_dir.exists()

    # A missing/unknown stamp is refused too (not just a clean 2-way mix).
    assert backfill._revision_dirty({None})
    assert backfill._revision_dirty({"unknown"})
    assert backfill._revision_dirty(set())
    assert backfill._revision_dirty({"a", "b"})
    # A single known revision on both axes is accepted (no raise).
    ok_dir = tmp_path / "ok"
    ok_dir.mkdir()
    backfill._refuse_if_mixed({"aaa"}, {"drv"}, ok_dir)
    assert ok_dir.exists()  # not purged


def test_observed_engine_stamps_installed_versions_or_refuses():
    # The attestation's engine versions are READ BACK from the environment
    # and must equal the release manifest being stamped (re-gate round 3,
    # finding 2: the manifest was fetched twice and installed versions were
    # never read back into the stamp).
    manifest = {
        "build": {
            "built_with_model_package": {"version": "1.799.9"},
            "built_with_core_package": {"version": "3.0.0"},
        }
    }
    installed = {"policyengine-us": "1.799.9", "policyengine-core": "3.0.0"}
    assert backfill._observed_engine(manifest, version=installed.__getitem__) == {
        "policyengine_us": "1.799.9",
        "policyengine_core": "3.0.0",
    }
    # The manifest moved after install (or a dependency overrode the pin):
    # refuse rather than stamp versions that didn't run.
    drifted = {**installed, "policyengine-us": "1.800.0"}
    with pytest.raises(SystemExit, match="installed engines"):
        backfill._observed_engine(manifest, version=drifted.__getitem__)


# --------------------------------------------------------------------------- #
# The automated PR (round 3, finding 3; blocker 3)
# --------------------------------------------------------------------------- #
REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "reform-validation-backfill.yml"


def test_automated_pr_carries_the_feeds_a_new_release_moves():
    # A new release moves committed feeds CI checks for drift: the build
    # rewrites data/lanes.json, the export rewrites populations.json, and
    # app/public/data must equal data/. A PR that committed only the raw
    # artifact and source.json failed CI's `git diff --exit-code` every time.
    wf = WORKFLOW.read_text()
    assert "python3 -m scorecard_db.build_db" in wf
    assert "python3 -m scorecard_db.export_populations" in wf
    # The app copy is the prebuild script's own list, file for file.
    copy_data = (REPO / "app" / "scripts" / "copy-data.ts").read_text()
    listed = re.search(r"for \(const name of \[(.*?)\]\)", copy_data).group(1)
    names = re.findall(r'"([^"]+)"', listed)
    loop = re.search(r"for name in ([^;]+); do\s+cp", wf).group(1).split()
    assert sorted(loop) == sorted(names)
    assert "app/public/data/populations-pmd" in wf
    # Every tracked change is staged, and anything untracked stops the PR.
    assert "git add -u" in wf
    assert '[ -n "$(git status --porcelain)" ]' in wf


def test_automated_pr_push_has_a_lease_to_compare_against():
    # Without a remote-tracking ref, --force-with-lease expects the branch to
    # be absent, so a stale branch (pushed, then `gh pr create` failed; or a
    # closed PR) rejected the push on every tick. The fetch comes first.
    wf = WORKFLOW.read_text()
    fetch = wf.index('git fetch --no-tags origin "+refs/heads/$BR')
    push = wf.index('git push -u --force-with-lease origin "$BR"')
    assert fetch < push


# --------------------------------------------------------------------------- #
# The Hub's release layout since the Microcosm rename: releases.json, release
# lines, release-relative artifact paths, top-level engine versions
# --------------------------------------------------------------------------- #
LINE = "microcosm-us-2024-national"
HUB_RELEASE = "populace-us-2024-3b3de63-12693b9db03d-20261127T193416Z"
HUB_INDEX = {
    "schema_version": 1,
    "default": LINE,
    "releases": {
        "microcosm-us-2024-local": {
            "current": "populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z",
            "builds": {
                "populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z": {},
            },
        },
        LINE: {
            "current": HUB_RELEASE,
            "builds": {
                HUB_RELEASE: {"withdrawn": False},
                "populace-us-2024-spm-20260909": {"withdrawn": True},
            },
        },
    },
}
HUB_MANIFEST = {
    "build": HUB_RELEASE,
    "release": LINE,
    "built_with_model_package": {"name": "policyengine-us", "version": "2.145.3"},
    "built_with_core_package": {"name": "policyengine-core", "version": "3.36.1"},
    "artifacts": {
        "microcosm_us_2024": {
            "path": "microcosm_us_2024.h5",
            "sha256": "6" * 64,
            "role": "dataset",
        },
        "microcosm_us_2024_calibration": {
            "path": "microcosm_us_2024_calibration.npz",
            "role": "calibration_weights",
        },
        "calibration_diagnostics": {
            "path": "calibration_diagnostics.json",
            "sha256": "e" * 64,
            "role": "calibration_diagnostics",
        },
    },
}
HUB = "https://huggingface.co/datasets/policyengine/populace-us/resolve/main/"


@pytest.fixture
def hub(monkeypatch):
    served = {
        HUB + "releases.json": HUB_INDEX,
        HUB + f"releases/{LINE}/{HUB_RELEASE}/release_manifest.json": HUB_MANIFEST,
    }

    def get_json(url):
        if url not in served:  # what the Hub answers for the pre-rename paths
            raise FileNotFoundError(f"404 {url}")
        return served[url]

    monkeypatch.setattr(backfill, "_get_json", get_json)
    if hasattr(backfill, "release_index"):
        backfill.release_index.cache_clear()
    yield
    if hasattr(backfill, "release_index"):
        backfill.release_index.cache_clear()


def test_latest_release_is_the_default_lines_current_build(hub):
    # latest.json is gone; the old resolver 404ed on every run.
    assert backfill.latest_release_id() == HUB_RELEASE


def test_manifest_and_dataset_resolve_under_the_release_line(hub):
    manifest = backfill.release_manifest(HUB_RELEASE)
    assert backfill.engine_versions(manifest) == ("2.145.3", "3.36.1")
    art = backfill.dataset_artifact(manifest)
    assert art["path"] == "microcosm_us_2024.h5"
    assert backfill.artifact_url(HUB_RELEASE, art) == (
        HUB + f"releases/{LINE}/{HUB_RELEASE}/microcosm_us_2024.h5"
    )


def test_release_dir_refuses_unknown_and_withdrawn_builds(hub):
    with pytest.raises(SystemExit, match="0 release lines"):
        backfill.release_dir("populace-us-2024-nope-20990101T000000Z")
    with pytest.raises(SystemExit, match="withdrawn"):
        backfill.release_dir("populace-us-2024-spm-20260909")


def test_pre_rename_manifest_shape_still_reads():
    # Older manifests nested the versions under `build` and gave the H5 a
    # repo path at a pinned revision.
    old = {
        "build": {
            "built_with_model_package": {"version": "1.764.6"},
            "built_with_core_package": {"version": "3.20.0"},
        },
        "artifacts": {
            "populace_us_2024": {"path": "x/populace_us_2024.h5", "revision": "abc"},
        },
    }
    assert backfill.engine_versions(old) == ("1.764.6", "3.20.0")
    art = backfill.dataset_artifact(old)
    url = backfill.artifact_url("unused", art)
    assert url.endswith("/resolve/abc/x/populace_us_2024.h5")


def test_dataset_artifact_must_be_unambiguous():
    two = {
        "artifacts": {
            "a": {"path": "a.h5", "role": "dataset"},
            "b": {"path": "b.h5", "role": "dataset"},
        }
    }
    with pytest.raises(SystemExit, match="2 dataset artifacts"):
        backfill.dataset_artifact(two)
    with pytest.raises(SystemExit, match="0 dataset artifacts"):
        backfill.dataset_artifact({"artifacts": {}})


def test_observed_engine_reads_the_current_manifest_shape():
    installed = {"policyengine-us": "2.145.3", "policyengine-core": "3.36.1"}
    assert backfill._observed_engine(HUB_MANIFEST, version=installed.__getitem__) == {
        "policyengine_us": "2.145.3",
        "policyengine_core": "3.36.1",
    }

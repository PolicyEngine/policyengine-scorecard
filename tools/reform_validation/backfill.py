"""Generate a reform_validation.json for a Microcosm US release, offline.

Reproduces a release's reform_validation.json faithfully by running the producer
(microcosm.build.us_runtime.reform_validation.reform_validation_payload) on the
release's dataset H5 — the same call the build pipeline makes — so the
Scorecard can ingest a per-release regression point for any certified release,
including builds promoted to `latest` with the reform-validation step skipped.
The artifact lands under sources/populace-reform-validation/raw/<release_id>.json
and feeds scorecard_db.ingest_reform_validation. Decoupled from the build
pipeline, so the slow simulation can never break a release.

The producer builds ~45 fresh Microsimulations; some (budget_measure=
state_income_tax) compute all 50 states' income taxes and are memory-heavy.
Running them all in one process exhausts memory/disk, so this drives the work in
small batches, each a separate short-lived subprocess whose memory and temp
files are released on exit, checkpointing a partial per batch and merging at the
end (concat + dedup by id — identical to the monolithic payload). OBBBA stays in
one batch because its provisions are scored jointly in JCX-stacked order.

Prereqs (the Modal app sets these up): the exact policyengine-us /
policyengine-core versions from the release's release_manifest are installed,
and every shard of a microcosm checkout is pip-installed.

Release layout on the Hub (policyengine/populace-us): ``releases.json`` names
each release line, its ``current`` build and every published build; a build's
files sit under ``releases/<line>/<build>/``, and its release_manifest.json
lists them relative to that directory. Older manifests nested the engine
versions under a ``build`` object and gave artifacts a repo path and pinned
revision; both shapes are read.

Usage:
    # full run: download H5, score every batch, merge, write reform_validation.json
    python backfill.py --release-id <id> --workdir <dir> [--producer-commit <sha>]
    # (blank --release-id resolves to the default line's current build)
    python backfill.py --workdir <dir> --only <batch>   # one batch (internal)
    python backfill.py --workdir <dir> --merge          # merge partials
    python backfill.py --workdir <dir> --plan           # print batch names
"""

from __future__ import annotations

import argparse
import functools
import gc
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HF_REPO = "policyengine/populace-us"
RELEASES_INDEX = "releases.json"
PERIOD = 2024
CHUNK = 2  # baseline + 2 reforms/batch keeps heavy state_income_tax sims bounded
LEVELS_CHUNK = 16  # baseline-level specs per subprocess (7GB runner headroom)


# --------------------------------------------------------------------------- #
# HTTP / release metadata
# --------------------------------------------------------------------------- #
def _resolve_url(path: str, revision: str = "main") -> str:
    return f"https://huggingface.co/datasets/{HF_REPO}/resolve/{revision}/{path}"


def _get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read())


@functools.cache
def release_index() -> dict:
    return _get_json(_resolve_url(RELEASES_INDEX))


def latest_release_id(index: dict | None = None) -> str:
    """The default release line's ``current`` build (the Hub has no
    latest.json since the Microcosm rename)."""
    index = index or release_index()
    return index["releases"][index["default"]]["current"]


def release_dir(release_id: str, index: dict | None = None) -> str:
    """``releases/<line>/<build>`` for a published, non-withdrawn build."""
    index = index or release_index()
    lines = [
        name
        for name, line in index["releases"].items()
        if release_id in (line.get("builds") or {})
    ]
    if len(lines) != 1:
        raise SystemExit(
            f"{release_id}: listed in {len(lines)} release lines of "
            f"{RELEASES_INDEX}; need exactly one"
        )
    if index["releases"][lines[0]]["builds"][release_id].get("withdrawn"):
        raise SystemExit(f"{release_id}: withdrawn in {RELEASES_INDEX}")
    return f"releases/{lines[0]}/{release_id}"


def release_manifest(release_id: str) -> dict:
    return _get_json(_resolve_url(f"{release_dir(release_id)}/release_manifest.json"))


def engine_versions(manifest: dict) -> tuple[str, str]:
    """(policyengine-us, policyengine-core) the release was built with."""
    b = manifest["build"] if isinstance(manifest.get("build"), dict) else manifest
    return (
        b["built_with_model_package"]["version"],
        b["built_with_core_package"]["version"],
    )


def dataset_artifact(manifest: dict) -> dict:
    """The release's microdata H5 entry from the manifest's artifacts."""
    arts = manifest["artifacts"]
    found = [
        a for a in arts.values() if isinstance(a, dict) and a.get("role") == "dataset"
    ]
    if not found and isinstance(arts.get("populace_us_2024"), dict):
        found = [arts["populace_us_2024"]]
    if len(found) != 1:
        raise SystemExit(
            f"release manifest lists {len(found)} dataset artifacts; need exactly one"
        )
    return found[0]


def artifact_url(release_id: str, art: dict) -> str:
    if "revision" in art:  # older manifests: repo path at a pinned revision
        return _resolve_url(art["path"], art["revision"])
    return _resolve_url(f"{release_dir(release_id)}/{art['path']}")


def _download(url: str, dest: Path, expect_sha256: str | None = None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=300) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
    if expect_sha256 and h.hexdigest() != expect_sha256:
        raise SystemExit(
            f"sha256 mismatch for {dest.name}: got {h.hexdigest()}, "
            f"want {expect_sha256}"
        )


# --------------------------------------------------------------------------- #
# Workdir layout
# --------------------------------------------------------------------------- #
def _workdir() -> Path:
    return Path(os.environ["RV_WORKDIR"]).resolve()


def _release_id() -> str:
    return os.environ["RV_RELEASE_ID"]


def _paths():
    wd = _workdir()
    return (
        wd,
        wd / "populace_us_2024.h5",
        wd / "calibration_diagnostics.json",
        wd / "partials",
    )


# --------------------------------------------------------------------------- #
# Producer glue (faithful to tools/build_us_fiscal_refresh_release.py)
# --------------------------------------------------------------------------- #
def cached_simulate_factory(dataset_path: Path):
    """Load the H5 once, reuse for every reform in this (short-lived) process."""
    from policyengine_us import Microsimulation
    from policyengine_us.data import USSingleYearDataset

    dataset = USSingleYearDataset(file_path=str(dataset_path))

    def simulate(reform):
        t0 = time.time()
        sim = (
            Microsimulation(dataset=dataset)
            if reform is None
            else Microsimulation(dataset=dataset, reform=reform)
        )
        print(f"    [sim {time.time() - t0:.0f}s]", flush=True)
        return sim

    return simulate


def in_sample_dicts(diag_path: Path):
    """Reproduce _in_sample_estimates/_in_sample_targets(result) from the published
    calibration_diagnostics.json. Serialized target names carry an @<period> suffix
    the in-memory target.name lacks — strip it to match the JCT in-sample spec ids."""
    diag = json.loads(diag_path.read_text())
    est, tgt = {}, {}
    for t in diag["targets"]:
        name = re.sub(r"@\d+$", "", t["name"])
        fe, tv = t.get("final_estimate"), t.get("target")
        if fe is not None and math.isfinite(float(fe)):
            est[name] = float(fe)
        if tv is not None and math.isfinite(float(tv)):
            tgt[name] = float(tv)
    return est, tgt


def _is_obbba(spec):
    from microcosm.build.us_runtime.reform_validation import _is_obbba_spec

    return _is_obbba_spec(spec)


def _batches(specs):
    """(name, subset_specs, levels_slice). OBBBA scored jointly; in-sample rows
    ride with it (they read the estimates dict, no sim); remaining reforms chunk by
    CHUNK. Baseline-levels chunk by LEVELS_CHUNK: the suite grew from 74 to ~176
    specs when the Census SPM state-rate backtests joined
    default_baseline_level_specs(), and computing them all against one
    accumulating baseline sim OOM-kills the 7GB ubuntu-latest runner. Each
    levels chunk is a (start, stop) slice into the spec tuple, scored in its
    own short-lived subprocess with a fresh baseline."""
    from microcosm.build.us_runtime.reform_validation import (
        default_baseline_level_specs,
    )

    obbba = [s for s in specs if _is_obbba(s)]
    insample = [s for s in specs if s.in_sample and not _is_obbba(s)]
    rest = [s for s in specs if not _is_obbba(s) and not s.in_sample]
    n_levels = len(default_baseline_level_specs())
    for i in range(0, n_levels, LEVELS_CHUNK):
        yield (f"levels{i // LEVELS_CHUNK}", [], (i, i + LEVELS_CHUNK))
    yield ("obbba", obbba + insample, None)
    for i in range(0, len(rest), CHUNK):
        yield (f"rest{i // CHUNK}", rest[i : i + CHUNK], None)


def _load_specs():
    from microcosm.build.us_runtime.reform_validation import load_default_reform_specs

    return load_default_reform_specs(period=PERIOD)


def run_batch(name, subset, levels_slice):
    from microcosm.build.us_runtime.reform_validation import (
        default_baseline_level_specs,
        reform_validation_payload,
    )

    _, h5, diag, part_dir = _paths()
    part_dir.mkdir(exist_ok=True)
    part = part_dir / f"{name}.json"
    if part.exists():
        print(f"[skip] {name}", flush=True)
        return
    est, tgt = in_sample_dicts(diag)
    levels = (
        default_baseline_level_specs()[levels_slice[0] : levels_slice[1]]
        if levels_slice is not None
        else ()
    )
    print(f"[run ] {name}: {len(subset)} specs levels={len(levels)}", flush=True)
    payload = reform_validation_payload(
        subset,
        period=PERIOD,
        simulate=cached_simulate_factory(h5),
        in_sample_estimates=est,
        in_sample_targets=tgt,
        baseline_levels=levels,
        release_id=_release_id(),
    )
    # Stamp BOTH revisions this partial was scored under so merge() can refuse
    # a workdir whose partials span two revisions: the producer (a resume that
    # crossed a microcosm main bump) and the driver (backfill.py is re-baked
    # from the current scorecard checkout on every `modal deploy`, so two
    # respawns can run different driver code under one producer stamp).
    payload["_producer_commit"] = os.environ.get("RV_PRODUCER_COMMIT", "unknown")
    payload["_driver_commit"] = os.environ.get("RV_DRIVER_COMMIT", "unknown")
    part.write_text(json.dumps(payload, indent=1, allow_nan=False))
    print(f"[done] {name}: {len(payload['reforms'])} rows", flush=True)
    del payload
    gc.collect()


def _backfill_note(manifest: dict, producer_commit: str, h5_sha: str) -> str:
    peus, pecore = engine_versions(manifest)
    return (
        "Full offline reproduction of reform_validation.json for a release that "
        "shipped without one (the build was promoted to latest with the "
        "reform-validation step skipped). Generated by "
        "tools/reform_validation/backfill.py (scheduled workflow "
        "reform-validation-backfill.yml) running the producer "
        "(microcosm.build.us_runtime.reform_validation.reform_validation_payload) on "
        f"the release's dataset H5 (sha256 {h5_sha}) under the EXACT build "
        f"versions policyengine-us {peus} / policyengine-core {pecore} (per "
        "release_manifest), so no version drift. In-sample JCT rows come from the "
        "release's own calibration_diagnostics.json (identical to a native build); "
        "out-of-sample rows (OBBBA JCX-stacked, tax-expenditure, state-program and "
        "state-reform repeals) and the baseline-level backtests (IRS SOI actual, "
        "federal-EITC-by-state, state-program actual) were simulated on the H5. "
        f"Producer run at microcosm {producer_commit}. Computed in small subprocess "
        "batches for memory/disk headroom; scoring is identical to the monolithic "
        "producer (non-OBBBA reforms independent; OBBBA scored jointly stacked)."
    )


def _observed_engine(manifest: dict, version=None) -> dict:
    """The policyengine-us/-core versions INSTALLED in this environment,
    verified against the release manifest.

    The Modal app installs the engines from its own (install-time) manifest
    fetch, and this driver re-fetches the manifest at provenance time. The
    attestation must stamp what actually ran (re-gate round 3, finding 2), so
    read the installed versions back and refuse if they differ from the
    manifest being stamped. That covers a manifest that moved between the two
    fetches and a dependency that overrode the pin. ``version`` is
    injectable for tests (default: importlib.metadata.version)."""
    if version is None:
        from importlib.metadata import version
    peus, pecore = engine_versions(manifest)
    expected = {"policyengine_us": peus, "policyengine_core": pecore}
    observed = {
        "policyengine_us": version("policyengine-us"),
        "policyengine_core": version("policyengine-core"),
    }
    if observed != expected:
        raise SystemExit(
            f"installed engines {observed} != release manifest {expected} — the "
            "manifest moved since install or a dependency overrode the pin; "
            "refusing to stamp an attestation that doesn't match what ran."
        )
    return observed


def _revision_dirty(commits: set) -> bool:
    """A partial-revision set is unusable if it is empty, mixes revisions, or
    contains a missing/unknown stamp."""
    return not commits or None in commits or "unknown" in commits or len(commits) > 1


def _refuse_if_mixed(
    producer_commits: set, driver_commits: set, part_dir: Path
) -> None:
    """Every partial in a workdir must carry a SINGLE, KNOWN producer and
    driver revision. A resume that crossed a microcosm bump (producer) or
    re-``modal deploy``ed a different scorecard checkout (driver) resumes in
    the same release-keyed workdir and would merge two revisions while
    labelling the artifact with one. Refuse on any missing/unknown OR mixed
    stamp — and PURGE the partials so the next respawn recomputes clean,
    instead of wedging in a silent refuse loop where every tick fails
    identically (blocker 4). Pure stdlib so it is unit-testable off-Modal."""
    if _revision_dirty(producer_commits) or _revision_dirty(driver_commits):
        shutil.rmtree(part_dir, ignore_errors=True)
        raise SystemExit(
            "partials span multiple or unstamped revisions (producer="
            f"{sorted(str(c) for c in producer_commits)}, driver="
            f"{sorted(str(c) for c in driver_commits)}) — purged the workdir "
            "partials; the next run recomputes at a single revision."
        )


def merge(manifest: dict, producer_commit: str, h5_sha: str) -> Path:
    from microcosm.build.us_runtime.reform_validation import write_reform_validation

    wd, _, _, part_dir = _paths()
    names = [n for n, _, _ in _batches(_load_specs())]
    seen, rows, header = set(), [], None
    producer_commits, driver_commits = set(), set()
    for name in names:
        p = json.loads((part_dir / f"{name}.json").read_text())
        producer_commits.add(p.get("_producer_commit"))
        driver_commits.add(p.get("_driver_commit"))
        if header is None:
            header = {
                k: v
                for k, v in p.items()
                if k not in ("reforms", "_producer_commit", "_driver_commit")
            }
        for r in p["reforms"]:
            rid = r.get("id")
            if rid is not None and rid in seen:
                continue
            if rid is not None:
                seen.add(rid)
            rows.append(r)
    _refuse_if_mixed(producer_commits, driver_commits, part_dir)
    # _refuse_if_mixed guarantees a single known revision on each axis; require
    # it to EQUAL the one going into the attestation. Otherwise all-old partials
    # could be relabeled under a new driver/producer at merge time (re-gate
    # blocker 4 — the mixed-check alone doesn't pin the singleton's value).
    driver_commit = os.environ.get("RV_DRIVER_COMMIT", "unknown")
    for axis, got, want in (
        ("producer", producer_commits, producer_commit),
        ("driver", driver_commits, driver_commit),
    ):
        if got != {want}:
            shutil.rmtree(part_dir, ignore_errors=True)
            raise SystemExit(
                f"partials {axis} revision {got} != attested {want!r} — purged "
                "the workdir; the next run recomputes under the attested revision."
            )
    header["reforms"] = rows
    header["_backfill_note"] = _backfill_note(manifest, producer_commit, h5_sha)
    # Structured engine pin (scorecard ingest reads this to resolve a new
    # release's policyengine-us/-core versions without a code edit — the
    # prose _backfill_note carries the same fact for humans). These are the
    # versions read back from the environment the batches ran in, verified
    # equal to the release_manifest (observed, not declared).
    engine = _observed_engine(manifest)
    header["engine"] = dict(engine)
    # Explicit, validated scoring mode (ingest fails loudly if absent, never
    # defaults — issue #53 re-gate blocker 5). backfill.py always drives the
    # producer with OBBBA scored jointly in one JCX-stacked batch.
    header["obbba_scoring_mode"] = "jcx_stacked"
    # Provenance attestation binding the compute inputs (issue #53 re-gate
    # blocker 6). The Modal app augments this with modal_* execution fields;
    # the workflow records the scorecard commit + artifact sha256 on the PR.
    header["_attestation"] = {
        "release_id": _release_id(),
        "producer_commit": producer_commit,
        "driver_commit": os.environ.get("RV_DRIVER_COMMIT", "unknown"),
        "policyengine_us": engine["policyengine_us"],
        "policyengine_core": engine["policyengine_core"],
        "h5_sha256": h5_sha,
        "n_rows": len(rows),
        "batches": names,
    }
    out = wd / "reform_validation.json"
    write_reform_validation(header, out)
    print(f"MERGED {len(rows)} rows -> {out}", flush=True)
    return out


# --------------------------------------------------------------------------- #
# Orchestration (default mode): download, batch-in-subprocesses, merge
# --------------------------------------------------------------------------- #
def _cleanup_temp() -> None:
    """pe-us leaves small tmp*.h5 in TMPDIR; sweep the ones no longer in use."""
    import glob
    import tempfile

    for f in glob.glob(os.path.join(tempfile.gettempdir(), "tmp*.h5")):
        try:
            if time.time() - os.path.getmtime(f) > 120:
                os.remove(f)
        except OSError:
            pass


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def orchestrate(release_id: str, producer_commit: str) -> Path:
    wd, h5, diag, _ = _paths()
    manifest = release_manifest(release_id)
    # Fail fast, before hours of compute, if the provenance-time manifest no
    # longer matches the engines installed from the install-time fetch.
    _observed_engine(manifest)
    art = dataset_artifact(manifest)
    if not h5.exists():
        print(f"downloading H5 ({art['sha256'][:12]}…)…", flush=True)
        _download(artifact_url(release_id, art), h5, art["sha256"])
    # Rehash the ACTUAL H5 — downloaded or CACHED — and verify against the
    # manifest. A cached file must not be trusted on filename alone, and the
    # attestation stamps the OBSERVED hash rather than the manifest's expected
    # one (re-gate blocker 2).
    h5_sha = _sha256_file(h5)
    if h5_sha != art["sha256"]:
        raise SystemExit(
            f"H5 sha256 {h5_sha} != manifest {art['sha256']} — cached/corrupt file; "
            "delete the workdir H5 and re-run."
        )
    # The in-sample rows come from calibration_diagnostics.json, so it gets
    # the same check as the H5 whenever the manifest lists its hash.
    diag_art = manifest["artifacts"].get("calibration_diagnostics") or {
        "path": "calibration_diagnostics.json"
    }
    if not diag.exists():
        _download(artifact_url(release_id, diag_art), diag, diag_art.get("sha256"))
    if diag_art.get("sha256") and _sha256_file(diag) != diag_art["sha256"]:
        raise SystemExit(
            f"calibration_diagnostics.json sha256 != manifest {diag_art['sha256']} "
            "— cached/corrupt file; delete it from the workdir and re-run."
        )
    plan = [n for n, _, _ in _batches(_load_specs())]
    for name in plan:
        part = wd / "partials" / f"{name}.json"
        for attempt in range(1, 7):
            if part.exists():
                break
            print(f"=== batch {name} attempt {attempt} ===", flush=True)
            subprocess.run(
                [sys.executable, __file__, "--workdir", str(wd), "--only", name],
                env={
                    **os.environ,
                    "RV_WORKDIR": str(wd),
                    "RV_RELEASE_ID": release_id,
                    "RV_PRODUCER_COMMIT": producer_commit,
                },
            )
            _cleanup_temp()
            if not part.exists():
                print(f"--- {name} produced no partial; settling 20s ---", flush=True)
                time.sleep(20)
        if not part.exists():
            raise SystemExit(f"batch {name} failed after 6 attempts")
    return merge(manifest, producer_commit, h5_sha)


# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--release-id", default="")
    ap.add_argument("--workdir", default=os.environ.get("RV_WORKDIR", "."))
    ap.add_argument(
        "--producer-commit", default=os.environ.get("RV_PRODUCER_COMMIT", "unknown")
    )
    ap.add_argument("--only")
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--plan", action="store_true")
    args = ap.parse_args()

    os.environ["RV_WORKDIR"] = str(Path(args.workdir).resolve())
    release_id = (
        args.release_id or os.environ.get("RV_RELEASE_ID") or latest_release_id()
    )
    os.environ["RV_RELEASE_ID"] = release_id

    if args.plan:
        print(" ".join(n for n, _, _ in _batches(_load_specs())))
        return
    if args.only:
        name, subset, lv = next(b for b in _batches(_load_specs()) if b[0] == args.only)
        run_batch(name, subset, lv)
        return
    if args.merge:
        merge(release_manifest(release_id), args.producer_commit, "unknown")
        return
    orchestrate(release_id, args.producer_commit)


if __name__ == "__main__":
    main()

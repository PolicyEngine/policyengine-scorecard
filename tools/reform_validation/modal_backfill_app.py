"""Modal app that runs the reform-validation backfill for a microcosm release.

Why Modal: the producer needs one full Microsimulation per batch plus the
microcosm/torch import stack, which no longer fits GitHub's 7GB ubuntu-latest
runner — every scheduled run since 2026-07-21 died to the runner's OOM
shutdown signal, including post-chunking (#107) runs where even a single
16-spec levels chunk was killed before its first simulation finished. This
app runs the IDENTICAL producer path (tools/reform_validation/backfill.py,
mounted verbatim from the repo checkout at deploy time) in a 64GB container.

Division of labor with the scheduled workflow
(.github/workflows/reform-validation-backfill.yml):

  GitHub Actions          resolve release id -> spawn this app (fire-and-
  (trigger/commit layer)  forget) -> on a LATER tick, harvest the finished
                          artifact from the Volume -> land it under
                          sources/populace-reform-validation/raw/, verify the
                          DB builds (scorecard_db.build_db to a throwaway
                          path — the DB is a derived artifact post-#74, never
                          committed), commit the raw artifact, source.json
                          and the feeds regenerated from them, open a PR. No
                          simulation runs on the runner, so ticks take
                          seconds.

  This app                clone microcosm at the requested ref, install the
  (simulation layer)      release-exact policyengine-us/-core from the
                          release manifest at runtime, drive backfill.py
                          with a Volume-backed workdir (batch partials
                          survive interruptions and resume), and publish
                          reform_validation_<release_id>.json to the Volume.

Engine versions are installed at RUNTIME (not baked into the image) because
they are release-exact and change per release; the image carries only the
heavy version-stable dependencies. The producer ref is an argument for the
same reason — no image rebuild per microcosm commit.

Manual use:
    modal deploy tools/reform_validation/modal_backfill_app.py
    python -c "
    import modal
    fn = modal.Function.from_name('scorecard-reform-validation-backfill', 'backfill')
    print(fn.spawn('<release-id>', '<microcosm-ref>', '<scorecard-sha>').object_id)"

Prefer ``spawn_or_wait.py spawn``: it also records the markers the schedule's
liveness check reads (call id, spawn time, spawn count).

Requires Modal credentials (MODAL_TOKEN_ID / MODAL_TOKEN_SECRET) for the
PolicyEngine workspace.
"""

from pathlib import Path

import modal

APP_NAME = "scorecard-reform-validation-backfill"
app = modal.App(APP_NAME)

VOLUME_NAME = "scorecard-reform-validation"
volume = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)

# Heavy, version-stable dependencies only. The release-exact engine
# (policyengine-us / policyengine-core) installs at runtime per release.
image = (
    modal.Image.debian_slim(python_version="3.13")
    .apt_install("git")
    .pip_install(
        "tables",
        "microdf-python",
        "h5py",
        "numpy",
        "pandas",
        "scipy",
        "scikit-learn",
        "tqdm",
        "requests",
    )
    .pip_install("torch", index_url="https://download.pytorch.org/whl/cpu")
    .add_local_file(str(Path(__file__).parent / "backfill.py"), "/root/backfill.py")
)


def _current_call_id() -> str:
    # Defensive getattr — the call-id accessor has moved across Modal client
    # versions. An empty id is refused at harvest, never papered over.
    for getter in ("current_function_call_id", "current_call_id"):
        fn = getattr(modal, getter, None)
        if callable(fn):
            try:
                return fn() or ""
            except Exception:
                return ""
    return ""


@app.function(
    image=image, timeout=8 * 3600, memory=65536, cpu=8.0, volumes={"/vol": volume}
)
def backfill(release_id: str, producer_ref: str, driver_ref: str) -> str:
    """Produce reform_validation.json for ``release_id`` on the Volume.

    Writes, in order:
      /vol/rv_<sha8>/...                     durable workdir (H5, partials)
      /vol/reform_validation_<release_id>.json  the finished artifact
    The workdir's ``started`` marker (timestamped) plus the spawner-recorded
    ``call_id`` let the workflow distinguish in-flight from dead runs
    (spawn_or_wait.py) instead of trusting the marker alone. If the run
    raises, ``rv_<sha8>/failed`` records this call's id and the error:
    Modal re-raises a user-code exception as itself, so without the marker
    spawn_or_wait could not tell a dead run from a transport error.
    """
    import hashlib
    import time

    try:
        return _backfill(release_id, producer_ref, driver_ref)
    except Exception as e:
        workdir = f"/vol/rv_{hashlib.sha256(release_id.encode()).hexdigest()[:8]}"
        Path(workdir).mkdir(parents=True, exist_ok=True)
        detail = f"{type(e).__name__}: {e}".replace("\n", " ")[:500]
        Path(workdir, "failed").write_text(
            f"{_current_call_id()}\n{detail}\nfailed_at {int(time.time())}\n"
        )
        volume.commit()
        raise


def _backfill(release_id: str, producer_ref: str, driver_ref: str) -> str:
    import hashlib
    import json
    import os
    import re
    import subprocess
    import sys
    import time

    # merge() refuses partials stamped with an unknown driver revision, so a
    # run without one would compute for hours and then purge its work.
    if not re.fullmatch(r"[0-9a-f]{7,64}", driver_ref):
        raise ValueError(f"driver_ref {driver_ref!r} is not a git sha")
    subprocess.run(
        ["git", "clone", "https://github.com/PolicyEngine/microcosm", "/opt/microcosm"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", "/opt/microcosm", "checkout", producer_ref], check=True
    )
    producer_commit = subprocess.run(
        ["git", "-C", "/opt/microcosm", "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    # One reading of the Hub's release layout (releases.json, release lines,
    # both manifest shapes): the driver's, from the copy baked into the image.
    sys.path.insert(0, "/root")
    import backfill as driver

    peus, pecore = driver.engine_versions(driver.release_manifest(release_id))
    subprocess.run(
        [
            "pip",
            "install",
            "--quiet",
            f"policyengine-us=={peus}",
            f"policyengine-core=={pecore}",
        ],
        check=True,
    )
    print(
        f"engines installed: policyengine-us {peus} / policyengine-core {pecore}",
        flush=True,
    )

    # Install the checked-out microcosm shards so THEIR declared dependencies
    # resolve — microcosm.fit eagerly imports quantile-forest, which putting the
    # src dirs on PYTHONPATH alone never installed, so the producer couldn't
    # start. EVERY shard in the checkout, not a fixed list: the shards depend on
    # each other (microcosm-build now needs microcosm-graph and
    # microcosm-diagnostics), none is on PyPI, and pip ignores the workspace's
    # tool.uv.sources, so a shard left off the command line fails the install.
    # A constraints file keeps the release-exact engines pinned while the
    # shards' own deps install.
    with open("/tmp/constraints.txt", "w") as c:
        c.write(f"policyengine-us=={peus}\npolicyengine-core=={pecore}\n")
    shards = sorted(
        str(p.parent) for p in Path("/opt/microcosm/packages").glob("*/pyproject.toml")
    )
    subprocess.run(
        ["pip", "install", "--quiet", "-c", "/tmp/constraints.txt", *shards],
        check=True,
    )

    # Read back the ACTUAL installed engine versions (not the manifest's
    # expected) so the attestation stamps what really ran (blocker: attestation
    # must be verified, not declarative). A shard dep must not have pulled a
    # different engine in past the constraint.
    def _installed(pkg):
        out = subprocess.run(
            ["pip", "show", pkg], capture_output=True, text=True, check=True
        ).stdout
        for line in out.splitlines():
            if line.startswith("Version:"):
                return line.split(":", 1)[1].strip()
        return ""

    installed_peus, installed_pecore = (
        _installed("policyengine-us"),
        _installed("policyengine-core"),
    )
    if (installed_peus, installed_pecore) != (peus, pecore):
        raise RuntimeError(
            f"installed engines {installed_peus}/{installed_pecore} != manifest "
            f"{peus}/{pecore} — a shard dependency overrode the release pin"
        )

    # Smoke the plan BEFORE the multi-hour run: this imports the producer module
    # and every shard dependency, so a missing dep (blocker 1) fails fast and
    # loud here instead of deep inside a batch.
    subprocess.run(
        ["python", "/root/backfill.py", "--plan", "--release-id", release_id],
        check=True,
    )

    workdir = f"/vol/rv_{hashlib.sha256(release_id.encode()).hexdigest()[:8]}"
    os.makedirs(workdir, exist_ok=True)
    with open(f"{workdir}/started", "w") as f:
        f.write(
            f"{release_id}\nproducer {producer_commit}\nstarted_at {int(time.time())}\n"
        )
    volume.commit()

    # No PYTHONPATH shard-src hack: the shards are pip-installed above, so their
    # deps resolve. Only the driver revision is threaded through — the scorecard
    # checkout backfill.py was baked from at `modal deploy` time; merge() refuses
    # partials that mix driver revisions (blocker 4).
    env = {**os.environ, "RV_DRIVER_COMMIT": driver_ref}
    proc = subprocess.run(
        [
            "python",
            "/root/backfill.py",
            "--release-id",
            release_id,
            "--workdir",
            workdir,
            "--producer-commit",
            producer_commit,
        ],
        env=env,
    )
    volume.commit()  # keep partials even on failure so a re-spawn resumes
    proc.check_returncode()

    artifact = json.loads(Path(workdir, "reform_validation.json").read_text())
    n_rows = len(artifact["reforms"])
    # Bind the compute environment into the attestation backfill.py started
    # (blocker 6): which Modal app/call and producer ref actually produced
    # this artifact.
    call_id = _current_call_id()
    att = artifact.setdefault("_attestation", {})
    att.update(
        {
            "modal_app": APP_NAME,
            # Real, container-populated identifiers only. The old `modal_image_id`
            # read MODAL_IMAGE_ID, which the pinned client never sets (always
            # ""), so it was a forged-provenance no-op — dropped (blocker 6).
            # No task-id stand-in for an empty call id: the harvest refuses an
            # artifact whose call id doesn't match the recorded one.
            "modal_call_id": call_id,
            "modal_task_id": os.environ.get("MODAL_TASK_ID", ""),
            "producer_ref": producer_ref,
            "driver_ref": driver_ref,
        }
    )
    with open(f"/vol/reform_validation_{release_id}.json", "w") as f:
        json.dump(artifact, f, indent=1)
    volume.commit()
    print(
        f"published {n_rows} rows for {release_id} (producer {producer_commit})",
        flush=True,
    )
    return f"{n_rows} rows"

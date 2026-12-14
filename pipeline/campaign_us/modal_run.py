"""Run a US campaign family's simulations on Modal, one container per job.

A family module (pipeline/campaign_us/<family>.py) lists its jobs with
``jobs()`` (the job dicts ``common.run_job`` takes, each with a ``key``) and
turns their results into staged rows with ``assemble()`` and ``write()``.
Here each job runs ``common._child`` in its own container: a fresh process
per simulation, as ``run_job`` guarantees locally, so no two simulations
share a process and no simulation runs on the Mac.

Image: Python 3.12 with the pinned us-6.2.1 environment
(requirements-us-6.2.1.txt: policyengine 6.2.1 = policyengine-us 2.2.1 +
populace-us-2024-spm-20260915), and the certified dataset downloaded at build
time by policyengine's own ``materialize_dataset`` (sha256-checked) into
/work/data, the ``./data`` policyengine reads relative to the working
directory. The campaign modules are mounted at /root/campaign_us.

A job may name a ``dataset`` file instead of the certified national bundle
(``common._dataset_simulation``): the containers mount the
``cpid-populace-slices`` Volume read-only at /slices, which holds each
state's slice of the ACS local-area release
(pipeline/produce_acs_local_state_reforms.py reads the same files).

Every job's result is written to the ``scorecard-campaign-us`` Volume as it
finishes (/<family>/<tag>/<key>.json), and the collected set to
/<family>/<tag>/results.json, so a dropped client loses nothing:

    caffeinate -i -s modal run --detach pipeline/campaign_us/modal_run.py \\
        --family tf_ctc_expansion [--only key,key] [--results-out FILE] \\
        [--no-wait]
    modal volume get scorecard-campaign-us /<family>/<tag>/results.json FILE
    python3 pipeline/campaign_us/<family>.py --results FILE

A full run (no --only) that comes back with every job assembles and writes
the family's rows and run log at once.
"""

from __future__ import annotations

import datetime as dt
import importlib
import json
import sys
from pathlib import Path

import modal

HERE = Path(__file__).resolve().parent
REMOTE = "/root/campaign_us"
WORK = "/work"
REQUIREMENTS = HERE / "requirements-us-6.2.1.txt"
VOLUME = "scorecard-campaign-us"
# A CY2026 tax simulation peaked at about 40 GB locally (VALIDATION.md).
MEMORY_MIB = 65536
CPU = 2.0

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install_from_requirements(str(REQUIREMENTS))
    .workdir(WORK)
    .run_commands(
        'python -c "from policyengine.provenance.dataset_materialization import '
        "materialize_dataset; print(materialize_dataset('us').path)\""
    )
    .add_local_dir(
        str(HERE),
        remote_path=REMOTE,
        ignore=["runs", "runs/**", "**/__pycache__", "*.md", "*.txt"],
    )
)
app = modal.App("scorecard-campaign-us", image=image)
volume = modal.Volume.from_name(VOLUME, create_if_missing=True)
# Each state's slice of the ACS local-area release, as
# pipeline/produce_acs_local_state_reforms.py mounts it.
slices = modal.Volume.from_name("cpid-populace-slices")


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


@app.function(
    memory=MEMORY_MIB,
    cpu=CPU,
    timeout=2 * 3600,
    volumes={"/out": volume, "/slices": slices.read_only()},
    retries=modal.Retries(max_retries=1, initial_delay=10.0),
)
def simulate(family: str, tag: str, job: dict) -> dict:
    """One job in this container's process; its result also lands on the
    Volume."""
    import os
    import platform
    import resource

    os.chdir(WORK)
    if REMOTE not in sys.path:
        sys.path.insert(0, REMOTE)
    from common import _child

    job = dict(job)
    key = job.pop("key")
    started = _now()
    result = _child(job)
    # common._child divides ru_maxrss by 1e9 (bytes on macOS); Linux reports
    # KiB.
    result["maxrss_gb"] = round(
        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024 / 1e9, 2
    )
    result.update(
        key=key,
        started_at=started,
        finished_at=_now(),
        container={
            "python": platform.python_version(),
            "platform": platform.platform(),
            "memory_mib": MEMORY_MIB,
            "cpu": CPU,
        },
    )
    path = Path("/out", family, tag, f"{key}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1) + "\n")
    volume.commit()
    return result


@app.function(timeout=8 * 3600, volumes={"/out": volume}, memory=2048)
def drive(family: str, tag: str, jobs: list[dict]) -> dict:
    """Fan the jobs out (one container each) and collect them; failures are
    recorded by key, never filled in."""
    n = len(jobs)
    results, failures = {}, {}
    # drain the iterator before pairing (zip would close it mid-iteration)
    outputs = list(simulate.map([family] * n, [tag] * n, jobs, return_exceptions=True))
    for job, out in zip(jobs, outputs):
        if isinstance(out, BaseException):
            failures[job["key"]] = repr(out)
            print(f"FAILED {job['key']}: {out!r}", flush=True)
        else:
            results[out["key"]] = out
            print(f"done {out['key']} ({out['seconds']}s)", flush=True)
    base = Path("/out", family, tag)
    base.mkdir(parents=True, exist_ok=True)
    (base / "results.json").write_text(json.dumps(results, indent=1) + "\n")
    (base / "failures.json").write_text(json.dumps(failures, indent=1) + "\n")
    volume.commit()
    return {"results": results, "failures": failures}


@app.local_entrypoint()
def main(family: str, only: str = "", results_out: str = "", wait: bool = True):
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    module = importlib.import_module(family)
    jobs = module.jobs()
    if only:
        keys = set(only.split(","))
        unknown = keys - {j["key"] for j in jobs}
        if unknown:
            raise SystemExit(f"unknown job keys: {sorted(unknown)}")
        jobs = [j for j in jobs if j["key"] in keys]
    tag = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    call = drive.spawn(family, tag, jobs)
    print(
        f"spawned {call.object_id}: {len(jobs)} jobs -> {VOLUME}:/{family}/{tag}/",
        flush=True,
    )
    if not wait:
        return
    payload = call.get()
    results, failures = payload["results"], payload["failures"]
    if results_out:
        Path(results_out).write_text(json.dumps(results, indent=1) + "\n")
        print(f"wrote {results_out}")
    for key, r in sorted(results.items()):
        print(key, r["seconds"], "s", r["maxrss_gb"], "GB", flush=True)
    if failures:
        raise SystemExit(f"{len(failures)} jobs failed: {sorted(failures)}")
    if only:
        return
    rows, meta = module.assemble(results)
    meta["modal"] = {"app": app.name, "call": call.object_id, "tag": tag}
    out = module.write(rows, meta)
    module.summary(meta)
    print(f"wrote {len(rows)} rows to {out}")

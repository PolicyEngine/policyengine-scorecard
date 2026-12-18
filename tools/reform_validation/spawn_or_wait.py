"""Decide whether a Modal backfill run is in flight, dead, or missing — and
spawn (or re-spawn) it when needed.

The spawner records the Modal call id, the spawn time and the spawn count at
``rv_<sha8>/{call_id,spawned_at,attempts}``; the app writes
``rv_<sha8>/started`` when a run begins and ``rv_<sha8>/failed`` (naming its
call id) if it raises. A marker alone is not proof of life: if the producer
dies after the marker is written, every later tick would see "in flight" and
nothing would ever retry (PR #112 review). So ``check`` asks Modal for the
recorded call's status first. Re-spawning is safe: the Volume-backed workdir
checkpoints batch partials, so a re-spawn resumes rather than restarts.

Modal re-raises a failed call's own exception from ``get()`` (a
``CalledProcessError``, ``HTTPError``, ...), so an exception is not by itself
proof of death — it may be a transport error. A call counts as dead when the
app recorded a failure for it, Modal raised one of its own terminal errors, or
it was spawned longer ago than any run can last (24h against the 8h function
timeout). Anything else is a WAIT, and that WAIT is bounded by the same 24h.

Re-spawns are capped at ``MAX_ATTEMPTS`` per release. Past the cap ``check``
answers FAIL and the workflow fails the tick, so a producer that cannot run
(a missing dependency, a revision refusal that recurs) turns the schedule red
instead of re-spawning a 64GB container every few hours behind green ticks.
Delete ``rv_<sha8>/attempts`` on the Volume to re-arm after a fix.

Usage (from the repo root, Modal credentials in the environment):
    python3 tools/reform_validation/spawn_or_wait.py check <release_id>
        prints WAIT, SPAWN or FAIL on stdout (reasons go to stderr)
    python3 tools/reform_validation/spawn_or_wait.py spawn <release_id> \\
        <producer_ref> <driver_ref>
        spawns the backfill and records its call id on the Volume
    python3 tools/reform_validation/spawn_or_wait.py verify <release_id> \\
        <artifact_path>
        exits non-zero unless the artifact came from the recorded call
"""

import hashlib
import json
import re
import sys
import tempfile
import time
from pathlib import Path

import modal
import modal.exception as _mexc

from modal_backfill_app import APP_NAME, VOLUME_NAME

# Past the 8h function timeout with room to spare: a call spawned this long
# ago cannot still be running, whatever get() says.
STALE_AFTER_SECONDS = 24 * 3600
MAX_ATTEMPTS = 3
_SHA = re.compile(r"\A[0-9a-f]{7,64}\Z")

# Modal's own errors for a call that is over and did not succeed. A failed
# call's user-code exception is re-raised as itself, so it is not in this
# list; the app's `failed` marker or the call's age decides those. Built
# defensively so a Modal client that renames/omits one doesn't break the
# import.
_TERMINAL_CALL_ERRORS = tuple(
    e
    for e in (
        getattr(_mexc, "RemoteError", None),
        getattr(_mexc, "ExecutionError", None),
        getattr(_mexc, "FunctionTimeoutError", None),
        getattr(_mexc, "InternalFailure", None),
        getattr(_mexc, "NotFoundError", None),
        getattr(_mexc, "InvalidError", None),
    )
    if isinstance(e, type) and issubclass(e, BaseException)
)


def _sha8(release_id: str) -> str:
    return hashlib.sha256(release_id.encode()).hexdigest()[:8]


def _read(vol: modal.Volume, path: str) -> str | None:
    """Read a small marker file. Returns None ONLY when the file is genuinely
    absent (FileNotFoundError); any other error (a transport blip) propagates,
    so callers fail closed instead of mistaking an unreadable marker for a
    missing one. Collapsing every error to None was the shared root of the
    blocker-2 double-spawn and the blocker-4 pin overwrite: a live run's
    call_id/producer_ref that momentarily fails to read looked like 'no run
    recorded' and triggered a respawn / fresh-main re-pin."""
    try:
        return b"".join(vol.read_file(path)).decode()
    except FileNotFoundError:
        return None


def _artifact_present(vol: modal.Volume, release_id: str) -> bool:
    """Whether the finished ``reform_validation_<id>.json`` is on the Volume.
    Used to guard the healthy-completion TOCTOU (blocker 2): a call that
    returns just after the drain listed the Volume has published its artifact,
    so a completed call is not proof the work still needs redoing."""
    target = f"reform_validation_{release_id}.json"
    for entry in vol.listdir("/"):
        if getattr(entry, "path", str(entry)).rsplit("/", 1)[-1] == target:
            return True
    return False


def _started_at(marker: str | None) -> float | None:
    for line in (marker or "").splitlines():
        if line.startswith("started_at "):
            return float(line.split()[1])
    return None


def _respawn(prefix: str, attempts: int, why: str) -> tuple[str, str]:
    """SPAWN while under the cap, FAIL past it (the tick goes red)."""
    if attempts >= MAX_ATTEMPTS:
        return (
            "FAIL",
            f"{why}; {attempts} spawns already, the cap is {MAX_ATTEMPTS}. Fix "
            f"the cause, then delete {prefix}/attempts on the Volume to re-arm.",
        )
    return (
        "SPAWN",
        f"{why} — re-spawning (spawn {attempts + 1} of {MAX_ATTEMPTS}); the "
        "workdir checkpoints make this a resume",
    )


def check(release_id: str) -> tuple[str, str]:
    vol = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)
    prefix = f"rv_{_sha8(release_id)}"

    # Consult the recorded call id FIRST. The spawner writes call_id right
    # after fn.spawn(), but the app only writes the `started` marker after
    # git clone + engine install (minutes later). Checking the marker first
    # (old behaviour) returned SPAWN in that window and double-spawned a live
    # run (blocker 2). Every marker read fails closed to WAIT — an unreadable
    # marker is NOT proof the run is absent.
    try:
        call_id = (_read(vol, f"{prefix}/call_id") or "").strip()
        spawned_at = _read(vol, f"{prefix}/spawned_at")
        attempts_raw = (_read(vol, f"{prefix}/attempts") or "0").strip()
        started = _read(vol, f"{prefix}/started")
    except Exception as e:
        return "WAIT", f"a marker is unreadable ({type(e).__name__}) — failing closed"
    # A count that reads but doesn't parse is not a transport blip; waiting on
    # it would never end, so say so.
    if not attempts_raw.isdigit():
        return (
            "FAIL",
            f"{prefix}/attempts is not a count ({attempts_raw!r}); delete it to "
            "re-arm.",
        )
    attempts = int(attempts_raw)

    if not call_id:
        # No call recorded: either nothing was ever spawned, or the spawner
        # died between fn.spawn() and recording the call id. The app's own
        # `started` marker covers the second case.
        if started is None:
            return "SPAWN", "no run recorded for this release"
        age = time.time() - (_started_at(started) or 0)
        if age < STALE_AFTER_SECONDS:
            return "WAIT", f"unrecorded run started {age / 3600:.1f}h ago"
        return _respawn(prefix, attempts, "unrecorded run's marker is stale")

    try:
        modal.FunctionCall.from_id(call_id).get(timeout=0)
    except TimeoutError:
        return "WAIT", f"call {call_id} is still running"
    except Exception as e:
        try:
            failed = _read(vol, f"{prefix}/failed")
        except Exception as e2:
            return (
                "WAIT",
                f"call {call_id}: failure marker unreadable "
                f"({type(e2).__name__}) — failing closed",
            )
        lines = (failed or "").splitlines()
        if lines and lines[0].strip() == call_id:
            reason = lines[1] if len(lines) > 1 else "no detail"
            return _respawn(prefix, attempts, f"call {call_id} failed: {reason}")
        if isinstance(e, _TERMINAL_CALL_ERRORS):
            return _respawn(
                prefix, attempts, f"call {call_id} ended ({type(e).__name__})"
            )
        stamp = float(spawned_at) if spawned_at else _started_at(started)
        if stamp is None:
            # A call id with no spawn time was recorded by an older spawner;
            # nothing here bounds how long to wait, so stop and say so rather
            # than WAIT forever.
            return (
                "FAIL",
                f"call {call_id} has no spawn time on the Volume and its status "
                f"is unreadable ({type(e).__name__}); inspect the call, then "
                f"delete {prefix} to start over.",
            )
        age = time.time() - stamp
        if age >= STALE_AFTER_SECONDS:
            return _respawn(
                prefix,
                attempts,
                f"call {call_id} spawned {age / 3600:.0f}h ago, past the "
                f"function timeout ({type(e).__name__})",
            )
        # Could not determine status — a transport/transient error, NOT proof
        # of death, and young enough that the run may still be going.
        return (
            "WAIT",
            f"call {call_id} status indeterminate ({type(e).__name__}: {e}); "
            f"spawned {age / 3600:.1f}h ago",
        )

    # Completed. Guard the TOCTOU: the drain may have listed the Volume just
    # before the app published, so a completed call is not proof the artifact
    # is missing — re-check before respawning finished work. An unreadable
    # re-check fails closed to WAIT.
    try:
        published = _artifact_present(vol, release_id)
    except Exception as e:
        return (
            "WAIT",
            f"call {call_id} completed; artifact re-check failed "
            f"({type(e).__name__}) — failing closed",
        )
    if published:
        return (
            "WAIT",
            f"call {call_id} finished and the artifact is present — "
            "the drain will harvest it",
        )
    return _respawn(
        prefix, attempts, f"call {call_id} finished but published no artifact"
    )


def spawn(release_id: str, producer_ref: str, driver_ref: str) -> None:
    # The driver revision is stamped on every partial and merge() refuses an
    # unknown one, so a run spawned without it would compute for hours and
    # then purge its work. Refuse before spawning instead (blocker 4).
    if not _SHA.match(driver_ref):
        raise SystemExit(
            f"driver_ref {driver_ref!r} is not a git sha — pass the scorecard "
            "commit the app was deployed from"
        )
    vol = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)
    prefix = f"rv_{_sha8(release_id)}"
    # Pin the producer ref for the life of this release: the FIRST spawn
    # records it, every re-spawn reuses it. Otherwise a re-spawn would
    # resolve a fresh microcosm main SHA and, resuming in the same
    # release-keyed workdir, merge partials from two producer revisions
    # (blocker 4). The workflow passes the current main SHA as the candidate;
    # a recorded ref overrides it. The marker reads fail CLOSED: an
    # unreadable producer_ref aborts rather than silently re-resolving fresh
    # main and overwriting the pin (the blocker-2 mechanism reappearing
    # inside b4), and an unreadable count aborts rather than reset the cap.
    try:
        recorded = _read(vol, f"{prefix}/producer_ref")
        attempts = int((_read(vol, f"{prefix}/attempts") or "0").strip() or 0)
    except Exception as e:
        raise SystemExit(
            f"spawn markers unreadable ({type(e).__name__}) — refusing to spawn "
            "rather than risk overwriting the pin or resetting the spawn cap"
        )
    ref = recorded.strip() if recorded else producer_ref

    fn = modal.Function.from_name(APP_NAME, "backfill")
    call = fn.spawn(release_id, ref, driver_ref)
    markers = {
        "call_id": call.object_id,
        # release_id in the workdir lets the schedule re-find a run that was
        # spawned, became non-latest, and died before publishing (blocker 3)
        # — sha8 is one-way, so the id has to be stored to be enumerable.
        "release_id": release_id,
        "spawned_at": str(int(time.time())),
        "attempts": str(attempts + 1),
    }
    if recorded is None:
        markers["producer_ref"] = ref
    with tempfile.TemporaryDirectory() as tmp:
        with vol.batch_upload(force=True) as batch:
            for name, value in markers.items():
                p = Path(tmp, name)
                p.write_text(value)
                batch.put_file(p, f"{prefix}/{name}")
    pinned = " (pinned from first spawn)" if recorded else ""
    print(
        f"spawned Modal backfill {call.object_id} for {release_id} "
        f"at microcosm {ref[:9]}{pinned}, spawn {attempts + 1} of {MAX_ATTEMPTS}",
        file=sys.stderr,
    )


def verify_harvest(release_id: str, artifact_path: Path) -> None:
    """Refuse an artifact unless it names the call the spawner recorded.

    Both ids are required (re-gate round 3, finding 2): an unreadable or
    missing recorded id, or an artifact with no ``modal_call_id``, is a
    refusal, not a skip, because either means the artifact can't be tied to
    a run this workflow started."""
    vol = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)
    prefix = f"rv_{_sha8(release_id)}"
    recorded = (_read(vol, f"{prefix}/call_id") or "").strip()
    artifact = json.loads(Path(artifact_path).read_text())
    attested = str((artifact.get("_attestation") or {}).get("modal_call_id") or "")
    if not recorded or not attested or recorded != attested.strip():
        raise SystemExit(
            f"{release_id}: Modal call id mismatch (artifact={attested!r}, "
            f"recorded={recorded!r}) — refusing an artifact this workflow "
            "can't tie to a run it started."
        )


def _id_timestamp(release_id: str) -> str:
    # Trailing YYYYMMDD(THHMMSSZ) — enough to order releases oldest-first
    # without importing the ingest (kept dependency-free for the workflow).
    m = re.search(r"(\d{8})(T\d{6}Z)?$", release_id)
    return m.group(0) if m else release_id


def list_artifacts() -> list[str]:
    """Release ids that have a published reform_validation_<id>.json on the
    Volume, oldest-first. The workflow drains these into raw/ regardless of
    which release is currently ``latest`` — so a run that finished after
    ``latest`` advanced is never stranded (blocker 3)."""
    vol = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)
    ids = []
    for entry in vol.listdir("/"):
        name = getattr(entry, "path", str(entry)).rsplit("/", 1)[-1]
        if name.startswith("reform_validation_") and name.endswith(".json"):
            ids.append(name[len("reform_validation_") : -len(".json")])
    return sorted(ids, key=_id_timestamp)


def list_pending() -> list[str]:
    """Release ids that have a spawned workdir (``rv_<sha8>/release_id``) but
    no published artifact yet — runs in flight OR dead-before-publish. The
    schedule uses this to revisit a release that became non-latest and then
    died before publishing, which the latest-only spawn path would never
    retry (blocker 3). Oldest-first; artifacts already draining are excluded."""
    vol = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)
    published = set(list_artifacts())
    ids = []
    for entry in vol.listdir("/"):
        name = getattr(entry, "path", str(entry)).rstrip("/").rsplit("/", 1)[-1]
        if not name.startswith("rv_"):
            continue
        rid = _read(vol, f"{name}/release_id")  # None if not written yet
        if rid and rid.strip() and rid.strip() not in published:
            ids.append(rid.strip())
    return sorted(set(ids), key=_id_timestamp)


def main() -> None:
    mode = sys.argv[1]
    if mode == "check":
        decision, reason = check(sys.argv[2])
        print(reason, file=sys.stderr)
        print(decision)
    elif mode == "spawn":
        # spawn <release_id> <producer_ref> <driver_ref>
        if len(sys.argv) != 5:
            raise SystemExit("usage: spawn <release_id> <producer_ref> <driver_ref>")
        spawn(sys.argv[2], sys.argv[3], sys.argv[4])
    elif mode == "verify":
        verify_harvest(sys.argv[2], Path(sys.argv[3]))
    elif mode == "artifacts":
        for rid in list_artifacts():
            print(rid)
    elif mode == "pending":
        for rid in list_pending():
            print(rid)
    else:
        raise SystemExit(
            f"unknown mode {mode!r}; use check, spawn, verify, artifacts or pending"
        )


if __name__ == "__main__":
    main()

"""Spawn/liveness decision table for tools/reform_validation/spawn_or_wait.py
(re-gate blocker 2/3). Modal isn't a CI dependency and the module imports it at
top level, so we stub `modal`, `modal.exception`, and `modal_backfill_app` in
sys.modules before importing spawn_or_wait, then drive check() through the
decision table — especially the fail-closed paths that a transport blip must
never turn into a respawn."""

import json
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

# --------------------------------------------------------------------------- #
# Stubs, installed before importing spawn_or_wait
# --------------------------------------------------------------------------- #
_STATE = {
    "files": {},  # path -> str contents
    "errors": {},  # path -> Exception to raise on read
    "listing": [],  # entries returned by listdir("/")
    "call_get": "timeout",  # "timeout" | None (completed) | Exception
    "listdir_error": None,
    "spawned": [],  # (release_id, producer_ref, driver_ref) per fn.spawn()
}

_mexc = types.ModuleType("modal.exception")
for _name in (
    "RemoteError",
    "ExecutionError",
    "FunctionTimeoutError",
    "InternalFailure",
    "NotFoundError",
    "InvalidError",
):
    setattr(_mexc, _name, type(_name, (Exception,), {}))


class _Entry:
    def __init__(self, path):
        self.path = path


class _FakeVolume:
    @staticmethod
    def from_name(name, create_if_missing=False):
        return _FakeVolume()

    def read_file(self, path):
        err = _STATE["errors"].get(path)
        if err is not None:
            raise err
        if path in _STATE["files"]:
            return [_STATE["files"][path].encode()]
        raise FileNotFoundError(path)

    def listdir(self, path):
        if _STATE["listdir_error"] is not None:
            raise _STATE["listdir_error"]
        return _STATE["listing"]

    def batch_upload(self, force=False):
        return _FakeBatch()


class _FakeBatch:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def put_file(self, local, remote):
        _STATE["files"][remote] = Path(local).read_text()


class _FakeFunctionCall:
    @staticmethod
    def from_id(call_id):
        return _FakeFunctionCall()

    def get(self, timeout=0):
        beh = _STATE["call_get"]
        if beh == "timeout":
            raise TimeoutError()
        if isinstance(beh, Exception):
            raise beh
        return None  # completed successfully


class _FakeFunction:
    @staticmethod
    def from_name(app, name):
        return _FakeFunction()

    def spawn(self, *args):
        _STATE["spawned"].append(args)
        return types.SimpleNamespace(object_id=f"call-{len(_STATE['spawned'])}")


_modal = types.ModuleType("modal")
_modal.Volume = _FakeVolume
_modal.FunctionCall = _FakeFunctionCall
_modal.Function = _FakeFunction
_modal.exception = _mexc
sys.modules["modal"] = _modal
sys.modules["modal.exception"] = _mexc

_app = types.ModuleType("modal_backfill_app")
_app.APP_NAME = "app"
_app.VOLUME_NAME = "vol"
sys.modules["modal_backfill_app"] = _app

TOOLS = Path(__file__).resolve().parent.parent / "tools" / "reform_validation"
sys.path.insert(0, str(TOOLS))
import spawn_or_wait  # noqa: E402

REL = "populace-us-2024-buildp-sparse-rmloss100-deadbeef-20260801T000000Z"
PREFIX = f"rv_{spawn_or_wait._sha8(REL)}"


def _reset(**over):
    _STATE.update(
        files={},
        errors={},
        listing=[],
        call_get="timeout",
        listdir_error=None,
        spawned=[],
    )
    _STATE.update(over)


def _started(age_hours):
    return f"{REL}\nproducer abc\nstarted_at {int(time.time() - age_hours * 3600)}\n"


# --------------------------------------------------------------------------- #
# Decision table
# --------------------------------------------------------------------------- #
def test_call_running_waits():
    _reset(files={f"{PREFIX}/call_id": "call-1"}, call_get="timeout")
    assert spawn_or_wait.check(REL)[0] == "WAIT"


def test_call_terminally_failed_spawns():
    _reset(files={f"{PREFIX}/call_id": "call-1"}, call_get=_mexc.RemoteError("boom"))
    assert spawn_or_wait.check(REL)[0] == "SPAWN"


def test_completed_with_artifact_waits_not_respawn():
    # Healthy-completion TOCTOU: the call returned and the artifact IS on the
    # Volume — the drain will harvest it; respawning would redo finished work.
    _reset(
        files={f"{PREFIX}/call_id": "call-1"},
        call_get=None,
        listing=[_Entry(f"reform_validation_{REL}.json")],
    )
    assert spawn_or_wait.check(REL)[0] == "WAIT"


def test_completed_without_artifact_spawns():
    _reset(files={f"{PREFIX}/call_id": "call-1"}, call_get=None, listing=[])
    assert spawn_or_wait.check(REL)[0] == "SPAWN"


def test_call_id_unreadable_fails_closed_to_wait():
    # THE blocker-2 fix: a transport blip reading the call_id marker must not
    # look like "no run recorded" and double-spawn a live 64GB container.
    _reset(errors={f"{PREFIX}/call_id": ConnectionError("blip")})
    assert spawn_or_wait.check(REL)[0] == "WAIT"


def test_indeterminate_with_recent_marker_waits():
    _reset(
        files={f"{PREFIX}/call_id": "call-1", f"{PREFIX}/started": _started(1)},
        call_get=ConnectionError("blip"),  # not a terminal Modal error
    )
    assert spawn_or_wait.check(REL)[0] == "WAIT"


def test_no_run_recorded_spawns():
    _reset()
    assert spawn_or_wait.check(REL)[0] == "SPAWN"


def test_no_call_id_stale_marker_spawns():
    _reset(files={f"{PREFIX}/started": _started(30)})  # >24h
    assert spawn_or_wait.check(REL)[0] == "SPAWN"


def test_no_call_id_recent_marker_waits():
    _reset(files={f"{PREFIX}/started": _started(1)})
    assert spawn_or_wait.check(REL)[0] == "WAIT"


def test_read_fails_closed_only_on_missing_file():
    # _read returns None only for a genuinely absent file; any other error
    # propagates (so callers can fail closed).
    _reset(errors={"x": ConnectionError("blip")})
    vol = spawn_or_wait.modal.Volume.from_name("vol")
    assert spawn_or_wait._read(vol, "absent") is None
    with pytest.raises(ConnectionError):
        spawn_or_wait._read(vol, "x")


# --------------------------------------------------------------------------- #
# A failed call is seen as failed, and re-spawns are capped (round 3, finding
# 1; blocker 4's silent refuse loop)
# --------------------------------------------------------------------------- #
# What Modal's get() raises for a call whose app raised: the user-code
# exception itself, here the app's own check_returncode().
_REMOTE_FAILURE = subprocess.CalledProcessError(1, ["python", "/root/backfill.py"])


def _spawned(age_hours):
    return str(int(time.time() - age_hours * 3600))


def test_failed_run_before_its_started_marker_is_respawned_not_waited_on():
    # The producer dies during install or the --plan smoke, before it writes
    # `started`. The old check took the re-raised CalledProcessError for a
    # transport error and, with a call id and no marker, answered WAIT on
    # every tick for ever, behind green ticks. The app's failure marker names
    # the call, so it is seen as dead and re-spawned.
    _reset(
        files={
            f"{PREFIX}/call_id": "call-1",
            f"{PREFIX}/spawned_at": _spawned(1),
            f"{PREFIX}/attempts": "1",
            f"{PREFIX}/failed": "call-1\nCalledProcessError: exit 1\n",
        },
        call_get=_REMOTE_FAILURE,
    )
    decision, reason = spawn_or_wait.check(REL)
    assert decision == "SPAWN"
    assert "CalledProcessError: exit 1" in reason


def test_unreadable_status_waits_at_most_a_day():
    # Without a failure marker an exception may be a transport error, so a
    # young call is a WAIT — but only until no run could still be going.
    files = {f"{PREFIX}/call_id": "call-1", f"{PREFIX}/attempts": "1"}
    _reset(
        files={**files, f"{PREFIX}/spawned_at": _spawned(2)},
        call_get=_REMOTE_FAILURE,
    )
    assert spawn_or_wait.check(REL)[0] == "WAIT"
    _reset(
        files={**files, f"{PREFIX}/spawned_at": _spawned(25)},
        call_get=_REMOTE_FAILURE,
    )
    assert spawn_or_wait.check(REL)[0] == "SPAWN"


def test_failure_marker_from_an_earlier_call_is_ignored():
    # A marker left by the call before a re-spawn says nothing about the
    # current one.
    _reset(
        files={
            f"{PREFIX}/call_id": "call-2",
            f"{PREFIX}/spawned_at": _spawned(1),
            f"{PREFIX}/failed": "call-1\nboom\n",
        },
        call_get=ConnectionError("blip"),
    )
    assert spawn_or_wait.check(REL)[0] == "WAIT"


def test_unreadable_failure_marker_fails_closed():
    _reset(
        files={f"{PREFIX}/call_id": "call-1", f"{PREFIX}/spawned_at": _spawned(30)},
        errors={f"{PREFIX}/failed": ConnectionError("blip")},
        call_get=_REMOTE_FAILURE,
    )
    assert spawn_or_wait.check(REL)[0] == "WAIT"


@pytest.mark.parametrize(
    "call_get, listing",
    [
        (_mexc.RemoteError("boom"), []),  # terminal Modal error
        (None, []),  # finished, published nothing
    ],
)
def test_respawns_stop_at_the_cap(call_get, listing):
    files = {f"{PREFIX}/call_id": "call-3", f"{PREFIX}/spawned_at": _spawned(1)}
    _reset(
        files={**files, f"{PREFIX}/attempts": str(spawn_or_wait.MAX_ATTEMPTS - 1)},
        call_get=call_get,
        listing=listing,
    )
    assert spawn_or_wait.check(REL)[0] == "SPAWN"
    _reset(
        files={**files, f"{PREFIX}/attempts": str(spawn_or_wait.MAX_ATTEMPTS)},
        call_get=call_get,
        listing=listing,
    )
    decision, reason = spawn_or_wait.check(REL)
    assert decision == "FAIL"
    assert f"{PREFIX}/attempts" in reason  # says how to re-arm


def test_call_without_a_spawn_time_fails_loudly():
    # Nothing bounds the wait for a call recorded without a spawn time, so
    # check says so instead of answering WAIT for ever.
    _reset(files={f"{PREFIX}/call_id": "call-1"}, call_get=_REMOTE_FAILURE)
    assert spawn_or_wait.check(REL)[0] == "FAIL"


def test_corrupt_spawn_count_fails_loudly_not_waits():
    # Read fine, parses badly: no transport error to wait out.
    _reset(
        files={f"{PREFIX}/call_id": "call-1", f"{PREFIX}/attempts": "two"},
        call_get=_mexc.RemoteError("boom"),
    )
    assert spawn_or_wait.check(REL)[0] == "FAIL"


def test_unreadable_spawn_count_fails_closed():
    _reset(
        files={f"{PREFIX}/call_id": "call-1"},
        errors={f"{PREFIX}/attempts": ConnectionError("blip")},
        call_get=_mexc.RemoteError("boom"),
    )
    assert spawn_or_wait.check(REL)[0] == "WAIT"


# --------------------------------------------------------------------------- #
# spawn
# --------------------------------------------------------------------------- #
DRIVER = "0123456789abcdef0123456789abcdef01234567"


@pytest.mark.parametrize("driver", ["unknown", "", "main", "0123abc; rm -rf /"])
def test_spawn_refuses_a_driver_ref_merge_would_reject(driver):
    # merge() refuses partials stamped with an unknown driver, so a run
    # spawned without a real sha would compute for hours and purge its work.
    _reset()
    with pytest.raises(SystemExit, match="driver_ref"):
        spawn_or_wait.spawn(REL, "aaaaaaa", driver)
    assert _STATE["spawned"] == []


def test_spawn_records_markers_pins_the_producer_and_counts():
    _reset()
    spawn_or_wait.spawn(REL, "aaaaaaa", DRIVER)
    files = _STATE["files"]
    assert files[f"{PREFIX}/call_id"] == "call-1"
    assert files[f"{PREFIX}/release_id"] == REL
    assert files[f"{PREFIX}/producer_ref"] == "aaaaaaa"
    assert files[f"{PREFIX}/attempts"] == "1"
    assert abs(int(files[f"{PREFIX}/spawned_at"]) - time.time()) < 60
    # A re-spawn after microcosm main moved keeps the first producer ref.
    spawn_or_wait.spawn(REL, "bbbbbbb", DRIVER)
    assert _STATE["spawned"][-1] == (REL, "aaaaaaa", DRIVER)
    assert files[f"{PREFIX}/call_id"] == "call-2"
    assert files[f"{PREFIX}/attempts"] == "2"


@pytest.mark.parametrize("marker", ["producer_ref", "attempts"])
def test_spawn_refuses_when_a_marker_is_unreadable(marker):
    # Re-resolving the pin or resetting the cap on a transport blip would
    # undo blocker 4's pin and this round's spawn cap.
    _reset(errors={f"{PREFIX}/{marker}": ConnectionError("blip")})
    with pytest.raises(SystemExit, match="unreadable"):
        spawn_or_wait.spawn(REL, "aaaaaaa", DRIVER)
    assert _STATE["spawned"] == []


# --------------------------------------------------------------------------- #
# Harvest: the artifact must come from the recorded call (round 3, finding 2)
# --------------------------------------------------------------------------- #
def _artifact(tmp_path, attestation):
    p = tmp_path / "artifact.json"
    body = {"release_id": REL, "reforms": []}
    if attestation is not None:
        body["_attestation"] = attestation
    p.write_text(json.dumps(body))
    return p


def test_harvest_accepts_the_recorded_call(tmp_path):
    _reset(files={f"{PREFIX}/call_id": "call-7\n"})
    spawn_or_wait.verify_harvest(REL, _artifact(tmp_path, {"modal_call_id": "call-7"}))


@pytest.mark.parametrize(
    "files, attestation",
    [
        # The workflow used to skip the comparison in each of these cases.
        ({}, {"modal_call_id": "call-7"}),  # no recorded id (workdir gone)
        ({f"{PREFIX}/call_id": ""}, {"modal_call_id": "call-7"}),
        ({f"{PREFIX}/call_id": "call-7"}, {"modal_call_id": ""}),
        ({f"{PREFIX}/call_id": "call-7"}, {}),
        ({f"{PREFIX}/call_id": "call-7"}, None),  # no attestation at all
        ({f"{PREFIX}/call_id": "call-7"}, {"modal_call_id": "call-8"}),
    ],
)
def test_harvest_refuses_an_artifact_it_cannot_tie_to_the_run(
    tmp_path, files, attestation
):
    _reset(files=files)
    with pytest.raises(SystemExit, match="call id mismatch"):
        spawn_or_wait.verify_harvest(REL, _artifact(tmp_path, attestation))


def test_harvest_fails_closed_when_the_recorded_id_is_unreadable(tmp_path):
    _reset(errors={f"{PREFIX}/call_id": ConnectionError("blip")})
    with pytest.raises(ConnectionError):
        spawn_or_wait.verify_harvest(
            REL, _artifact(tmp_path, {"modal_call_id": "call-7"})
        )

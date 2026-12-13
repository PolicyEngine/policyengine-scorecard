"""Exercise the lane mirror with independent processes and a scratch feed."""

import fcntl
import json
import multiprocessing
import os
from contextlib import closing
from pathlib import Path
from stat import S_IMODE
from textwrap import dedent
from unittest.mock import patch

import pytest

from scorecard_db.db import ScorecardDB
from scorecard_db.ingest_harvest import sync_lane_feed

CTX = multiprocessing.get_context("spawn")
TIMEOUT = 20
UPDATED = "2026-08-02"
LANES = ("alpha", "beta", "gamma")
META = {"country": "US", "source": "Synthetic"}


@pytest.fixture
def lane_feed(tmp_path):
    db_path = tmp_path / "lanes.db"
    with closing(ScorecardDB(db_path)) as db:
        for lane in LANES:
            db.set_lane(lane, "computed", f"{lane} — ready", UPDATED)
    feed_path = tmp_path / "lanes.json"
    feed_path.write_text(
        '{"updated":"2026-08-03","lanes":'
        '[{"id":"alpha","country":"US","stage":"registered"}]}'
    )
    return db_path, feed_path


@pytest.fixture
def start_process():
    children = []

    def start(target, *args):
        child = CTX.Process(target=target, args=args)
        child.start()
        children.append(child)
        return child

    yield start
    for child in children:
        if child.is_alive():
            child.kill()
        child.join(TIMEOUT)
        child.close()


def _join(child, exitcode=0):
    child.join(TIMEOUT)
    assert child.exitcode == exitcode


def _sync(db_path, feed_path, lane, updated=UPDATED):
    with closing(ScorecardDB(db_path)) as db:
        assert sync_lane_feed(db, feed_path, updated, {lane: META}) == 1


def _pause_after_read(db_path, feed_path, read, resume):
    read_text = Path.read_text

    def pause(path, *args, **kwargs):
        snapshot = read_text(path, *args, **kwargs)
        if path == feed_path:
            read.set()
            assert resume.wait(TIMEOUT)
        return snapshot

    with patch.object(Path, "read_text", pause):
        _sync(db_path, feed_path, "alpha", "2026-08-04")


def _contend(db_path, feed_path, lane, arrived):
    flock = fcntl.flock

    def signal_if_blocked(lock, operation):
        if operation == fcntl.LOCK_EX:
            try:
                flock(lock, operation | fcntl.LOCK_NB)
            except BlockingIOError:
                arrived.set()
            else:
                return
        flock(lock, operation)

    with patch.object(fcntl, "flock", signal_if_blocked):
        _sync(db_path, feed_path, lane)
    # With the old implementation the contender can finish while alpha
    # still holds a stale snapshot. A fixed contender signals on contention.
    arrived.set()


def test_concurrent_syncs_keep_all_lane_updates(lane_feed, start_process):
    read, resume = CTX.Event(), CTX.Event()
    first = start_process(_pause_after_read, *lane_feed, read, resume)
    assert read.wait(TIMEOUT)
    contenders = []
    for lane in ("beta", "gamma"):
        arrived = CTX.Event()
        contenders.append(start_process(_contend, *lane_feed, lane, arrived))
        assert arrived.wait(TIMEOUT)
    resume.set()
    for child in [first, *contenders]:
        _join(child)

    _, feed_path = lane_feed
    feed = json.loads(feed_path.read_bytes())
    assert feed["updated"] == "2026-08-04"
    assert {entry["id"]: entry["note"] for entry in feed["lanes"]} == {
        lane: f"{lane} — ready" for lane in LANES
    }


def _pause_before_publish(db_path, feed_path, ready, resume):
    open_path = Path.open
    replace = os.replace

    def pause():
        ready.set()
        assert resume.wait(TIMEOUT)

    def after_truncate(path, mode="r", *args, **kwargs):
        handle = open_path(path, mode, *args, **kwargs)
        if path == feed_path and mode == "w":
            pause()
        return handle

    def before_replace(source, target):
        if target == feed_path:
            pause()
        replace(source, target)

    with (
        patch.object(Path, "open", after_truncate),
        patch.object(os, "replace", before_replace),
    ):
        _sync(db_path, feed_path, "beta")


def _read_old_feed(feed_path, expected):
    assert json.loads(feed_path.read_bytes()) == expected


def test_readers_see_complete_feed_during_sync(lane_feed, start_process):
    _, feed_path = lane_feed
    original = json.loads(feed_path.read_bytes())
    ready, resume = CTX.Event(), CTX.Event()
    writer = start_process(_pause_before_publish, *lane_feed, ready, resume)
    assert ready.wait(TIMEOUT)
    readers = [start_process(_read_old_feed, feed_path, original) for _ in range(2)]
    try:
        for reader in readers:
            _join(reader)
    finally:
        resume.set()
        _join(writer)
    assert json.loads(feed_path.read_bytes())["lanes"][-1]["id"] == "beta"


def _crash_before_replace(db_path, feed_path):
    def crash(source, target):
        staged = Path(source)
        assert target == feed_path and staged.parent == feed_path.parent
        assert json.loads(staged.read_bytes())["lanes"][-1]["id"] == "beta"
        os._exit(17)

    with patch.object(os, "replace", crash):
        _sync(db_path, feed_path, "beta")


def test_crash_before_replace_keeps_previous_feed(lane_feed, start_process):
    _, feed_path = lane_feed
    original = feed_path.read_bytes()
    _join(start_process(_crash_before_replace, *lane_feed), exitcode=17)
    assert feed_path.read_bytes() == original
    assert json.loads(feed_path.read_bytes())["lanes"][0]["stage"] == "registered"

    _join(start_process(_sync, *lane_feed, "gamma"))
    assert [entry["id"] for entry in json.loads(feed_path.read_bytes())["lanes"]] == [
        "alpha",
        "gamma",
    ]


def test_single_sync_preserves_legacy_output_bytes(lane_feed):
    db_path, feed_path = lane_feed
    feed_path.chmod(0o644)
    with closing(ScorecardDB(db_path)) as db:
        assert (
            sync_lane_feed(db, feed_path, UPDATED, dict.fromkeys(LANES[:2], META)) == 2
        )

    assert S_IMODE(feed_path.stat().st_mode) == 0o644
    assert (
        feed_path.read_bytes()
        == dedent(
            r"""
        {
         "updated": "2026-08-03",
         "lanes": [
          {
           "id": "alpha",
           "country": "US",
           "stage": "computed",
           "running": false,
           "updated": "2026-08-02",
           "note": "alpha \u2014 ready"
          },
          {
           "id": "beta",
           "country": "US",
           "source": "Synthetic",
           "stage": "computed",
           "running": false,
           "updated": "2026-08-02",
           "note": "beta \u2014 ready"
          }
         ]
        }
        """
        )
        .lstrip("\n")
        .encode()
    )

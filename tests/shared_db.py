"""One read-only copy of the built database, shared by the tests that only
read it.

The share is a snapshot of data/scorecard.db (snapshot below: a clone on
APFS, which writes no data blocks, and a byte copy elsewhere) with its
write bits cleared. SQLite opens a file it cannot write read-only, so any
write through it fails at once with "attempt to write a readonly
database", inside the test that tried. Two checks catch a write that gets
around the mode bits (a test that chmods the file back, or a process
running as root): every test that takes the share compares its stat
signature before and after, and the session compares the file's SHA-256 at
the end with the one taken when the share was made. The session check
also covers readers that use the session fixture directly.

Before it seals the share, the session lets a ``prepare`` step write to it.
conftest.py's step opens it with ScorecardDB, whose open brings a file
whose schema is not the code's up to the code's (scorecard_db/db.py:
_migrate and _ensure_view) and writes nothing to a file this code built.
So no reader ever needs to write, and a data/scorecard.db built by older
code or another branch is migrated in the share, never in place.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import sqlite3
import stat
from pathlib import Path

import clone_copy


class SharedDatabaseWritten(AssertionError):
    """A test changed the database that read-only tests share."""


class StaleDatabaseWarning(UserWarning):
    """The built database's schema is not the code's."""


def sha256(path) -> str:
    with open(path, "rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def _stat(path) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def _signature(st: os.stat_result | None) -> tuple | None:
    if st is None:
        return None
    return (
        st.st_dev,
        st.st_ino,
        st.st_size,
        st.st_mtime_ns,
        st.st_ctime_ns,
        st.st_mode,
    )


def siblings(path) -> list[str]:
    """Files beside the share: SQLite's -journal, -wal or -shm would mean a
    connection opened it for writing."""
    path = Path(path)
    try:
        return sorted(p.name for p in path.parent.iterdir() if p.name != path.name)
    except FileNotFoundError:
        return []


def snapshot(source, dest, copy=clone_copy.copy2):
    """Copy the SQLite database at ``source`` to the new path ``dest`` as
    its readers see it, and return ``dest``.

    A file copy alone can catch the database mid-write. A writer that died
    inside a transaction (an interrupted build or ingest, which write
    data/scorecard.db in place) leaves its uncommitted pages in the file and
    the originals in a hot journal beside it, and a live writer can change
    the file while the copy runs. So the copy runs inside a read
    transaction on ``source``, as a reader's query would: SQLite first rolls
    back a hot journal (in place, as every reader of the file would), and a
    writer cannot change the file until the copy ends; one that holds it
    makes this wait, for up to a minute. A database in WAL mode keeps
    committed pages in its -wal file, which a file copy misses, so it goes
    through SQLite's backup API instead, into a copy in rollback mode; when
    this is the last connection to close, SQLite checkpoints the -wal file
    into the source and removes it, as any reader's last close does.
    """
    uri = Path(source).resolve().as_uri() + "?mode=rw"  # never create it
    conn = sqlite3.connect(uri, uri=True, timeout=60, isolation_level=None)
    try:
        conn.execute("BEGIN")
        conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
        if conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal":
            target = sqlite3.connect(dest)
            try:
                conn.backup(target)
                target.execute("PRAGMA journal_mode=DELETE")
            finally:
                target.close()
        else:
            copy(source, dest)
    finally:
        conn.close()  # ends the read transaction
    return Path(dest)


def bring_up_to_date(path) -> bool:
    """Open ``path`` with ScorecardDB, as a test would, and close it; return
    whether that wrote to the file (it does only when the file's schema is
    not the code's)."""
    from scorecard_db import ScorecardDB

    before = _signature(_stat(path))
    ScorecardDB(path).close()
    return _signature(_stat(path)) != before


@contextlib.contextmanager
def read_only_share(source, directory, prepare=None):
    """Yield a read-only snapshot after any preparation has run.

    Check the share's identity, mode, bytes and sidecars at session teardown.
    Keep the original file open so cleanup acts on it even if the path changes.
    """
    path = Path(directory) / Path(source).name
    snapshot(source, path)
    if prepare is not None:
        path.chmod(stat.S_IMODE(path.stat().st_mode) | stat.S_IWUSR)
        prepare(path)
    path.chmod(0o444)
    with path.open("rb") as original:
        before = os.fstat(original.fileno())
        expected = hashlib.file_digest(original, "sha256").hexdigest()
        try:
            yield path
        finally:
            original.seek(0)
            found = hashlib.file_digest(original, "sha256").hexdigest()
            after = _stat(path)
            extra = siblings(path)
            os.fchmod(original.fileno(), 0o644)
            if (
                after is None
                or not os.path.samestat(before, after)
                or before.st_mode != after.st_mode
                or found != expected
                or extra
            ):
                raise SharedDatabaseWritten(
                    f"the shared read-only database {path} changed during the "
                    f"session: signature {_signature(before)} -> {_signature(after)}, "
                    f"sha256 {expected} -> {found}, files beside it {extra}"
                )


@contextlib.contextmanager
def unchanged_by(path, who: str):
    """Raise SharedDatabaseWritten if the reader changes the share."""
    before = _stat(path)
    before_extra = siblings(path)
    with contextlib.ExitStack() as opened:
        fd = None
        if before is not None and stat.S_ISREG(before.st_mode):
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            opened.callback(os.close, fd)
        try:
            yield path
        finally:
            after = _stat(path)
            after_extra = siblings(path)
            if _signature(after) != _signature(before) or after_extra != before_extra:
                if (
                    fd is not None
                    and after is not None
                    and os.path.samestat(before, after)
                    and before.st_mode != after.st_mode
                    and os.path.samestat(before, os.fstat(fd))
                ):
                    os.fchmod(fd, stat.S_IMODE(before.st_mode))
                raise SharedDatabaseWritten(
                    f"{who} changed the shared read-only database {path}: "
                    f"signature {_signature(before)} -> {_signature(after)}, "
                    f"files beside it {before_extra} -> {after_extra}"
                )

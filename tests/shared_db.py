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
from typing import BinaryIO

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
    except (FileNotFoundError, NotADirectoryError, PermissionError):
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


def siblings(path) -> list[str] | None:
    """List files beside the share. Return None if listing is unavailable."""
    path = Path(path)
    try:
        return sorted(p.name for p in path.parent.iterdir() if p.name != path.name)
    except (FileNotFoundError, NotADirectoryError, PermissionError):
        return None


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


class ReadOnlyShare:
    def __init__(self, path: Path, original: BinaryIO):
        self.path = path
        self._original = original
        self._fd = original.fileno()
        self._sealed = os.fstat(self._fd)
        self._recheck_contents = False
        self._expected = self._digest()

    def _digest(self) -> str:
        self._original.seek(0)
        return hashlib.file_digest(self._original, "sha256").hexdigest()

    def _is_sealed(self, current: os.stat_result | None) -> bool:
        return (
            current is not None
            and os.path.samestat(self._sealed, current)
            and current.st_mode == self._sealed.st_mode
        )

    def _can_read(
        self, current: os.stat_result | None, extra: list[str] | None
    ) -> bool:
        if not self._is_sealed(current) or extra != []:
            self._recheck_contents = True
            return False
        if _signature(current) != _signature(self._sealed):
            self._recheck_contents = True
        return not self._recheck_contents or self._digest() == self._expected

    @contextlib.contextmanager
    def unchanged_by(self, who: str):
        """Give a reader the sealed file and report changes at teardown."""
        before = _stat(self.path)
        before_extra = siblings(self.path)
        if not self._can_read(before, before_extra):
            raise SharedDatabaseWritten(
                f"the shared read-only database {self.path} is unavailable to {who}: "
                f"expected {_signature(self._sealed)}, found {_signature(before)}, "
                f"files beside it {before_extra}"
            )
        try:
            yield self.path
        finally:
            try:
                after = _stat(self.path)
                after_extra = siblings(self.path)
            finally:
                if os.fstat(self._fd).st_mode != self._sealed.st_mode:
                    os.fchmod(self._fd, stat.S_IMODE(self._sealed.st_mode))
            metadata_changed = (
                _signature(after) != _signature(before) or after_extra != before_extra
            )
            if metadata_changed:
                # A repaired mode or signature cannot establish that the
                # original bytes will stay unchanged for later readers.
                self._recheck_contents = True
            contents_changed = (
                self._recheck_contents and self._digest() != self._expected
            )
            if metadata_changed or contents_changed:
                raise SharedDatabaseWritten(
                    f"{who} changed the shared read-only database {self.path}: "
                    f"signature {_signature(before)} -> {_signature(after)}, "
                    f"files beside it {before_extra} -> {after_extra}, "
                    f"contents changed: {contents_changed}"
                )

    def finish(self):
        try:
            found = self._digest()
            after = _stat(self.path)
            extra = siblings(self.path)
        finally:
            os.fchmod(self._fd, 0o644)
        if not self._is_sealed(after) or found != self._expected or extra != []:
            raise SharedDatabaseWritten(
                f"the shared read-only database {self.path} changed during the "
                f"session: signature {_signature(self._sealed)} -> {_signature(after)}, "
                f"sha256 {self._expected} -> {found}, files beside it {extra}"
            )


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
        share = ReadOnlyShare(path, original)
        try:
            yield share
        finally:
            share.finish()

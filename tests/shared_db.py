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
import errno
import hashlib
import json
import os
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path
from typing import BinaryIO

import clone_copy
from shared_db_paths import watch_directories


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


def snapshot(source, dest, *, metadata=True, before_copy=None):
    """Copy the database to a new path as its readers see it.

    A separate process owns the read transaction and the copy. Closing a
    file descriptor in the caller therefore cannot release the copy's SQLite
    locks. The optional hook lets tests pause the copy after the lock is held.
    """
    _snapshot_identity(source, dest, metadata=metadata, before_copy=before_copy)
    return Path(dest)


def _snapshot_identity(source, dest, *, metadata=True, before_copy=None) -> tuple:
    args = [
        sys.executable,
        "-B",
        str(Path(__file__).resolve()),
        str(Path(source).resolve()),
        str(Path(dest).absolute()),
        str(int(metadata)),
        str(int(before_copy is not None)),
    ]
    with subprocess.Popen(
        args,
        stdin=subprocess.PIPE if before_copy is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as worker:
        first = ""
        if before_copy is not None:
            first = worker.stdout.readline()
            if first == "locked\n":
                first = ""
                before_copy()
                worker.stdin.write("copy\n")
                worker.stdin.flush()
        output, errors = worker.communicate()
        if worker.returncode:
            if first or output:
                name, message, code, code_name = json.loads(first + output)
                error = getattr(sqlite3, name)(message)
                if code is not None:
                    error.sqlite_errorcode = code
                    error.sqlite_errorname = code_name
                raise error
            raise RuntimeError(
                f"could not snapshot {source} to {dest}: {errors.strip()}"
            )
    return tuple(json.loads(output))


def _open_descriptors() -> set[int]:
    directory = "/dev/fd" if sys.platform == "darwin" else "/proc/self/fd"
    return {int(name) for name in os.listdir(directory) if name.isdecimal()}


def _descriptor_stat(fd):
    try:
        return os.fstat(fd)
    except OSError as error:
        # Listing /dev/fd can include the descriptor used for the listing.
        if error.errno == errno.EBADF:
            return None
        raise


def _is_same_open_file(fd, expected) -> bool:
    observed = _descriptor_stat(fd)
    return observed is not None and os.path.samestat(observed, expected)


def _snapshot_worker(source: Path, dest: Path, metadata: bool, paused: bool):
    try:
        original = source.open("rb")
    except FileNotFoundError as error:
        raise sqlite3.OperationalError(
            f"unable to open database file: {source}"
        ) from error

    with original:
        descriptors = {
            fd for fd in _open_descriptors() if _descriptor_stat(fd) is not None
        }
        uri = source.as_uri() + "?mode=rw"
        with contextlib.closing(
            sqlite3.connect(uri, uri=True, timeout=60, isolation_level=None)
        ) as conn:
            _copy_under_read_lock(conn, original, descriptors, dest, metadata, paused)


def _copy_under_read_lock(conn, original, descriptors, dest, metadata, paused):
    conn.execute("BEGIN")
    conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
    actual = os.fstat(original.fileno())
    if not any(
        _is_same_open_file(fd, actual) for fd in _open_descriptors() - descriptors
    ):
        raise sqlite3.OperationalError(
            "SQLite did not lock the file pinned for the snapshot"
        )
    wal = conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    if paused:
        print("locked", flush=True)
        if sys.stdin.readline() != "copy\n":
            raise SystemExit(0)
    if wal:
        # The locked base file alone misses committed WAL pages. The backup
        # reads the connection's snapshot and leaves a copy in rollback mode.
        dest.touch(exist_ok=False)
        with contextlib.closing(sqlite3.connect(dest)) as target:
            conn.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
    else:
        clone_copy.copy_from_file(original, dest, metadata=metadata)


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
        with contextlib.ExitStack() as watching:
            try:
                directories_changed = watching.enter_context(
                    watch_directories(self.path)
                )
            except OSError as error:
                raise SharedDatabaseWritten(
                    f"the shared read-only database {self.path} is unavailable to {who}"
                ) from error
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
                    mode_changed = os.fstat(self._fd).st_mode != self._sealed.st_mode
                    if mode_changed:
                        os.fchmod(self._fd, stat.S_IMODE(self._sealed.st_mode))
                path_changed = directories_changed()
                metadata_changed = (
                    mode_changed
                    or path_changed
                    or _signature(after) != _signature(before)
                    or after_extra != before_extra
                )
                if metadata_changed:
                    self._recheck_contents = True
                contents_changed = (
                    self._recheck_contents and self._digest() != self._expected
                )
                if metadata_changed or contents_changed:
                    raise SharedDatabaseWritten(
                        f"{who} changed the shared read-only database {self.path}: "
                        f"signature {_signature(before)} -> {_signature(after)}, "
                        f"files beside it {before_extra} -> {after_extra}, "
                        f"directory entries changed: {path_changed}, "
                        f"contents changed: {contents_changed}"
                    )

    def finish(self):
        found = self._digest()
        after = _stat(self.path)
        extra = siblings(self.path)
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
    path = Path(directory).resolve(strict=True) / Path(source).name
    copied = _snapshot_identity(source, path)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as original:
        fd = original.fileno()
        if _signature(os.fstat(fd)) != copied:
            raise SharedDatabaseWritten(
                f"the database share {path} was replaced during setup"
            )
        if prepare is not None:
            os.fchmod(fd, stat.S_IMODE(os.fstat(fd).st_mode) | stat.S_IWUSR)
            prepare(path)
        before_seal = os.fstat(fd)
        current = _stat(path)
        if current is None or not os.path.samestat(before_seal, current):
            raise SharedDatabaseWritten(
                f"the database share {path} was replaced during setup"
            )
        try:
            os.fchmod(fd, 0o444)
            share = ReadOnlyShare(path, original)
            if not share._is_sealed(_stat(path)):
                raise SharedDatabaseWritten(
                    f"the database share {path} was replaced during setup"
                )
            try:
                yield share
            finally:
                share.finish()
        finally:
            os.fchmod(fd, stat.S_IMODE(before_seal.st_mode))


if __name__ == "__main__":
    source, target, metadata, paused = sys.argv[1:]
    try:
        _snapshot_worker(Path(source), Path(target), metadata == "1", paused == "1")
        print(json.dumps(_signature(Path(target).lstat())))
    except sqlite3.Error as error:
        print(
            json.dumps(
                (
                    type(error).__name__,
                    str(error),
                    getattr(error, "sqlite_errorcode", None),
                    getattr(error, "sqlite_errorname", None),
                )
            )
        )
        raise SystemExit(1)

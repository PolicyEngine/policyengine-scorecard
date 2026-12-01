"""shutil's copy functions, made as APFS clones where the filesystem allows.

A test that needs its own writable copy of a large committed artifact (the
built database, a sealed replay namespace, the pipeline tree) used to get a
byte-for-byte copy in tmp_path. On APFS, clonefile(2) makes the same copy
by writing metadata only: the clone shares the source's blocks until either
file is written, and only the affected extents are copied. Small edits
to a 200 MB database can therefore allocate much less than a byte copy.

Each function here takes the arguments of its shutil namesake, returns what
it returns, and leaves a file with the same bytes, mode bits, file flags
and, for copy2, modification time. Where a clone is not possible (another
platform, such as CI's Linux runners; another volume; an existing
destination), it calls the shutil function itself.

On macOS a clone also keeps the source's extended attributes and creation
time. A copy2 clone keeps the source's access time at the moment of cloning.
shutil reads the file first, which may update that time before it is copied.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import stat
import sys
from pathlib import Path
from uuid import uuid4

__all__ = ["clone", "copy", "copy2", "copyfile", "copytree"]

_clonefile = None
_fclonefileat = None
if sys.platform == "darwin":
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        _clonefile = libc.clonefile
    except (OSError, AttributeError):  # pragma: no cover - macOS before 10.12
        _clonefile = None
    else:
        _clonefile.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32)
        _clonefile.restype = ctypes.c_int

    try:
        _fclonefileat = libc.fclonefileat
    except AttributeError:  # pragma: no cover - macOS before 10.12
        pass
    else:
        _fclonefileat.argtypes = (
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint32,
        )
        _fclonefileat.restype = ctypes.c_int


# clonefile(2) flag: give the clone the caller's ownership, as a copy has.
_CLONE_NOOWNERCOPY = 0x0002


def clone(src, dst) -> bool:
    """Clone the regular file at ``src`` (symlinks followed) to the new path
    ``dst``. Return False, having written nothing, when it cannot: then the
    caller copies the bytes instead."""
    if _clonefile is None:
        return False
    if not os.path.isfile(src) or os.path.lexists(dst):
        # A directory, a missing file or a special file is shutil's to
        # refuse; clonefile(2) never replaces an existing path, shutil does.
        return False
    return _clonefile(os.fsencode(src), os.fsencode(dst), _CLONE_NOOWNERCOPY) == 0


def _new_file_mode(dst) -> int:
    """Let the filesystem apply the process umask to a new file."""
    probe = Path(os.fsdecode(dst)).with_name(f".clone-mode-{uuid4().hex}")
    fd = os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    try:
        return stat.S_IMODE(os.fstat(fd).st_mode)
    finally:
        os.close(fd)
        probe.unlink()


def _clear_flags(path) -> int:
    """Clear a clone's file flags and return them. A file that shutil
    creates starts with none, and an immutable flag carried over from the
    source would refuse the chmod and utime that follow."""
    flags = os.stat(path).st_flags
    if flags:
        os.chflags(path, 0)
    return flags


def _into(src, dst):
    """shutil.copy and copy2 copy *into* a destination directory."""
    if os.path.isdir(dst):
        return os.path.join(dst, os.path.basename(src))
    return dst


def copyfile(src, dst, *, follow_symlinks=True):
    """shutil.copyfile: the bytes, a new file's mode and the current time."""
    if follow_symlinks and clone(src, dst):
        _clear_flags(dst)
        os.chmod(dst, _new_file_mode(dst))
        os.utime(dst)
        return dst
    return shutil.copyfile(src, dst, follow_symlinks=follow_symlinks)


def copy(src, dst, *, follow_symlinks=True):
    """shutil.copy: the bytes and the mode bits, with the current time."""
    target = _into(src, dst)
    if follow_symlinks and clone(src, target):
        _clear_flags(target)
        # clonefile(2) drops setuid and setgid; shutil.copymode keeps them.
        os.chmod(target, stat.S_IMODE(os.stat(src).st_mode))
        os.utime(target)
        return target
    return shutil.copy(src, dst, follow_symlinks=follow_symlinks)


def copy2(src, dst, *, follow_symlinks=True):
    """shutil.copy2: the bytes, the mode bits, the file flags and the access
    and modification times. A clone carries the source's flags and times as
    they were at the moment of the clone."""
    target = _into(src, dst)
    if follow_symlinks and clone(src, target):
        mode = stat.S_IMODE(os.stat(src).st_mode)
        if stat.S_IMODE(os.stat(target).st_mode) != mode:
            # Put back the setuid or setgid bit clonefile(2) dropped. chmod
            # and chflags change no access or modification time.
            flags = _clear_flags(target)
            os.chmod(target, mode)
            if flags:
                os.chflags(target, flags)
        return target
    return shutil.copy2(src, dst, follow_symlinks=follow_symlinks)


def copy_from_file(source, dest: Path, *, metadata: bool) -> None:
    """Copy a pinned file without opening or closing another source descriptor."""
    fd = source.fileno()
    cloned = False
    if _fclonefileat is not None:
        parent = os.open(dest.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            cloned = (
                _fclonefileat(fd, parent, os.fsencode(dest.name), _CLONE_NOOWNERCOPY)
                == 0
            )
        finally:
            os.close(parent)

    source_stat = os.fstat(fd)
    mode = stat.S_IMODE(source_stat.st_mode)
    if cloned:
        if not metadata or stat.S_IMODE(dest.stat().st_mode) != mode:
            flags = _clear_flags(dest)
            dest.chmod(mode)
            if not metadata:
                os.utime(dest)
            elif flags:
                os.chflags(dest, flags)
        return

    with dest.open("xb") as target:
        shutil.copyfileobj(source, target, length=1 << 20)
    if metadata and sys.platform == "linux":
        # copystat uses the descriptor alias for metadata calls, without
        # opening another descriptor for the source.
        shutil.copystat(f"/proc/self/fd/{fd}", dest)
    else:
        dest.chmod(mode)
        if metadata:
            os.utime(dest, ns=(source_stat.st_atime_ns, source_stat.st_mtime_ns))
            if hasattr(source_stat, "st_flags"):
                os.chflags(dest, source_stat.st_flags)


def copytree(
    src,
    dst,
    symlinks=False,
    ignore=None,
    copy_function=copy2,
    ignore_dangling_symlinks=False,
    dirs_exist_ok=False,
):
    """shutil.copytree with copy2 above as the default file copier."""
    return shutil.copytree(
        src,
        dst,
        symlinks,
        ignore,
        copy_function,
        ignore_dangling_symlinks,
        dirs_exist_ok,
    )

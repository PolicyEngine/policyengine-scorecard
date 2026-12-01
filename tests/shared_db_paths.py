"""Watch the names readers use to reach a shared test database."""

from __future__ import annotations

import contextlib
import ctypes
import os
import select
import sys


@contextlib.contextmanager
def watch_directories(path):
    """Report directory-entry changes beside path and moves of its ancestors."""
    if sys.platform == "linux":
        with _inotify(path) as changed:
            yield changed
    else:
        with _kqueue(path) as changed:
            yield changed


@contextlib.contextmanager
def _inotify(path):
    libc = ctypes.CDLL(None, use_errno=True)
    init = libc.inotify_init1
    init.argtypes = (ctypes.c_int,)
    add = libc.inotify_add_watch
    add.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32)
    fd = init(os.O_CLOEXEC | os.O_NONBLOCK)
    if fd < 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    try:
        # IN_ONLYDIR, IN_DONT_FOLLOW, IN_DELETE_SELF, IN_MOVE_SELF.
        ancestor = 0x01000000 | 0x02000000 | 0x400 | 0x800
        # IN_MOVED_FROM, IN_MOVED_TO, IN_CREATE, IN_DELETE.
        entries = 0x40 | 0x80 | 0x100 | 0x200
        for directory in reversed(path.parents):
            mask = ancestor | (entries if directory == path.parent else 0)
            if add(fd, os.fsencode(directory), mask) < 0:
                error = ctypes.get_errno()
                raise OSError(error, os.strerror(error), directory)

        def changed():
            try:
                return bool(os.read(fd, 4096))
            except BlockingIOError:
                return False

        yield changed
    finally:
        os.close(fd)


@contextlib.contextmanager
def _kqueue(path):
    with contextlib.ExitStack() as opened:
        queue = select.kqueue()
        opened.callback(queue.close)
        events = []
        for directory in reversed(path.parents):
            flags = getattr(os, "O_EVTONLY", os.O_RDONLY)
            fd = os.open(directory, flags | os.O_DIRECTORY | os.O_NOFOLLOW)
            opened.callback(os.close, fd)
            mask = select.KQ_NOTE_RENAME | select.KQ_NOTE_DELETE | select.KQ_NOTE_REVOKE
            if directory == path.parent:
                mask |= select.KQ_NOTE_WRITE
            events.append(
                select.kevent(
                    fd,
                    filter=select.KQ_FILTER_VNODE,
                    flags=select.KQ_EV_ADD,
                    fflags=mask,
                )
            )
        queue.control(events, 0, 0)
        yield lambda: bool(queue.control(None, 1, 0))

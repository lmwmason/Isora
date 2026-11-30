"""One-shot shared-memory hand-off (POSIX only; stdlib only).

Ownership rule: the *sender* creates a segment, copies the data in and closes its handle
without unlinking; the *receiver* attaches, copies the data out (one copy) and unlinks.
This is a single extra copy through shared memory instead of a pipe, **not** zero-copy.
If a message is never delivered the sender's owner must call :func:`discard`.

Windows frees a segment when the last handle closes, so the sender cannot hand it over
safely; :func:`supported` is false there and callers fall back to copying through the pipe.
"""

from __future__ import annotations

import sys

__all__ = ["consume", "create", "discard", "supported"]


def supported() -> bool:
    """Whether the hand-off protocol is available on this platform."""
    if sys.platform == "win32":
        return False
    try:
        from multiprocessing import shared_memory  # noqa: F401
    except ImportError:
        return False
    return True


def _open(**kwargs: object) -> object:
    from multiprocessing import shared_memory

    if sys.version_info >= (3, 13):
        return shared_memory.SharedMemory(track=False, **kwargs)  # type: ignore[arg-type]
    shm = shared_memory.SharedMemory(**kwargs)  # type: ignore[arg-type]
    try:
        from multiprocessing import resource_tracker

        resource_tracker.unregister(shm._name, "shared_memory")  # type: ignore[attr-defined]
    except Exception:  # noqa: S110 - tracker internals differ across versions
        pass
    return shm


def _unlink(shm: object) -> None:
    if sys.version_info >= (3, 13):
        shm.unlink()  # type: ignore[attr-defined]
        return
    import _posixshmem  # type: ignore[import-not-found]

    _posixshmem.shm_unlink(shm._name)  # type: ignore[attr-defined]


def create(data: memoryview | bytes) -> str:
    """Copy ``data`` into a new segment and return its name (handle closed, segment kept)."""
    view = memoryview(data).cast("B")
    shm = _open(create=True, size=max(1, len(view)))
    try:
        shm.buf[: len(view)] = view  # type: ignore[attr-defined]
    finally:
        shm.close()  # type: ignore[attr-defined]
    return str(shm.name)  # type: ignore[attr-defined]


def consume(name: str, nbytes: int) -> bytes:
    """Copy ``nbytes`` out of segment ``name``, then close and unlink it."""
    shm = _open(name=name)
    try:
        return bytes(shm.buf[:nbytes])  # type: ignore[attr-defined]
    finally:
        shm.close()  # type: ignore[attr-defined]
        _unlink(shm)


def discard(name: str) -> None:
    """Unlink segment ``name`` if it still exists (idempotent)."""
    try:
        shm = _open(name=name)
    except (FileNotFoundError, OSError):
        return
    try:
        shm.close()  # type: ignore[attr-defined]
        _unlink(shm)
    except OSError:
        pass

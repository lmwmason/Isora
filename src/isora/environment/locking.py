"""Cross-process file lock released automatically when the holder dies."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from types import TracebackType

from ..exceptions import EnvironmentCreationError

__all__ = ["FileLock"]


class FileLock:
    """Exclusive advisory lock on ``path`` (``fcntl`` on POSIX, ``msvcrt`` on Windows).

    The operating system drops the lock if the process crashes, so there are no stale locks.
    """

    def __init__(self, path: Path, timeout: float = 900.0) -> None:
        self.path = path
        self.timeout = timeout
        self._fd: int | None = None

    def _try(self, fd: int) -> bool:
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def __enter__(self) -> FileLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        deadline = time.monotonic() + self.timeout
        while not self._try(fd):
            if time.monotonic() > deadline:
                os.close(fd)
                raise EnvironmentCreationError(f"timed out waiting for lock {self.path}")
            time.sleep(0.1)
        self._fd = fd
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._fd is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt

                os.lseek(self._fd, 0, os.SEEK_SET)
                msvcrt.locking(self._fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fd, fcntl.LOCK_UN)
        finally:
            os.close(self._fd)
            self._fd = None

"""Host side of a persistent worker process."""

from __future__ import annotations

import atexit
import collections
import contextlib
import itertools
import os
import subprocess
import sys
import threading
import weakref
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any

from ..exceptions import (
    RemoteError,
    RemoteTraceback,
    SerializationError,
    WorkerCrashed,
    WorkerStartError,
    WorkerTimeout,
)
from ..transport.codec import Codec, read_frame, write_frame
from ..transport.codec import SerializationError as _CodecError

__all__ = ["Worker"]

_LIVE: weakref.WeakSet[Worker] = weakref.WeakSet()
_CHILD = Path(__file__).with_name("child.py")
_PKG_DIR = str(Path(__file__).resolve().parents[1])


@atexit.register
def _close_all() -> None:  # pragma: no cover - interpreter shutdown
    for w in list(_LIVE):
        w.close(grace=1.0)


class Worker:
    """A long-lived Python process inside an isolated environment.

    Requests may be issued from several host threads; the worker executes them one at a
    time. Remote objects are referenced by handles (see :class:`isora.proxy.RemoteObject`).

    Args:
        python: Interpreter of the target environment.
        name: Label used in error messages.
        start_timeout: Seconds allowed for the handshake.
        forward_output: Copy the worker's stdout/stderr to the host's stderr.
        shm_threshold: Arrays at least this large use shared memory (``None`` = never, the
            default: no measured advantage over the pipe).
    """

    def __init__(
        self,
        python: str | os.PathLike[str],
        name: str = "worker",
        *,
        start_timeout: float = 60.0,
        forward_output: bool = True,
        shm_threshold: int | None = None,
    ) -> None:
        self.python = str(python)
        self.name = name
        self.start_timeout = start_timeout
        self.forward_output = forward_output
        self.codec = Codec(wrap=self._wrap, unwrap=self._unwrap, shm_threshold=shm_threshold)
        self._proc: subprocess.Popen[bytes] | None = None
        self._pending: dict[int, Future[Any]] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._release: collections.deque[int] = collections.deque()
        self._stderr: collections.deque[str] = collections.deque(maxlen=200)
        self._threads: list[threading.Thread] = []
        self._dead: BaseException | None = None
        self.info: dict[str, Any] = {}

    # -- lifecycle -----------------------------------------------------------------
    def start(self) -> Worker:
        """Spawn the process and wait for its handshake."""
        if self._proc is not None:
            return self
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
        env["PYTHONUNBUFFERED"] = "1"
        try:
            self._proc = subprocess.Popen(
                [self.python, "-I", "-X", "utf8", str(_CHILD), _PKG_DIR],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
            )  # fmt: skip
        except OSError as exc:
            raise WorkerStartError(f"cannot start {self.python}: {exc}") from exc
        ready: Future[Any] = Future()
        self._pending[0] = ready
        for target in (self._read_loop, self._err_loop):
            t = threading.Thread(target=target, name=f"isora-{self.name}", daemon=True)
            t.start()
            self._threads.append(t)
        try:
            self.info = ready.result(self.start_timeout)
        except FutureTimeout:
            self.kill()
            raise WorkerStartError(
                f"{self.name} did not start within {self.start_timeout}s"
            ) from None
        except WorkerCrashed as exc:
            raise WorkerStartError(
                f"{self.name} exited during startup: {exc.stderr_tail or exc}"
            ) from exc
        _LIVE.add(self)
        return self

    @property
    def alive(self) -> bool:
        """Whether the process is running and the channel is open."""
        return self._proc is not None and self._proc.poll() is None and self._dead is None

    @property
    def pid(self) -> int | None:
        """Process id once started."""
        return self._proc.pid if self._proc else None

    def stderr_tail(self) -> str:
        """The most recent output lines of the worker."""
        return "".join(self._stderr)

    def close(self, grace: float = 5.0) -> None:
        """Ask the worker to exit, then terminate/kill it; release shared memory."""
        proc = self._proc
        if proc is None:
            return
        if self.alive:
            try:  # noqa: SIM105
                self.request("shutdown", timeout=grace)
            except Exception:  # noqa: S110
                pass
        try:
            proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            self.kill()
        self._finish()

    def kill(self) -> None:
        """Terminate immediately (used after timeouts)."""
        proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        self._finish()

    def _finish(self) -> None:
        proc = self._proc
        if proc is not None:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    if stream:
                        stream.close()
                except OSError:
                    pass
        self.codec.release_segments()
        _LIVE.discard(self)

    def __enter__(self) -> Worker:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- plumbing ------------------------------------------------------------------
    def _read_loop(self) -> None:
        proc = self._proc
        assert proc is not None and proc.stdout is not None
        try:
            while True:
                frame = read_frame(proc.stdout)
                if frame is None:
                    break
                try:
                    msg = self.codec.decode(*frame)
                except Exception as exc:
                    self._fail_all(WorkerCrashed(f"undecodable message from {self.name}: {exc}"))
                    return
                fut = self._pending.pop(msg.get("id"), None)
                if fut is not None and not fut.done():
                    if msg.get("ok"):
                        fut.set_result(msg.get("value"))
                    else:
                        fut.set_exception(_rebuild(msg["error"]))
        except (EOFError, OSError, _CodecError):
            pass
        rc = None
        with contextlib.suppress(subprocess.TimeoutExpired):
            rc = proc.wait(timeout=2)
        self._fail_all(
            WorkerCrashed(
                f"{self.name} terminated unexpectedly (exit code {rc})", rc, self.stderr_tail()
            )
        )

    def _err_loop(self) -> None:
        proc = self._proc
        assert proc is not None and proc.stderr is not None
        for raw in iter(proc.stderr.readline, b""):
            line = raw.decode("utf-8", "replace")
            self._stderr.append(line)
            if self.forward_output:
                sys.stderr.write(f"[{self.name}] {line}")

    def _fail_all(self, exc: BaseException) -> None:
        with self._lock:
            self._dead = self._dead or exc
            pending, self._pending = self._pending, {}
        for fut in pending.values():
            if not fut.done():
                fut.set_exception(exc)

    def _wrap(self, obj: Any) -> tuple[int, str]:
        from ..proxy.remote import RemoteObject

        if isinstance(obj, RemoteObject) and obj._isora_worker is self:
            return obj._isora_id, obj._isora_type
        if isinstance(obj, RemoteObject):
            raise SerializationError(
                "a remote object belongs to a different worker and cannot be passed here"
            )
        raise _CodecError(
            f"cannot transport {type(obj).__module__}.{type(obj).__qualname__} by value; "
            "only None/bool/int/float/str/bytes/list/tuple/dict (and numpy arrays) are supported, "
            "or pass a remote object from this worker"
        )

    def _unwrap(self, hid: int, type_name: str) -> Any:
        from ..proxy.remote import RemoteObject

        return RemoteObject(self, hid, type_name)

    def queue_release(self, hid: int) -> None:
        """Schedule a remote object for release with the next request."""
        self._release.append(hid)  # lock-free: __del__ may run inside a locked section

    # -- requests ------------------------------------------------------------------
    def request(self, op: str, timeout: float | None = None, **fields: Any) -> Any:
        """Send one request and wait for its result.

        Raises:
            WorkerTimeout: ``timeout`` elapsed; the worker was terminated (a running call
                cannot be interrupted safely).
            WorkerCrashed: the process died.
            SerializationError: an argument cannot cross the process boundary.
            Exception: the worker-side exception, recreated when it is a builtin one,
                otherwise :class:`~isora.exceptions.RemoteError`.
        """
        if self._proc is None:
            self.start()
        if self._dead is not None:
            raise self._dead
        rid = next(self._ids)
        fut: Future[Any] = Future()
        with self._lock:
            if self._dead is not None:
                raise self._dead
            self._pending[rid] = fut
        release = _drain(self._release)
        msg = {"id": rid, "op": op, **fields}
        if release:
            msg["release"] = release
        try:
            header, bufs = self.codec.encode(msg)
        except _CodecError as exc:
            self._pending.pop(rid, None)
            self._release.extendleft(reversed(release))
            raise SerializationError(str(exc)) from None
        try:
            with self._write_lock:
                assert self._proc is not None and self._proc.stdin is not None
                write_frame(self._proc.stdin, header, bufs)
        except (OSError, ValueError):
            self._pending.pop(rid, None)
            rc = self._proc.poll() if self._proc else None
            raise WorkerCrashed(
                f"{self.name} is not accepting requests (exit code {rc})", rc, self.stderr_tail()
            ) from None
        try:
            return fut.result(timeout)
        except FutureTimeout:
            self.kill()
            timeout_error = WorkerTimeout(
                f"{self.name}: {op} exceeded {timeout}s; worker terminated"
            )
            self._fail_all(timeout_error)
            raise timeout_error from None


def _drain(q: collections.deque[int]) -> list[int]:
    out = []
    while True:
        try:
            out.append(q.popleft())
        except IndexError:
            return out


def _rebuild(err: dict[str, Any]) -> BaseException:
    import builtins

    cls = getattr(builtins, err["type"], None) if err["module"] == "builtins" else None
    cause = RemoteTraceback(err["traceback"])
    if isinstance(cls, type) and issubclass(cls, Exception):
        try:
            exc = cls(*err.get("args", [])) if err.get("args") else cls(err["message"])
            exc.__cause__ = cause
            return exc
        except Exception:  # noqa: S110
            pass
    e = RemoteError(f"{err['module']}.{err['type']}", err["message"], err["traceback"])
    e.__cause__ = cause
    return e

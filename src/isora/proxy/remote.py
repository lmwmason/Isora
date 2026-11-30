"""Proxies for objects living in a worker process.

A :class:`RemoteObject` is a *handle*: attribute reads, calls and a small set of operators
are forwarded to the worker. Results that are value types (None, bool, int, float, str,
bytes, list, tuple, dict, numpy arrays) are copied; anything else comes back as another
handle. Handles are released when garbage-collected, or explicitly with :func:`release`.
There is no claim of transparency for arbitrary Python objects: only the operations
implemented below are forwarded, ``isinstance`` checks see :class:`RemoteObject`, and
callbacks from the worker into the host are not supported.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..runtime.worker import Worker

__all__ = ["RemoteObject", "release"]


class RemoteObject:
    """A handle to an object inside a :class:`~isora.runtime.worker.Worker`."""

    __slots__ = ("__weakref__", "_isora_id", "_isora_type", "_isora_worker")

    def __init__(self, worker: Worker, hid: int, type_name: str) -> None:
        object.__setattr__(self, "_isora_worker", worker)
        object.__setattr__(self, "_isora_id", hid)
        object.__setattr__(self, "_isora_type", type_name)

    def _call(self, op: str, **fields: Any) -> Any:
        return self._isora_worker.request(op, **fields)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_isora_"):
            raise AttributeError(name)
        return self._call("getattr", obj=self, name=name)

    def __setattr__(self, name: str, value: Any) -> None:
        self._call("setattr", obj=self, name=name, value=value)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self._call("call", obj=self, args=args, kwargs=kwargs)

    def _apply(self, fn: str, *args: Any) -> Any:
        return self._call("apply", fn=fn, args=(self, *args))

    def __repr__(self) -> str:
        try:
            return f"<remote {self._isora_type}: {self._apply('repr')}>"
        except Exception:
            return f"<remote {self._isora_type} (worker unavailable)>"

    def __dir__(self) -> list[str]:
        return list(self._apply("dir"))

    def __iter__(self) -> Iterator[Any]:
        it = self._apply("iter")
        while True:
            try:
                yield it._apply("next")
            except StopIteration:
                return

    def __len__(self) -> int:
        return int(self._apply("len"))

    def __getitem__(self, key: Any) -> Any:
        return self._apply("getitem", key)

    def __setitem__(self, key: Any, value: Any) -> None:
        self._apply("setitem", key, value)

    def __contains__(self, key: Any) -> bool:
        return bool(self._apply("contains", key))

    def __enter__(self) -> Any:
        return self._apply("enter")

    def __exit__(self, *exc: Any) -> bool:
        return bool(self._apply("exit", *(None if e is None else str(e) for e in exc)))

    def __del__(self) -> None:
        try:  # noqa: SIM105
            self._isora_worker.queue_release(self._isora_id)
        except Exception:  # noqa: S110
            pass


def release(obj: RemoteObject) -> None:
    """Release a handle now (idempotent per handle object)."""
    worker, hid = obj._isora_worker, obj._isora_id
    object.__setattr__(obj, "_isora_id", -1)
    if hid >= 0:
        worker.queue_release(hid)

"""Safe structured transport: tagged JSON header + out-of-band binary buffers.

No pickle and no arbitrary object reconstruction. Supported by value: ``None``, ``bool``,
``int``, ``float``, ``str``, ``bytes``, ``list``, ``tuple``, ``dict`` (any hashable
supported keys) and, when NumPy is importable on both sides, ndarrays of bool/int/uint/
float/complex dtype. Everything else must be a *remote handle* (see ``wrap``/``unwrap``);
without a ``wrap`` hook it is rejected. Exact types only: subclasses of ``dict``/``list``
etc. are not copied by value.

Frame layout: ``!II`` header_length, buffer_count; header (UTF-8 JSON); then per buffer
``!Q`` length + bytes. Limits guard against corrupt or hostile peers.

This module is stdlib-only because workers load it without the rest of Isora.
"""

from __future__ import annotations

import json
import struct
import sys
from collections.abc import Callable
from typing import IO, Any

from ..memory import shm

__all__ = ["Codec", "SerializationError", "read_frame", "write_frame"]

MAX_HEADER = 256 * 1024 * 1024
MAX_BUFFER = 16 * 1024 * 1024 * 1024
MAX_BUFFERS = 1_000_000
_ND_KINDS = "biufc"


class SerializationError(Exception):
    """A value cannot cross the process boundary (stdlib-only twin of the host exception)."""


def write_frame(stream: IO[bytes], header: bytes, buffers: list[Any]) -> None:
    """Write one frame and flush."""
    stream.write(struct.pack("!II", len(header), len(buffers)))
    stream.write(header)
    for b in buffers:
        mv = memoryview(b).cast("B")
        stream.write(struct.pack("!Q", len(mv)))
        stream.write(mv)
    stream.flush()


def _read_exact(stream: IO[bytes], n: int) -> bytes:
    chunks, got = [], 0
    while got < n:
        chunk = stream.read(min(n - got, 1 << 20))
        if not chunk:
            raise EOFError("stream closed mid-frame")
        chunks.append(chunk)
        got += len(chunk)
    return b"".join(chunks)


def read_frame(stream: IO[bytes]) -> tuple[bytes, list[bytes]] | None:
    """Read one frame; ``None`` on clean EOF before any byte."""
    first = stream.read(8)
    if not first:
        return None
    if len(first) < 8:
        first += _read_exact(stream, 8 - len(first))
    hlen, nbuf = struct.unpack("!II", first)
    if hlen > MAX_HEADER or nbuf > MAX_BUFFERS:
        raise SerializationError("frame exceeds size limits")
    header = _read_exact(stream, hlen)
    buffers = []
    for _ in range(nbuf):
        (blen,) = struct.unpack("!Q", _read_exact(stream, 8))
        if blen > MAX_BUFFER:
            raise SerializationError("buffer exceeds size limit")
        buffers.append(_read_exact(stream, blen))
    return header, buffers


def _numpy() -> Any:
    return sys.modules.get("numpy")


class Codec:
    """Encode/decode values.

    Args:
        wrap: ``obj -> (handle_id, type_name)`` for objects that are not value types, or raise.
        unwrap: ``(handle_id, type_name) -> object`` to materialize a received handle.
        shm_threshold: Arrays at least this many bytes use shared memory when available
            (``None`` disables it).
    """

    def __init__(
        self,
        wrap: Callable[[Any], tuple[int, str]] | None = None,
        unwrap: Callable[[int, str], Any] | None = None,
        shm_threshold: int | None = 1 << 20,
    ) -> None:
        self.wrap = wrap
        self.unwrap = unwrap
        self.shm_threshold = shm_threshold if shm.supported() else None
        self.segments: set[str] = set()

    def encode(self, obj: Any) -> tuple[bytes, list[Any]]:
        """Return ``(header, buffers)``."""
        buffers: list[Any] = []
        created: list[str] = []
        try:
            tree = self._enc(obj, buffers, created, 0)
        except BaseException:
            for name in created:
                shm.discard(name)
            raise
        self.segments.update(created)
        return json.dumps(tree, separators=(",", ":")).encode("utf-8"), buffers

    def decode(self, header: bytes, buffers: list[bytes]) -> Any:
        """Inverse of :meth:`encode`."""
        return self._dec(json.loads(header), buffers, 0)

    def release_segments(self) -> None:
        """Unlink every shared-memory segment this codec created and may not have delivered."""
        for name in self.segments:
            shm.discard(name)
        self.segments.clear()

    def _enc(self, v: Any, bufs: list[Any], created: list[str], depth: int) -> Any:
        if depth > 200:
            raise SerializationError("structure nested too deeply")
        t = type(v)
        if v is None or t is bool or t is int or t is str:
            return v
        if t is float:
            return v
        if t is bytes:
            bufs.append(v)
            return {"$b": len(bufs) - 1}
        if t is list:
            return [self._enc(x, bufs, created, depth + 1) for x in v]
        if t is tuple:
            return {"$t": [self._enc(x, bufs, created, depth + 1) for x in v]}
        if t is dict:
            if all(type(k) is str and not k.startswith("$") for k in v):
                return {k: self._enc(x, bufs, created, depth + 1) for k, x in v.items()}
            return {
                "$d": [
                    [self._enc(k, bufs, created, depth + 1), self._enc(x, bufs, created, depth + 1)]
                    for k, x in v.items()
                ]
            }
        np = _numpy()
        if np is not None and isinstance(v, np.ndarray):
            return self._enc_array(np, v, bufs, created)
        if np is not None and isinstance(v, np.generic) and v.dtype.kind in "biuf":
            return self._enc(v.item(), bufs, created, depth)
        if self.wrap is not None:
            hid, tname = self.wrap(v)
            return {"$r": hid, "ty": tname}
        raise SerializationError(
            f"cannot transport {t.__module__}.{t.__qualname__} by value; "
            "only None/bool/int/float/str/bytes/list/tuple/dict (and numpy arrays) are supported"
        )

    def _enc_array(self, np: Any, a: Any, bufs: list[Any], created: list[str]) -> Any:
        if a.dtype.kind not in _ND_KINDS or a.dtype.hasobject:
            raise SerializationError(f"numpy dtype {a.dtype} is not supported")
        a = np.ascontiguousarray(a)
        meta = {"dtype": a.dtype.str, "shape": list(a.shape)}
        if self.shm_threshold is not None and a.nbytes >= self.shm_threshold:
            name = shm.create(memoryview(a).cast("B"))
            created.append(name)
            return {"$nds": {**meta, "name": name, "nbytes": int(a.nbytes)}}
        bufs.append(memoryview(a).cast("B") if a.nbytes else b"")
        return {"$nd": {**meta, "buf": len(bufs) - 1}}

    def _dec(self, v: Any, bufs: list[bytes], depth: int) -> Any:
        if depth > 200:
            raise SerializationError("structure nested too deeply")
        if isinstance(v, list):
            return [self._dec(x, bufs, depth + 1) for x in v]
        if not isinstance(v, dict):
            return v
        if "$b" in v:
            return bufs[v["$b"]]
        if "$t" in v:
            return tuple(self._dec(x, bufs, depth + 1) for x in v["$t"])
        if "$d" in v:
            return {
                self._dec(k, bufs, depth + 1): self._dec(x, bufs, depth + 1) for k, x in v["$d"]
            }
        if "$r" in v:
            if self.unwrap is None:
                raise SerializationError(
                    "received a remote handle but no handle table is available"
                )
            return self.unwrap(int(v["$r"]), str(v.get("ty", "")))
        if "$nd" in v or "$nds" in v:
            return self._dec_array(v, bufs)
        return {k: self._dec(x, bufs, depth + 1) for k, x in v.items()}

    def _dec_array(self, v: dict[str, Any], bufs: list[bytes]) -> Any:
        try:
            import numpy as np
        except ImportError as exc:
            raise SerializationError(
                "received a numpy array but numpy is not installed here"
            ) from exc
        meta = v.get("$nd") or v["$nds"]
        dtype = np.dtype(meta["dtype"])
        if dtype.kind not in _ND_KINDS or dtype.hasobject:
            raise SerializationError(f"numpy dtype {dtype} is not supported")
        raw = shm.consume(meta["name"], meta["nbytes"]) if "$nds" in v else bufs[meta["buf"]]
        shape = tuple(int(x) for x in meta["shape"])
        return np.frombuffer(raw, dtype=dtype).reshape(shape).copy()

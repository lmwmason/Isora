"""Worker process entry point. Runs inside an isolated environment; stdlib only.

Started as ``python -I child.py <isora_package_dir>``. It loads Isora's transport codec
from the given directory *without* importing ``isora/__init__.py`` (which needs
``packaging``), then serves requests over stdin/stdout frames until EOF or ``shutdown``.

fd 0/1 are the protocol pipes; user ``print`` output is redirected to stderr so it can
never corrupt a frame. This is process isolation for dependency separation, not a sandbox.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
import traceback
import types
from collections.abc import Callable
from typing import Any

APPLY: dict[str, Callable[..., Any]] = {
    "iter": iter,
    "next": next,
    "len": len,
    "repr": repr,
    "str": str,
    "bool": bool,
    "dir": lambda o: sorted(dir(o)),
    "getitem": lambda o, k: o[k],
    "setitem": lambda o, k, v: o.__setitem__(k, v),
    "delitem": lambda o, k: o.__delitem__(k),
    "contains": lambda o, k: k in o,
    "enter": lambda o: type(o).__enter__(o),
    "exit": lambda o, *a: type(o).__exit__(o, *a),
}


def import_names(distribution: str) -> list[str]:
    """Top-level import names provided by an installed distribution."""
    from importlib import metadata

    dist = metadata.distribution(distribution)
    top = dist.read_text("top_level.txt")
    if top:
        return sorted(line.strip() for line in top.splitlines() if line.strip())
    names: set[str] = set()
    for f in dist.files or ():
        first = f.parts[0]
        if first.endswith((".dist-info", ".egg-info", ".data")) or first == "__pycache__":
            continue
        if len(f.parts) == 1:
            if first.endswith(".py"):
                names.add(first[:-3])
        elif first.isidentifier():
            names.add(first)
    return sorted(names)


def _load_codec(pkg_dir: str) -> Any:
    stub = {}
    for name, sub in (("isora", ""), ("isora.transport", "transport"), ("isora.memory", "memory")):
        mod = types.ModuleType(name)
        mod.__path__ = [os.path.join(pkg_dir, sub) if sub else pkg_dir]
        sys.modules[name] = mod
        stub[name] = mod
    codec = importlib.import_module("isora.transport.codec")
    for name in list(sys.modules):
        if name == "isora" or name.startswith("isora."):
            del sys.modules[name]
    return codec


class Registry:
    """Objects handed to the host, by id, with reference counts."""

    def __init__(self) -> None:
        self.objs: dict[int, list[Any]] = {}
        self.by_obj: dict[int, int] = {}
        self.next_id = 1

    def wrap(self, obj: Any) -> tuple[int, str]:
        key = id(obj)
        hid = self.by_obj.get(key)
        if hid is not None and hid in self.objs and self.objs[hid][0] is obj:
            self.objs[hid][1] += 1
        else:
            hid = self.next_id
            self.next_id += 1
            self.objs[hid] = [obj, 1]
            self.by_obj[key] = hid
        t = type(obj)
        return hid, f"{t.__module__}.{t.__qualname__}"

    def get(self, hid: int) -> Any:
        try:
            return self.objs[hid][0]
        except KeyError:
            raise ReferenceError(f"unknown or released remote object {hid}") from None

    def release(self, hid: int) -> None:
        ent = self.objs.get(hid)
        if ent is None:
            return
        ent[1] -= 1
        if ent[1] <= 0:
            self.by_obj.pop(id(ent[0]), None)
            del self.objs[hid]


def serve() -> int:
    pkg_dir = sys.argv[1]
    codec_mod = _load_codec(pkg_dir)
    proto_in = os.fdopen(os.dup(0), "rb", buffering=0)
    proto_out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    devnull = os.open(os.devnull, os.O_RDONLY)
    os.dup2(devnull, 0)
    sys.stdout = sys.stderr
    reg = Registry()
    box: dict[str, Any] = {}
    codec = codec_mod.Codec(wrap=reg.wrap, unwrap=lambda hid, _t: reg.get(hid))
    box["codec"] = codec

    def reply(msg: dict[str, Any]) -> None:
        header, bufs = codec.encode(msg)
        codec_mod.write_frame(proto_out, header, bufs)

    def exc_payload(exc: BaseException) -> dict[str, Any]:
        args: list[Any] = []
        for a in exc.args:
            try:
                plain = codec_mod.Codec(wrap=None, shm_threshold=None)
                plain.encode(a)
                args.append(a)
            except Exception:
                args.append(str(a))
        return {
            "type": type(exc).__name__,
            "module": type(exc).__module__,
            "message": str(exc),
            "args": args,
            "traceback": "".join(traceback.format_exception(exc)),
        }

    reply({"id": 0, "ok": True, "value": {"python": sys.version.split()[0], "pid": os.getpid()}})
    while True:
        try:
            frame = codec_mod.read_frame(proto_in)
        except (EOFError, OSError):
            return 0
        if frame is None:
            return 0
        try:
            msg = codec.decode(*frame)
        except Exception as exc:
            try:
                rid = json.loads(frame[0]).get("id", -1)
            except Exception:
                rid = -1
            reply({"id": rid, "ok": False, "error": exc_payload(exc)})
            continue
        for hid in msg.get("release", ()):
            reg.release(hid)
        rid, op = msg.get("id"), msg.get("op")
        if op == "shutdown":
            reply({"id": rid, "ok": True, "value": None})
            return 0
        try:
            value = dispatch(op, msg, reg)
            reply({"id": rid, "ok": True, "value": value})
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt,)):
                raise
            try:
                reply({"id": rid, "ok": False, "error": exc_payload(exc)})
            except Exception as exc2:
                reply(
                    {
                        "id": rid,
                        "ok": False,
                        "error": exc_payload(RuntimeError(f"unencodable result: {exc2}")),
                    }
                )


def dispatch(op: str, msg: dict[str, Any], reg: Registry) -> Any:
    if op == "ping":
        return "pong"
    if op == "import":
        return importlib.import_module(msg["module"])
    if op == "top_level":
        return import_names(msg["dist"])
    if op == "getattr":
        return getattr(msg["obj"], msg["name"])
    if op == "setattr":
        setattr(msg["obj"], msg["name"], msg["value"])
        return None
    if op == "call":
        return msg["obj"](*msg.get("args", ()), **msg.get("kwargs", {}))
    if op == "apply":
        return APPLY[msg["fn"]](*msg["args"])
    raise ValueError(f"unknown operation {op!r}")


if __name__ == "__main__":
    sys.exit(serve())

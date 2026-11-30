"""Structured transport between the host and worker processes (stdlib only)."""

from .codec import Codec, SerializationError, read_frame, write_frame

__all__ = ["Codec", "SerializationError", "read_frame", "write_frame"]

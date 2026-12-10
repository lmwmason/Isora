"""Fast metadata extraction for small, ordinary ZIP wheels."""

from __future__ import annotations

from bisect import bisect_right
from struct import Struct
from zlib import crc32, decompressobj
from zlib import error as ZlibError

_END = Struct("<4s4H2IH")
_DIRECTORY = Struct("<4s6H3I5H2I")
_MEMBER = Struct("<4s5H3I2H")
_METADATA = b".dist-info/METADATA"


def _payload(
    data: bytes, directory: int, member: tuple[int, ...], name: bytes, limit: int
) -> bytes | None:
    flags, method, checksum, compressed, size, offset = member
    if offset + _MEMBER.size > directory or size > limit:
        return None
    (
        signature, _, local_flags, local_method, _, _, local_crc,
        local_compressed, local_size, name_length, extra_length,
    ) = _MEMBER.unpack_from(data, offset)  # fmt: skip
    start = offset + _MEMBER.size
    body = start + name_length + extra_length
    end = body + compressed
    if (
        signature != b"PK\x03\x04"
        or flags != local_flags
        or method != local_method
        or (checksum, compressed, size) != (local_crc, local_compressed, local_size)
        or end > directory
        or data[start : start + name_length] != name
    ):
        return None
    payload = data[body:end]
    if method == 8:
        decoder = decompressobj(-15)
        try:
            payload = decoder.decompress(payload, size + 1)
        except ZlibError:
            return None
        if not decoder.eof or decoder.unused_data:
            return None
    if len(payload) != size or crc32(payload) != checksum:
        return None
    return payload


def metadata_files(data: bytes, limit: int) -> tuple[bytes, bytes] | None:
    """Return METADATA and WHEEL for uncomplicated archives, or defer to ZipFile."""
    tail = len(data) - _END.size
    if tail < 0:
        return None
    signature, disk, directory_disk, disk_count, count, size, start, comment = _END.unpack_from(
        data, tail
    )
    if (
        signature != b"PK\x05\x06"
        or disk or directory_disk or comment
        or count != disk_count
        or start + size != tail
    ):  # fmt: skip
        return None

    members: dict[bytes, tuple[int, ...]] = {}
    metadata = b""
    offsets: set[int] = set()
    cursor = start
    for _ in range(count):
        if cursor + _DIRECTORY.size > tail:
            return None
        (
            signature, _, _, flags, method, _, _, checksum, compressed, length,
            name_length, extra, comment, disk, _, _, offset,
        ) = _DIRECTORY.unpack_from(data, cursor)  # fmt: skip
        begin = cursor + _DIRECTORY.size
        cursor = begin + name_length + extra + comment
        if (
            signature != b"PK\x01\x02"
            or cursor > tail
            or flags & ~0x800
            or method not in (0, 8)
            or disk
        ):
            return None
        name = data[begin : begin + name_length]
        if (
            not name or not name.isascii() or b"\0" in name or name in members
            or offset >= start or offset in offsets
        ):  # fmt: skip
            return None
        offsets.add(offset)
        members[name] = (flags, method, checksum, compressed, length, offset)
        if name.endswith(_METADATA) and name.count(b"/") == 1:
            if metadata:
                return None
            metadata = name

    if not metadata or cursor != tail:
        return None
    directory = metadata.rsplit(b"/", 1)[0]
    layout = directory + b"/WHEEL"
    if layout not in members or directory + b"/RECORD" not in members:
        return None
    ordered = sorted(offsets)
    ordered.append(start)
    metadata_member, layout_member = members[metadata], members[layout]
    metadata_end = ordered[bisect_right(ordered, metadata_member[-1])]
    layout_end = ordered[bisect_right(ordered, layout_member[-1])]
    raw_metadata = _payload(data, metadata_end, metadata_member, metadata, limit)
    raw_layout = _payload(data, layout_end, layout_member, layout, limit)
    if raw_metadata is None or raw_layout is None:
        return None
    return raw_metadata, raw_layout

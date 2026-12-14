"""Read the local Android archive, validate its layout and produce standard UnityFS.

The 20241223213635oDdvGf build uses a variant of LZ4 for block type 5.
The extension lengths, offsets and literal bytes are ordinary LZ4. Normalize
only the token bytes, and let liblz4 handle matches (including overlap).
"""

from __future__ import annotations

import struct

PREFIX = b"UnityFS\0\0\0\0\x085.x.x\x002020.3.45f1\x00"
HEADER = struct.Struct(">qIII")
BLOCK = struct.Struct(">IIH")
U32 = struct.Struct(">I")
ENTRY = struct.Struct(">qqI")
MAX_PLAIN = 256 << 20
MAX_SOURCE = 192 << 20
MAX_INFO = 1 << 20
MAX_BLOCK = 128 << 10
FORMAT = "android-2020.3.45f1/v1"


def align16(n):
    return (n + 15) & ~15


def normalize_tokens(block):
    """Return LZ4 block bytes. Never mutate the source or read across blocks."""
    data = bytearray(block)
    n = len(data)
    i = 0
    while i < n:
        v = data[i]
        lit = v & 15
        data[i] = (lit << 4) | (v >> 4)
        i += 1
        if lit == 15:
            while i < n and data[i] == 255:
                lit += 255
                i += 1
            if i >= n:
                raise ValueError("truncated literal extension")
            lit += data[i]
            i += 1
        i += lit
        if i == n and v < 16:
            return data
        if i + 2 > n:
            raise ValueError("bad literal or missing match offset")
        i += 2
        if v >= 240:
            while i < n and data[i] == 255:
                i += 1
            i += 1
    raise ValueError("missing final literal sequence")


def layout(data, standard=False):
    """Validate header, directory extents and total block sizes before allocating."""
    import lz4.block

    if len(data) < 64 or len(data) > MAX_SOURCE and not standard or not data.startswith(PREFIX):
        raise ValueError("unexpected Android UnityFS header/version or size")
    size, packed, plain, flags = HEADER.unpack_from(data, len(PREFIX))
    if size != len(data) or flags != 0x243 or not (0 < packed <= MAX_INFO and 24 <= plain <= MAX_INFO):
        raise ValueError("invalid archive size, flags or directory size")
    pos = align16(64 + packed)
    if pos >= len(data):
        raise ValueError("missing block data")
    info = bytearray(lz4.block.decompress(data[64 : 64 + packed], uncompressed_size=plain))
    if len(info) != plain:
        raise ValueError("truncated block directory")
    (count,) = U32.unpack_from(info, 16)
    end = 20 + BLOCK.size * count
    if not 0 < count <= MAX_PLAIN // MAX_BLOCK + 1 or end + 4 > plain:
        raise ValueError("invalid block count")
    blocks = []
    total = stored = 0
    for offset in range(20, end, BLOCK.size):
        u, c, mode = BLOCK.unpack_from(info, offset)
        if (
            not (0 < c <= u <= MAX_BLOCK)
            or mode not in (0, 5)
            or mode == 0
            and u != c
            or standard
            and mode != 0
        ):
            raise ValueError("invalid block size or codec")
        total += u
        stored += c
        blocks.append((u, c, mode))
        BLOCK.pack_into(info, offset, u, u, 0)
    if total > MAX_PLAIN or pos + stored != len(data):
        raise ValueError("blocks exceed archive or output limit")
    (ndirs,) = U32.unpack_from(info, end)
    end += 4
    if not 1 <= ndirs <= 64:
        raise ValueError("unexpected directory count")
    prev = 0
    names = set()
    for index in range(ndirs):
        if end + ENTRY.size >= plain:
            raise ValueError("truncated directory")
        start, length, kind = ENTRY.unpack_from(info, end)
        end += ENTRY.size
        stop = info.index(0, end)
        name = bytes(info[end:stop]).decode("utf-8")
        if not name.startswith("CAB-") or name in names or kind != (4 if index == 0 else 0):
            raise ValueError("unexpected serialized file entry")
        if start != prev or length <= 0 or start + length > total:
            raise ValueError("invalid serialized file ranges")
        names.add(name)
        prev = start + length
        end = stop + 1
    if end != plain or prev != total:
        raise ValueError("directory does not cover payload")
    return info, blocks, pos, total


def rewrite(data):
    import lz4.block

    info, blocks, src, total = layout(data)
    table = lz4.block.compress(info, mode="high_compression", compression=12, store_size=False)
    dest = align16(64 + len(table))
    out = bytearray(dest + total)
    out[: len(PREFIX)] = PREFIX
    HEADER.pack_into(out, len(PREFIX), len(out), len(table), len(info), 0x243)
    out[64 : 64 + len(table)] = table
    source = memoryview(data)
    for i, (u, c, mode) in enumerate(blocks):
        part = source[src : src + c]
        if mode == 5:
            try:
                part = lz4.block.decompress(normalize_tokens(part), uncompressed_size=u)
            except (ValueError, lz4.block.LZ4BlockError) as exc:
                raise ValueError(f"block {i}: {exc}") from exc
        if len(part) != u:
            raise ValueError(f"block {i}: wrong decompressed length")
        out[dest : dest + u] = part
        src += c
        dest += u
    return out

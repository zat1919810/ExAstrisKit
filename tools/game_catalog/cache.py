"""Incremental object index for existing UnityFS caches. No exports or source writes."""

from collections import Counter
import gc
import importlib.metadata
import sqlite3
import struct
import time
from manifest import cache_path
from pathlib import PurePosixPath
from types import SimpleNamespace

# Peek only names with useful standalone semantics. Components generally have
# no name of their own. Missing names never suppress an object from the index.
NAMED = set("""GameObject Mesh Texture2D Texture3D Cubemap Sprite SpriteAtlas Material
    Shader AnimationClip AnimatorController AnimatorOverrideController MonoScript
    TextAsset AssetBundle AudioClip Avatar Font RenderTexture PhysicMaterial
    PhysicsMaterial2D TerrainData MeshColliderData""".split())
FORMAT = "3"


def reader_version():
    return FORMAT + ":" + importlib.metadata.version("UnityPy")


def initialize(cache):
    cache.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS scanned(id INTEGER PRIMARY KEY,bundle TEXT UNIQUE COLLATE NOCASE,
            md5 TEXT,bytes INTEGER,mtime INTEGER,reader TEXT,cab TEXT,object_count INTEGER);
        CREATE INDEX IF NOT EXISTS by_cab ON scanned(cab);
        CREATE TABLE IF NOT EXISTS objects(source INTEGER REFERENCES scanned ON DELETE CASCADE,
            path_id INTEGER,kind TEXT,name TEXT,bytes INTEGER,PRIMARY KEY(source,path_id)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS textures(source INTEGER,path_id INTEGER,width INTEGER,height INTEGER,
            format INTEGER,mips INTEGER,storage TEXT,offset INTEGER,size INTEGER,PRIMARY KEY(source,path_id),
            FOREIGN KEY(source,path_id) REFERENCES objects ON DELETE CASCADE) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS external(source INTEGER REFERENCES scanned ON DELETE CASCADE,
            file_id INTEGER,cab TEXT,PRIMARY KEY(source,file_id)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS warnings(source INTEGER REFERENCES scanned ON DELETE CASCADE,
            kind TEXT,message TEXT,number INTEGER);
        CREATE TABLE IF NOT EXISTS failures(bundle TEXT PRIMARY KEY,error TEXT);
    """)


def inline_info(raw, header, size, width, height, fmt, mips, name):
    # This build adds four bytes before wrap settings. Inline image length is
    # at header+80, then image bytes and an empty 16-byte StreamingInfo.
    if (
        len(raw) != header + 100 + size
        or raw[-16:] != bytes(16)
        or struct.unpack_from("<I", raw, header + 80)[0] != size
    ):
        raise ValueError("unrecognized inline texture layout")
    if (width, height, size, fmt, mips, name) == (0, 0, 0, 4, 1, "Font Texture"):
        return "empty_font", 0
    bpp = {1: 1, 4: 4}.get(fmt)
    if (
        not bpp
        or mips != 1
        or not (0 < width <= 32768 and 0 < height <= 32768)
        or width * height * bpp != size
    ):
        raise ValueError("unsupported or inconsistent inline pixel format")
    return "inline", header + 84


def file_name(path):
    return PurePosixPath(path.replace("\\", "/")).name.lower()


def streaming_tail(raw):
    # Standalone equivalent of the legacy mesh reader, without depending on a
    # separate checkout of the character pipeline or on the original archive.
    pos = raw.rfind(b"archive:/")
    if pos < 16:
        return None
    offset, size, n = struct.unpack_from("<QII", raw, pos - 16)
    end = pos + n
    if not size or not n or not end <= len(raw) <= end + 3 or any(raw[end:]):
        return None
    path = raw[pos:end].decode("utf-8", errors="replace")
    if not file_name(path).endswith((".ress", ".resource")) or "\ufffd" in path:
        return None
    return pos - 16, SimpleNamespace(path=path, offset=offset, size=size)


def texture_info(obj, env, name):

    raw = obj.get_raw_data()
    if obj.assets_file.header.endian != "<":
        raise ValueError("unsupported texture endianness")
    header = ((struct.unpack_from("<I", raw)[0] + 7) & ~3) + 8
    width, height, size, _, fmt, mips = struct.unpack_from("<6I", raw, header)
    tail = streaming_tail(raw)
    if tail:
        start, stream = tail
        if start < header + 76 or size != stream.size:
            raise ValueError("inconsistent texture header or stream size")
        storage, offset = file_name(stream.path), stream.offset
        reader = env.get_cab(storage)
        if reader is None or offset + size > reader.Length:
            raise ValueError("stream absent or outside local resource")
        if not (0 < width <= 32768 and 0 < height <= 32768 and 0 < mips <= 32):
            raise ValueError("implausible texture dimensions or mip count")
    else:
        storage, offset = inline_info(raw, header, size, width, height, fmt, mips, name)
    return (obj.path_id, width, height, int(fmt), mips, storage, offset, size)


def inspect_bundle(path):
    import UnityPy

    with path.open("rb") as f:
        if f.read(8) != b"UnityFS\0":
            raise ValueError("not a UnityFS cache")
        f.seek(0)
        env = UnityPy.load(f.read())
    if len(env.assets) != 1:
        raise ValueError(f"expected one serialized file, found {len(env.assets)}")
    sf = env.assets[0]
    if not sf.objects:
        raise ValueError("empty object table")
    warnings = Counter()
    data, textures = [], []
    for obj in sf.objects.values():
        kind = obj.type.name
        name = None
        if kind in NAMED:
            try:
                name = obj.peek_name()
                if name:
                    name.encode("utf-8")
            except Exception as e:
                name = None
                warnings[kind, f"{type(e).__name__}: {str(e)[:130]}"] += 1
        data.append((obj.path_id, kind, name, obj.byte_size))
        if kind == "Texture2D":
            try:
                textures.append(texture_info(obj, env, name))
            except Exception as e:
                warnings["texture_info", f"{type(e).__name__}: {str(e)[:130]}"] += 1
    external = [x.path.replace("\\", "/").rsplit("/", 1)[-1].lower() for x in sf.externals]
    return sf.name.lower(), external, data, textures, warnings


def scan_one(cache, name, path, md5, reader, force=False):
    info = path.stat()
    signature = (md5, info.st_size, info.st_mtime_ns, reader)
    old = cache.execute("SELECT md5,bytes,mtime,reader FROM scanned WHERE bundle=?", (name,)).fetchone()
    if not force and old == signature:
        return "hit"
    cab, external, data, textures, warnings = inspect_bundle(path)
    after = path.stat()
    if (after.st_size, after.st_mtime_ns) != signature[1:3]:
        raise ValueError("file changed during scan")
    cache.execute("DELETE FROM scanned WHERE bundle=?", (name,))
    cache.execute("DELETE FROM failures WHERE bundle=?", (name,))
    sid = cache.execute(
        """INSERT INTO scanned(bundle,md5,bytes,mtime,reader,cab,object_count)
                           VALUES(?,?,?,?,?,?,?)""",
        (name, *signature, cab, len(data)),
    ).lastrowid
    cache.executemany("INSERT INTO objects VALUES(?,?,?,?,?)", ((sid, *row) for row in data))
    cache.executemany(
        "INSERT INTO textures VALUES(?,?,?,?,?,?,?,?,?)", ((sid, *row) for row in textures)
    )
    cache.executemany(
        "INSERT INTO external VALUES(?,?,?)", ((sid, i, v) for i, v in enumerate(external, 1))
    )
    cache.executemany(
        "INSERT INTO warnings VALUES(?,?,?,?)",
        ((sid, kind, text, n) for (kind, text), n in warnings.items()),
    )
    return "read"


def scan(cache, root, rows, force=False):
    initialize(cache)
    reader = reader_version()
    counts = Counter()
    start = time.perf_counter()
    for index, (name, origin, md5) in enumerate(rows, 1):
        path = cache_path(root, origin, name)
        if not cache.in_transaction:
            cache.execute("BEGIN")
        cache.execute("SAVEPOINT one")
        try:
            status = scan_one(cache, name, path, md5, reader, force)
        except Exception as exc:
            cache.execute("ROLLBACK TO one")
            if isinstance(exc, sqlite3.Error):
                raise
            cache.execute("DELETE FROM scanned WHERE bundle=?", (name,))
            cache.execute(
                "INSERT OR REPLACE INTO failures VALUES(?,?)",
                (name, f"{type(exc).__name__}: {exc}"[:400]),
            )
            status = "error"
        cache.execute("RELEASE one")
        counts[status] += 1
        if status == "read" and (counts["read"] % 150 == 0 or path.stat().st_size > 8 * 2**20):
            gc.collect()
        if index % 250 == 0:
            cache.commit()
        if index % 5000 == 0:
            print(f"{index} checked, {time.perf_counter()-start:.2f}s", flush=True)
    cache.commit()
    return dict(counts, seconds=round(time.perf_counter() - start, 3))

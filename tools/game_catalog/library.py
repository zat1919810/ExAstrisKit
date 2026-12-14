"""Resolve only the CABs needed by an extraction. Never load implicit neighbors."""

from collections import defaultdict
from functools import lru_cache
import struct
import cache
from manifest import cache_path


class Library:
    def __init__(self, db, work):
        self.db = db
        self.work = work
        self.by_cab = defaultdict(list)
        self.index = {}
        self.scripts = {}
        self.loaded = set()
        for name, cab, src, origin, size, mtime in db.execute(
            """
            SELECT s.bundle,s.cab,s.id,f.origin,s.bytes,s.mtime FROM obj.scanned s JOIN files f
              ON f.path='ab/'||s.bundle AND f.md5=s.md5 WHERE s.reader=?""",
            (cache.reader_version(),),
        ):
            self.by_cab[cab].append(name)
            self.index[name] = (cab, src, origin, size, mtime)
        self.load = lru_cache(maxsize=7)(self._load)

    def file(self, bundle):
        if bundle not in self.index:
            raise ValueError(f"not indexed, run unpack + scan: {bundle}")
        cab, src, origin, size, mtime = self.index[bundle]
        path = cache_path(self.work, origin, bundle)
        if bundle not in self.loaded:
            info = path.stat()
            if (info.st_size, info.st_mtime_ns) != (size, mtime):
                raise ValueError(f"stale index; run scan: {bundle}")
            self.loaded.add(bundle)
        return path

    def _load(self, bundle):
        import UnityPy

        (sf,) = UnityPy.load(self.file(bundle).read_bytes()).assets
        if sf.name.lower() != self.index[bundle][0]:
            raise ValueError(f"CAB mismatch: {bundle}")
        return sf

    def bundle(self, cab):
        matches = self.by_cab.get(cab, [])
        if len(matches) != 1:
            raise ValueError(f"CAB not indexed or ambiguous: {cab}")
        return matches[0]

    def address(self, sf, ptr):
        f, p = ptr
        if not p:
            return None
        if f < 0 or f > len(sf.externals):
            raise ValueError(f"invalid external index: {f}")
        cab = sf.name.lower() if not f else cache.file_name(sf.externals[f - 1].path)
        return self.bundle(cab), p

    def resolve(self, sf, ptr):
        dest = self.address(sf, ptr)
        if not dest:
            return None
        name, p = dest
        target = sf if not ptr[0] else self.load(name)
        if p not in target.objects:
            raise ValueError(f"missing PathID {p}: {name}")
        return target.objects[p]

    def kind(self, obj):
        if obj is None:
            return ""
        if obj.type.name != "MonoBehaviour":
            return obj.type.name
        ptr = struct.unpack_from("<iq", obj.get_raw_data(), 16)
        key = self.address(obj.assets_file, ptr)
        if not key:
            return "MissingScript"
        if key not in self.scripts:
            script = self.resolve(obj.assets_file, ptr)
            if script.type.name != "MonoScript":
                raise ValueError(f"not a script: {key}")
            self.scripts[key] = script.read().m_ClassName
        return self.scripts[key]

    def ref(self, sf, ptr):
        addr = self.address(sf, ptr)
        if not addr:
            return None
        b, p = addr
        self.file(b)
        row = self.db.execute(
            "SELECT kind,name FROM obj.objects WHERE source=? AND path_id=?", (self.index[b][1], p)
        ).fetchone()
        if not row:
            raise ValueError(f"object {p} not found in {b}")
        kind, name = row
        if kind in ("MonoBehaviour", "Animator", "Transform", "Camera", "Light", "RectTransform"):
            obj = self.resolve(sf, ptr)
            kind = self.kind(obj)
            name = obj.peek_name() or ""
            if not name:
                go = self.resolve(obj.assets_file, struct.unpack_from("<iq", obj.get_raw_data()))
                if go:
                    name = go.peek_name()
        return dict(bundle=b, id=str(p), type=kind, name=name or "")


def pointer(ptr):
    return ptr.m_FileID, ptr.m_PathID

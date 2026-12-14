"""Trace PlayableDirector bindings, not just files with a .playable suffix."""

from collections import Counter, defaultdict
from functools import lru_cache
import gc
import UnityPy
from cache import reader_version
from manifest import cache_path
from reports import save_json, write_csv


def timelines(db, root, out):
    by_cab = defaultdict(list)
    rows = db.execute(
        """SELECT s.cab,s.bundle,f.origin FROM obj.scanned s JOIN files f
                        ON f.path='ab/'||s.bundle AND f.md5=s.md5 WHERE s.reader=?""",
        (reader_version(),),
    )
    for cab, name, origin in rows:
        by_cab[cab].append((name, origin))
    if sum(map(len, by_cab.values())) != db.execute("SELECT count(*) FROM bundles").fetchone()[0]:
        raise ValueError("Run scan --all before tracing directors")

    @lru_cache(maxsize=5)
    def load(cab):
        if len(by_cab[cab]) != 1:
            raise ValueError(f"absent or ambiguous CAB: {cab}")
        name, origin = by_cab[cab][0]
        (sf,) = UnityPy.load(cache_path(root, origin, name).read_bytes()).assets
        if sf.name.lower() != cab:
            raise ValueError(f"stale CAB: {name}")
        return sf

    def resolve(sf, ptr):
        if not ptr.m_PathID:
            return None
        if not 0 <= ptr.m_FileID <= len(sf.externals):
            raise ValueError(f"invalid file ID {ptr.m_FileID}")
        if ptr.m_FileID:
            cab = sf.externals[ptr.m_FileID - 1].path.replace("\\", "/").rsplit("/", 1)[-1].lower()
            sf = load(cab)
        return sf.objects[ptr.m_PathID]

    def describe(obj):
        if obj is None:
            return "", ""
        kind, name = obj.type.name, obj.peek_name()
        if kind == "MonoBehaviour" or not name:
            # Only standard Unity fields up to m_Name / m_Script are used here;
            # custom serialized script payloads are not parsed by UnityPy.
            prefix = obj.read(check_read=False)
            if kind == "MonoBehaviour":
                script = resolve(obj.assets_file, prefix.m_Script)
                if script is not None:
                    kind = script.read().m_ClassName
            if not name and hasattr(prefix, "m_GameObject"):
                go = resolve(obj.assets_file, prefix.m_GameObject)
                name = go.peek_name() if go else ""
        return kind, name

    directors, bindings = [], []
    counts = Counter()
    rows = db.execute(
        """SELECT s.cab,s.bundle,o.path_id,c.scene FROM obj.objects o JOIN obj.scanned s
              ON o.source=s.id JOIN files f ON f.path='ab/'||s.bundle AND f.md5=s.md5
              LEFT JOIN (SELECT scene,bundle FROM scenes c JOIN assets a ON a.path=c.asset) c ON c.bundle=s.bundle
              WHERE o.kind='PlayableDirector' AND s.reader=? ORDER BY s.bundle,o.path_id""",
        (reader_version(),),
    )
    for i, (cab, bundle, did, scene) in enumerate(rows):
        sf = load(cab)
        director = sf.objects[did].read()
        target = resolve(sf, director.m_PlayableAsset)
        kind, name = describe(target)
        if kind != "TimelineAsset":
            raise ValueError(f"unexpected PlayableAsset type {kind} in {bundle}")
        dest = by_cab[target.assets_file.name.lower()][0][0]
        counts["embedded" if bundle == dest else "external"] += 1
        slots = director.m_SceneBindings
        directors.append((scene, bundle, did, dest, target.path_id, name, bundle == dest, len(slots)))
        for j, slot in enumerate(slots):
            state = "bound" if slot.value.m_PathID else "null_value"
            key = val = ("", "")
            detail = ""
            try:
                key = describe(resolve(sf, slot.key))
                val = describe(resolve(sf, slot.value))
                if not slot.key.m_PathID:
                    state = "null_key"
            except (ValueError, KeyError, AttributeError, EOFError) as exc:
                state, detail = "error", str(exc)[:160]
            counts[state] += 1
            bindings.append(
                (
                    scene,
                    bundle,
                    did,
                    j,
                    slot.key.m_FileID,
                    slot.key.m_PathID,
                    *key,
                    slot.value.m_FileID,
                    slot.value.m_PathID,
                    *val,
                    state,
                    detail,
                )
            )
        if not i % 30:
            gc.collect()
    write_csv(
        out / "directors.csv",
        [
            "scene",
            "bundle",
            "director_id",
            "timeline_bundle",
            "timeline_id",
            "timeline_name",
            "embedded",
            "slots",
        ],
        directors,
    )
    write_csv(
        out / "bindings.csv",
        [
            "scene",
            "bundle",
            "director_id",
            "slot",
            "key_file",
            "key_id",
            "track_type",
            "track_name",
            "value_file",
            "value_id",
            "target_type",
            "target_name",
            "status",
            "error",
        ],
        bindings,
    )
    counts.update(
        directors=len(directors),
        bindings=len(bindings),
        timelines=len({line[3:5] for line in directors}),
    )
    from manifest import closure, scene_seeds

    keys = ["FaceTrack", "LipTrack", "LookAtTrack", "BlinkTrack", "EyeDartTrack"]
    track_counts = defaultdict(Counter)
    for slot in bindings:
        track_counts[slot[0]][slot[6]] += 1
    candidates = []
    for scene, bank in db.execute("SELECT scene,bank FROM scenes WHERE bank != ''"):
        tracks = track_counts[scene]
        if not all(tracks[k] for k in keys[:4]):
            continue
        seeds = scene_seeds(db, scene)
        if any("hero_01_" in asset.lower() for _, asset in seeds[1:]):
            candidates.append([scene, bank, len(closure(db, seeds)), *[tracks[k] for k in keys]])
    candidates.sort(key=lambda v: (v[-1] == 0, v[2], v[0]))
    write_csv(out / "face_track_candidates.csv", ["scene", "bank", "bundles", *keys], candidates)
    counts["face_track_candidates"] = len(candidates)
    save_json(out / "timeline_summary.json", dict(counts))
    print(dict(counts))
    if counts["error"]:
        raise ValueError("unresolved bindings; inspect bindings.csv")

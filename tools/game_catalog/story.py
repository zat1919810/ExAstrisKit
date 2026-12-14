"""Export director instances with nested tracks, original curves and auditable bindings."""

from collections import Counter, defaultdict
import gc
import json
from pathlib import Path
import tempfile
import os

import cache
from library import Library, pointer
from manifest import check_path
from reports import write_csv
import story_binary as binary
from story_binary import Reader, AUX

KEY_FIELDS = ["time", "value", "in_slope", "out_slope", "weighted_mode", "in_weight", "out_weight"]
FACE = {"FaceClip", "BlinkClip", "LookAtClip", "LipClip", "EyeDartClip"}


def link_bindings(tracks, entries, preloaded):
    """Only match a serialized output index; never shift rows to force a fit."""
    outputs = {t["output"]: t for t in tracks if t["output"] is not None}
    repeated = Counter(e["index"] for e in entries)
    for e in entries:
        t = outputs.get(e["index"])
        e["preloaded"] = e["prefab"].lower() in preloaded
        e["track_id"] = t["id"] if t else None
        e["track_type"] = t["type"] if t else ""
        if not t:
            status = "out_of_range"
        elif repeated[e["index"]] != 1:
            status = "duplicate_index"
        elif t["type"] not in AUX.get(e["code"], ("", set()))[1]:
            status = "type_conflict"
        elif any(t["static_targets"]):
            status = "also_static"
        elif t["type"] in {
            "BlinkTrack",
            "BodyTrack",
            "FaceTrack",
            "LipTrack",
            "EyeDartTrack",
            "LookAtTrack",
            "HeadTrack",
            "UpperBodyTrack",
        } and e["empty"] != (not t["clips"]):
            status = "empty_conflict"
        elif not e["preloaded"]:
            status = "not_preloaded"
        else:
            status = "compatible"
        e["status"] = status
    # A shifted region may contain coincidental valid types. Do not publish
    # any automatic assignments in a conflicting director; retain candidates.
    conflict = any(e["status"] not in ("compatible", "not_preloaded") for e in entries)
    for e in entries:
        if conflict and e["status"] == "compatible":
            e["status"] = "review_scene"
        if e["status"] == "compatible":
            outputs[e["index"]]["prefab"] = e["prefab"]
    for t in tracks:
        if t["output"] is None and t["type"] == "AnimationTrack" and t.get("parent"):
            parent = next((v for v in tracks if v["id"] == t["parent"]), None)
            if parent and parent["type"] == "AnimationTrack" and parent.get("prefab"):
                t["inherited_prefab"] = parent["prefab"]
    return conflict


def audio_links(clips):
    groups = defaultdict(lambda: defaultdict(list))
    for c in clips:
        d = c["data"]
        k = c["type"]
        if k == "AudioClip":
            key = d["event"]
        elif k == "SubtitileClip":
            key = d["key"]
        elif k == "LipClip":
            key = (d["lip_curves"] or {}).get("name")
        else:
            continue
        if key:
            groups[key][k].append(c)
    out = []
    for key, group in groups.items():
        for audio in group.get("AudioClip", []):
            for typ in ("SubtitileClip", "LipClip"):
                for other in group.get(typ, []):
                    overlap = min(audio["end"], other["end"]) - max(audio["start"], other["start"])
                    out.append(
                        dict(
                            key=key,
                            audio=audio["uid"],
                            other=other["uid"],
                            type=typ,
                            offset=other["start"] - audio["start"],
                            overlap=max(0.0, overlap),
                            unique=len(group["AudioClip"]) == len(group[typ]) == 1,
                        )
                    )
    return out


class Director:
    def __init__(self, lib, bundle, did, scene):
        self.lib = lib
        self.bundle = bundle
        self.scene = scene
        self.did = did
        self.sf = lib.load(bundle)
        self.director = self.sf.objects[did].read()
        self.asset = lib.resolve(self.sf, pointer(self.director.m_PlayableAsset))
        if lib.kind(self.asset) != "TimelineAsset":
            raise ValueError("not a TimelineAsset")
        self.tf = self.asset.assets_file
        self.tb = lib.bundle(self.tf.name.lower())
        self.settings, self.roots, self.marker = binary.timeline(Reader.mono(self.asset))
        self.exposed = {}
        for name, ptr in self.director.m_ExposedReferences.m_References:
            if name in self.exposed:
                raise ValueError("duplicate exposed key")
            self.exposed[name] = pointer(ptr)
        self.tracks = []
        self.clips = []
        self.curves = {}
        self.markers = {}
        self.warnings = []
        self.output = 0
        self.seen = set()
        self.static = defaultdict(list)
        for slot in self.director.m_SceneBindings:
            addr = lib.address(self.sf, pointer(slot.key))
            if addr and addr[0] == self.tb:
                self.static[addr[1]].append(lib.ref(self.sf, pointer(slot.value)))

    def ref(self, ptr):
        return self.lib.ref(self.tf, ptr)

    def exposed_ref(self, key, default):
        if key in self.exposed:
            obj = self.lib.ref(self.sf, self.exposed[key])
            src = "director" if obj else "null"
        else:
            obj = self.ref(default)
            src = "default" if obj else "unresolved"
        return dict(key=key, source=src, target=obj)

    def add_marker(self, sf, ptr, src):
        if not ptr[1]:
            self.warnings.append(f"{src}: null marker")
            return
        obj = self.lib.resolve(sf, ptr)
        key = self.lib.address(sf, ptr)
        if key not in self.markers:
            m = self.lib.ref(sf, ptr)
            m["sources"] = []
            if m["type"] == "CutSceneMsgMarker":
                m.update(binary.marker(Reader.mono(obj)))
            self.markers[key] = m
        self.markers[key]["sources"].append(src)

    def walk(self, ptr, parent, depth=0):
        f, p = ptr
        if f != 0 or not p or p in self.seen or depth > 80:
            raise ValueError(f"invalid/duplicate track {ptr}")
        self.seen.add(p)
        obj = self.lib.resolve(self.tf, ptr)
        kind = self.lib.kind(obj)
        if not kind.endswith("Track"):
            raise ValueError(f"unexpected track {kind}")
        r = Reader.mono(obj)
        if r.i() != 3:
            raise ValueError("unrecognized TrackAsset version")
        sub = parent is not None and kind == parent["type"] == "AnimationTrack"
        output = None
        if not sub and kind != "GroupTrack":
            output = self.output
            self.output += 1
        t = dict(
            id=str(p),
            parent=parent["id"] if parent else None,
            type=kind,
            name=obj.peek_name() or "",
            output=output,
            anim_clip=self.ref(r.ptr()),
            locked=r.flag(),
            muted=r.flag(),
            custom_type=r.text(),
            curves=self.ref(r.ptr()),
            static_targets=self.static[p],
            clips=[],
        )
        t["path"] = (parent["path"] + "/" if parent else "") + t["name"]
        t["muted_in_tree"] = t["muted"] or bool(parent and parent["muted_in_tree"])
        if r.ptr() != (0, int(parent["id"]) if parent else self.asset.path_id):
            raise ValueError(f"parent mismatch: {p}")
        children = r.refs()
        self.tracks.append(t)
        for ordinal in range(r.count(120)):
            c, ap, cp = binary.clip(r, p, self.settings["fps"])
            asset = self.lib.resolve(self.tf, ap)
            if asset.assets_file != self.tf:
                raise ValueError("external clip behaviour not supported")
            c.update(
                uid=f"{p}:{ordinal}",
                track_id=str(p),
                ordinal=ordinal,
                asset_id=str(ap[1]),
                type=self.lib.kind(asset),
                asset_name=asset.peek_name(),
                curves=self.ref(cp),
            )
            d = c["data"] = binary.payload(c["type"], Reader.mono(asset), self.ref, self.exposed_ref)
            link = d.get("lip_curves")
            if link:
                if link["type"] != "LipAnimCurve":
                    raise ValueError(f"unknown lip curve type {link}")
                key = link["bundle"] + "#" + link["id"]
                link["curve_id"] = key
                if key not in self.curves:
                    cr = Reader.mono(self.lib.load(link["bundle"]).objects[int(link["id"])])
                    self.curves[key] = [cr.curve() for _ in range(cr.count(16))]
                    cr.end()
            t["clips"].append(c["uid"])
            self.clips.append(c)
        for mp in r.refs():
            self.add_marker(self.tf, mp, "track:" + str(p))
        if kind == "AnimationTrack":
            t["animation"] = binary.animation_track(r, self.ref)
        elif kind == "ActivationTrack":
            t["post_playback"] = r.i()
        elif r.remaining():
            t["extra_bytes"] = r.remaining()
            self.warnings.append(f"{kind}: {r.remaining()} extra bytes")
            r.pos = len(r.data)
        r.end()
        for child in children:
            self.walk(child, t, depth + 1)

    def export(self):
        db = self.lib.db
        if self.marker[1]:
            self.walk(self.marker, None)
        for ptr in self.roots:
            self.walk(ptr, None)
        flags = {}
        entries = []
        preloads = []
        banks = []
        bank = ""
        if self.scene:
            (bank,) = db.execute("SELECT bank FROM scenes WHERE scene=?", (self.scene,)).fetchone()
            preloads = [
                x[0]
                for x in db.execute(
                    "SELECT asset FROM preloads WHERE scene=? ORDER BY slot", (self.scene,)
                )
            ]
            banks = [
                x[0]
                for x in db.execute("SELECT file FROM audio WHERE scene=? ORDER BY file", (self.scene,))
            ]
            info = [
                o
                for o in self.sf.objects.values()
                if o.type.name == "MonoBehaviour" and self.lib.kind(o) == "CutSceneInfo"
            ]
            if len(info) != 1:
                raise ValueError(f"expected one CutSceneInfo, got {len(info)}")
            flags, entries, mps = binary.scene_info(Reader.mono(info[0]), self.did)
            for mp in mps:
                self.add_marker(self.sf, mp, "cutscene_info")
        conflict = link_bindings(self.tracks, entries, {a.lower() for a in preloads})
        self.clips.sort(key=lambda x: (x["start"], x["uid"]))
        return dict(
            schema=1,
            game_version=db.execute("SELECT value FROM metadata WHERE key='version'").fetchone()[0],
            scene=self.scene,
            bundle=self.bundle,
            director_id=str(self.did),
            timeline_bundle=self.tb,
            timeline_id=str(self.asset.path_id),
            timeline_name=self.asset.peek_name(),
            settings=self.settings,
            last_clip_end=max((c["end"] for c in self.clips), default=None),
            initial_time=self.director.m_InitialTime,
            flags=flags,
            preloads=preloads,
            bank=bank,
            bank_files=banks,
            review_bindings=conflict,
            bindings=entries,
            tracks=self.tracks,
            clips=self.clips,
            curve_fields=KEY_FIELDS,
            lip_curves=self.curves,
            markers=list(self.markers.values()),
            audio_links=audio_links(self.clips),
            warnings=self.warnings,
        )


def directors(db, scene=None):
    query = """SELECT s.bundle,o.path_id,c.scene FROM obj.objects o JOIN obj.scanned s ON o.source=s.id
       JOIN files f ON f.path='ab/'||s.bundle AND f.md5=s.md5
       LEFT JOIN (SELECT scene,bundle FROM scenes c JOIN assets a ON a.path=c.asset) c ON c.bundle=s.bundle
       WHERE o.kind='PlayableDirector' AND s.reader=?"""
    params = [cache.reader_version()]
    if scene:
        query += " AND c.scene=? COLLATE NOCASE"
        params.append(scene)
    return db.execute(query + " ORDER BY s.bundle,o.path_id", params).fetchall()


def summarize(records):
    clips = []
    review = []
    idx = []
    bindings = []
    events = []
    markers = []
    counts = Counter()
    types = Counter()
    tags = Counter()
    targets = Counter()
    sizes = Counter()
    seen = set()
    unique = set()
    face = Counter()
    channels = Counter()
    bindings_seen = set()
    for name, a, path in records:
        timeline = (a["timeline_bundle"], a["timeline_id"])
        seen.add(timeline)
        counts["directors"] += 1
        counts["linked_markers"] += len(a["markers"])
        counts["tracks"] += len(a["tracks"])
        counts["clips"] += len(a["clips"])
        counts["binding_rows"] += len(a["bindings"])
        counts["warnings"] += len(a["warnings"])
        counts["review_directors"] += a["review_bindings"]
        tracks = {t["id"]: t for t in a["tracks"]}
        by_type = Counter(c["type"] for c in a["clips"])
        idx.append(
            [
                name,
                path,
                a["timeline_name"],
                a["settings"]["fps"],
                a["last_clip_end"],
                len(tracks),
                len(a["clips"]),
                len(a["markers"]),
                a["bank"],
                a["review_bindings"],
                *[by_type[k] for k in sorted(FACE)],
                by_type["AudioClip"],
                by_type["SubtitileClip"],
                "; ".join(a["warnings"]),
            ]
        )
        for c in a["clips"]:
            t = tracks[c["track_id"]]
            d = c["data"]
            k = c["type"]
            types[k] += 1
            unique.add((*timeline, c["uid"]))
            lip = d.get("lip_curves") or {}
            target = d.get("target") or {}
            anim = d.get("animation") or d.get("base_animation") or {}
            if k == "LipClip":
                if lip:
                    curves = a["lip_curves"][lip["curve_id"]]
                    channels[len(curves)] += 1
                    counts["lip_keys_by_clip"] += sum(len(ch["keys"]) for ch in curves)
                else:
                    counts["lip_without_curve"] += 1
            if k == "LookAtClip":
                targets[target["source"]] += 1
            if k == "FaceClip":
                sizes[",".join(str(len(d[v])) for v in ("brows", "eyes", "mouth"))] += 1
            if (
                k in FACE
                and t.get("prefab")
                and "hero_01_" in t["prefab"].lower()
                and not t["muted_in_tree"]
            ):
                face[k] += 1
                bindings_seen.add(name)
            clips.append(
                [
                    name,
                    c["uid"],
                    t["path"],
                    t["type"],
                    k,
                    t.get("prefab", ""),
                    t["muted_in_tree"],
                    c["start"],
                    c["end"],
                    c["start_frame"],
                    c["end_frame"],
                    c["clip_in"],
                    c["speed"],
                    c["display"],
                    c["asset_id"],
                    anim.get("name"),
                    anim.get("bundle"),
                    anim.get("id"),
                    d.get("event") or d.get("key") or lip.get("name"),
                    (target.get("target") or {}).get("name"),
                ]
            )
        for e in a["bindings"]:
            tags[e["status"]] += 1
            row = [
                name,
                e["index"],
                e["status"],
                e["track_id"],
                e["track_type"],
                e["kind"],
                e["prefab"],
                e["empty"],
                e["preloaded"],
            ]
            bindings.append(row)
            if e["status"] != "compatible":
                review.append(row)
        for m in a["markers"]:
            markers.append(
                [
                    name,
                    m["id"],
                    m["type"],
                    m.get("time"),
                    ",".join(map(str, m.get("codes", []))),
                    m.get("parameter"),
                    ";".join(m["sources"]),
                ]
            )
        for x in a["audio_links"]:
            events.append(
                [
                    name,
                    a["bank"],
                    x["key"],
                    x["audio"],
                    x["other"],
                    x["type"],
                    x["offset"],
                    x["overlap"],
                    x["unique"],
                ]
            )
            if x["unique"] and x["overlap"] > 0:
                counts["unique_overlap_" + x["type"]] += 1
    counts.update(
        timelines=len(seen),
        unique_timeline_clips=len(unique),
        hero01_scenes_with_face_data=len(bindings_seen),
    )
    summary = dict(
        counts=counts,
        clip_types=types,
        binding_statuses=tags,
        look_at_targets=targets,
        lip_channel_counts=channels,
        face_array_sizes=sizes,
        hero01_compatible_unmuted=face,
    )
    columns = "scene output status track_id track_type binding_type prefab empty preloaded".split()
    tables = {
        "scenes": (
            [
                "scene",
                "json",
                "timeline",
                "fps",
                "last_clip_end",
                "tracks",
                "clips",
                "markers",
                "bank",
                "review_bindings",
                *sorted(FACE),
                "AudioClip",
                "SubtitileClip",
                "warnings",
            ],
            idx,
        ),
        "clips": (
            "scene uid track_path track_type clip_type prefab muted start end start_frame end_frame clip_in speed display asset_id animation animation_bundle animation_id event_key target".split(),
            clips,
        ),
        "bindings": (columns, bindings),
        "review": (columns, review),
        "markers": ("scene marker_id type time codes parameter sources".split(), markers),
        "audio_links": (
            "scene bank key audio_uid other_uid other_type offset overlap unique_key_pair".split(),
            events,
        ),
    }
    return summary, tables


def save_story(db, work, scene=None):
    lib = Library(db, work)
    rows = directors(db, scene)
    if not scene and len(lib.index) != db.execute("SELECT count(*) FROM bundles").fetchone()[0]:
        raise ValueError("run scan --all or specify story --scene NAME")
    if not rows or scene and len(rows) != 1:
        raise ValueError("director not found or ambiguous: use find --in scenes, unpack and scan first")
    known = {row[2].lower() for row in rows if row[2]}
    if not scene and known != {x[0].lower() for x in db.execute("SELECT scene FROM scenes")}:
        raise ValueError("director list incomplete")
    out = work / "game_catalog" / "story"
    if scene:
        out = out / "single" / check_path(rows[0][2])
    else:
        out = out / "all"
    out.mkdir(exist_ok=True, parents=True)
    if not out.resolve().is_relative_to(work.resolve()):
        raise ValueError("story directory escapes work folder")
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        folder = Path(tmp)

        def records():
            for i, row in enumerate(rows):
                name = row[2] or "_extra/" + str(row[1])
                rel = check_path(name + ".json") if not scene else "scene.json"
                try:
                    a = Director(lib, *row).export()
                    target = folder / rel
                    target.parent.mkdir(exist_ok=True, parents=True)
                    with target.open("x", encoding="utf-8") as fp:
                        json.dump(
                            a,
                            fp,
                            ensure_ascii=False,
                            allow_nan=False,
                            indent=1 if scene else None,
                            separators=(",", ":"),
                        )
                except Exception as exc:
                    raise ValueError(f"{name}: {exc}") from exc
                yield name, a, rel
                if i % 20 == 0:
                    gc.collect()

        summary, tables = summarize(records())
        for key, (headers, data) in tables.items():
            write_csv(folder / (key + ".csv"), headers, data)
        (folder / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        # Publish only after all directors and referenced curves pass validation.
        files = sorted(
            (f for f in folder.rglob("*") if f.is_file()), key=lambda x: x.name == "summary.json"
        )
        for f in files:
            dest = out / f.relative_to(folder)
            if not dest.parent.resolve().is_relative_to(out.resolve()):
                raise ValueError("invalid story destination")
            dest.parent.mkdir(exist_ok=True, parents=True)
            os.replace(f, dest)
    print(json.dumps(summary["counts"]))
    print(out)
    return out

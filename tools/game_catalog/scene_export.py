"""Export a map chunk and its separately serialized sublevel roots and resources."""

from collections import Counter
from functools import lru_cache
from pathlib import PurePosixPath

from asset_export import pointer_record
from exports import slug
from library import Library
from manifest import closure
from model_export import Output, asset_objects, encoded
from prefab_export import component_fields, prefab_fields
from mono_data import script_lookup


CHUNKS = "Assets/Res/Maps/%/Chunks/%.prefab"
SCENE_ASSETS = ("GameObject", "LightProbes", "NavMeshData", "LightingDataAsset",
                "LightmapSettings", "RenderSettings")
VOLUMES = {"Volume", "VolumeProfile"}


def scene_selection(db, target, includes):
    chunks = db.execute("SELECT path,bundle FROM assets WHERE path LIKE ? AND (path=? OR bundle=?)",
                        (CHUNKS, target, target)).fetchall()
    if len(chunks) != 1:
        raise ValueError("scene needs an exact map Chunk prefab or its bundle; look under Assets/Res/Maps")
    chunk, bundle = chunks[0]
    chapter = chunk.rsplit("/", 2)[0]
    selected = {}

    def add(path, source_bundle, relation, origin):
        selected.setdefault(path, dict(asset=path, bundle=source_bundle, associations=[]))
        selected[path]["associations"].append(dict(relation=relation, source=origin))

    add(chunk, bundle, "chunk", chunk)
    for path, in_bundle in db.execute("""SELECT path,bundle FROM assets WHERE bundle=? AND
        (path LIKE ? OR path LIKE ? OR path LIKE ?) ORDER BY path""",
                                       (bundle, chapter + "/SubLevels/%", chapter + "/NavMesh/%",
                                        chapter + "/LightProbes/%")):
        add(path, in_bundle, "chunk_bundle", chunk)

    poi_ids = {p for p, in db.execute("SELECT DISTINCT poi FROM maps WHERE bundle=? AND poi IS NOT NULL", (bundle,))}
    for poi in sorted(poi_ids):
        for path, b in db.execute("""SELECT DISTINCT prefab,bundle FROM maps WHERE poi=? AND prefab LIKE ?
            AND bundle IS NOT NULL ORDER BY prefab""", (poi, chapter + "/SubLevels/%")):
            add(path, b, "gameplay_poi", poi)

    hlod_path = f"{chapter}/HLOD/{PurePosixPath(chunk).stem}_HLOD.prefab"
    for path, b in db.execute("SELECT path,bundle FROM assets WHERE path=?", (hlod_path,)):
        add(path, b, "chunk_hlod_name", chunk)

    for asset in list(selected):
        if "/sublevels/env/" not in asset.casefold():
            continue
        name = PurePosixPath(asset).stem
        if name.casefold().endswith("_hlod_env"):
            name = name[:-9] + "_Env"
        folder = f"{chapter}/LightProbes/{name}"
        for path, b in db.execute("SELECT path,bundle FROM assets WHERE path LIKE ? ORDER BY path", (folder + "/%",)):
            if path.rsplit("/", 1)[0].casefold() == folder.casefold():
                add(path, b, "environment_probe_folder", asset)

    for include in includes:
        row = db.execute("SELECT path,bundle FROM assets WHERE path=?", (include,)).fetchone()
        if row is None:
            raise ValueError(f"unknown --include asset path: {include}")
        add(*row, "explicit", chunk)
    return chunk, selected


def scene_plan(db, selected):
    return closure(db, [(item["bundle"], item["asset"]) for item in selected.values()])


def gameplay(db, selected):
    records = []
    for record in selected.values():
        for root, poi, file, prefab, bundle in db.execute(
            "SELECT root,poi,file,prefab,bundle FROM maps WHERE prefab=? COLLATE NOCASE ORDER BY root",
            (record["asset"],),
        ):
            nodes = [dict(seq=seq, id=node, type=kind, role=role, active=bool(active), position=(x, y, z),
                          rotation_type=rotation, rotation=(rx, ry, rz, rw) if rw is not None else (rx, ry, rz))
                     for seq, node, kind, role, active, x, y, z, rotation, rx, ry, rz, rw in db.execute(
                         "SELECT seq,node,kind,role,active,x,y,z,rotation,rx,ry,rz,rw FROM nodes WHERE root=? ORDER BY seq",
                         (root,))]
            records.append(dict(root=root, poi=poi, file=file, prefab=prefab, bundle=bundle, nodes=nodes))
    return records


def export_scene(db, work, chunk, selected):
    lib = Library(db, work)
    output = Output(work, "scene")
    parts, resources, errors, unresolved = [], {}, [], []
    component_counts = Counter(decoded=0, partial=0, raw=0, unavailable=0)
    scene_components = Counter()
    visiting = set()

    def add_reference(ref, owner, role):
        if ref["status"] == "null":
            return
        use = dict(role=role, owner=owner)
        if ref["status"] not in ("local", "indexed"):
            unresolved.append(dict(reference=ref, **use))
            return
        try:
            obj = lib.load(ref["bundle"]).objects[int(ref["path_id"])]
            export_resource(ref["bundle"], obj, use)
        except Exception as exc:
            errors.append(dict(reference=ref, error=f"{type(exc).__name__}: {exc}"))

    def export_resource(bundle, obj, use):
        key = bundle, obj.path_id
        if key in resources:
            resources[key]["uses"].append(use)
            return
        if key in visiting:
            raise ValueError("recursive scene resource reference")
        visiting.add(key)
        sf = obj.assets_file

        @lru_cache(maxsize=2048)
        def make_pointer(file_id, path_id):
            return pointer_record(lib, bundle, sf, file_id, path_id)

        data = component_fields(obj, make_pointer, script_lookup(lib, sf))
        kind = obj.type.name
        ident = dict(bundle=bundle, id=str(obj.path_id), type=kind)
        fields = data.get("fields", {})
        name = fields.get("m_Name") or kind
        file = output.save(f"resource_{slug(name)[:40]}_{obj.path_id}", "json",
                           encoded(dict(schema="ea.scene_resource.v1", **ident, **data)))
        resources[key] = dict(ident, name=name, status=data["status"], files=[file], uses=[use])
        if data.get("script", {}).get("class") == "VolumeProfile":
            for ref in fields["components"]:
                add_reference(ref, ident, "volume_component")
        visiting.remove(key)

    for part in selected.values():
        asset = part["asset"]
        try:
            objects = list(asset_objects(lib, asset, SCENE_ASSETS))
            if not objects:
                raise ValueError("asset container does not contain a scene root or resource")
        except Exception as exc:
            errors.append(dict(asset=asset, error=f"{type(exc).__name__}: {exc}"))
            continue
        for bundle, obj in objects:
            try:
                if obj.type.name != "GameObject":
                    export_resource(bundle, obj, part)
                    continue
                data, stats = prefab_fields(lib, bundle, obj)
                file = output.save(f"root_{slug(data['name'])[:40]}_{obj.path_id}", "prefab.json", encoded(data))
                parts.append(dict(part, bundle=bundle, id=str(obj.path_id), name=data["name"],
                                  roots=data["roots"], nodes=len(data["nodes"]), components=stats, files=[file]))
                component_counts.update(stats)
                for node in data["nodes"]:
                    for comp in node["components"]:
                        ref = comp["reference"]
                        kind = comp.get("script", {}).get("class", ref.get("type"))
                        if kind:
                            scene_components[kind] += 1
                        fields = comp.get("fields", {})
                        if kind == "NavMeshSurface" and "m_NavMeshData" in fields:
                            add_reference(fields["m_NavMeshData"], ref, "nav_mesh_data")
                        if kind in VOLUMES and "sharedProfile" in fields:
                            add_reference(fields["sharedProfile"], ref, "volume_profile")
                print(f"{data['name']}: {len(data['nodes'])} nodes", flush=True)
            except Exception as exc:
                errors.append(dict(asset=asset, bundle=bundle, id=str(obj.path_id),
                                   error=f"{type(exc).__name__}: {exc}"))
    report = dict(schema="ea.scene.v1", chunk=chunk, parts=parts, components=dict(component_counts),
                  component_types=dict(scene_components), resources=list(resources.values()),
                  gameplay=gameplay(db, selected), unresolved_references=unresolved, errors=errors,
                  game_version=db.execute("SELECT value FROM metadata WHERE key='version'").fetchone()[0])
    dest = output.dir / output.save("manifest", "json", encoded(report))["file"]
    print(f"roots={len(parts)}  nodes={sum(part['nodes'] for part in parts)}  resources={len(resources)}  "
          f"errors={len(errors)}\n{dest}")
    if errors or not parts:
        raise ValueError(f"incomplete scene export; see {dest}; first: {errors[0]['error'] if errors else 'no roots'}")
    return dest

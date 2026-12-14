"""Independent material and animation exports from the indexed game assets."""

from collections import defaultdict
from zipfile import ZipFile
import zlib

import cache
from animation_data import read_animation
from exports import slug
from library import Library
from model_export import Output, asset_objects, encoded
from rig_data import prefab
from story_binary import extended


ASSET_KINDS = {
    "animation": ("AnimationClip",),
    "material": ("Material",),
    "animator": ("AnimatorController", "AnimatorOverrideController", "AvatarMask"),
    "behaviour": ("MonoBehaviour",),
    "shader": ("Shader", "ComputeShader", "ShaderVariantCollection"),
}


def select_assets(lib, target, kinds, name, path_id, all_assets=False):
    if target:
        candidates = asset_objects(lib, target, kinds)
        for bundle, obj in candidates:
            if path_id is not None and obj.path_id != path_id:
                continue
            yield bundle, obj, None
        return
    if not all_assets and not name and path_id is None:
        raise ValueError("choose an asset/bundle or filter indexed assets by --name / --id")
    placeholders = ",".join("?" for _ in kinds)
    for bundle, pid, label in lib.db.execute(
        f"""SELECT s.bundle,o.path_id,o.name FROM obj.scanned s JOIN obj.objects o ON o.source=s.id
        WHERE o.kind IN ({placeholders})
        AND (o.kind='Shader' OR o.kind='MonoBehaviour' OR instr(lower(coalesce(o.name,'')),lower(?)))
        AND (? IS NULL OR o.path_id=?) ORDER BY s.bundle,o.path_id""",
        (*kinds, name, path_id, path_id),
    ):
        if bundle in lib.index:
            obj = lib.load(bundle).objects[pid]
            yield bundle, obj, label


def asset_name(obj):
    if obj.type.name == "Shader":
        return obj.read_typetree()["m_ParsedForm"]["m_Name"]
    if obj.type.name == "MonoBehaviour":
        return obj.parse_monobehaviour_head().m_Name
    return obj.peek_name()


def pointer_record(lib, bundle, sf, file_id, path_id):
    record = dict(file_id=file_id, path_id=str(path_id))
    if not path_id:
        return dict(record, status="null")
    if file_id == 0:
        obj = sf.objects.get(path_id)
        if obj is None:
            return dict(record, status="missing_object", bundle=bundle)
        try:
            name = obj.peek_name()
        except Exception:
            name = None  # A name is optional metadata for a resolved identity.
        return dict(record, status="local", bundle=bundle, type=obj.type.name, name=name)
    if not 0 < file_id <= len(sf.externals):
        return dict(record, status="invalid_file_id")
    external = sf.externals[file_id - 1].path
    cab = cache.file_name(external)
    record.update(external=external, cab=cab)
    matches = sorted(lib.by_cab.get(cab, ())) if lib else []
    if len(matches) != 1:
        return dict(record, status="ambiguous_cab" if matches else "unindexed_cab",
                    indexed_candidates=matches)
    candidate = matches[0]
    _, source, *_ = lib.index[candidate]
    row = lib.db.execute("SELECT kind,name FROM obj.objects WHERE source=? AND path_id=?",
                         (source, path_id)).fetchone()
    if row is None:
        return dict(record, status="missing_object", indexed_candidates=matches)
    return dict(record, status="indexed", bundle=candidate, type=row[0], name=row[1])


def serialized_fields(value, make_pointer):
    """Keep the TypeTree's property names, array order and float values."""
    if isinstance(value, dict):
        if value.keys() == {"m_FileID", "m_PathID"}:
            return make_pointer(value["m_FileID"], value["m_PathID"])
        return {key: serialized_fields(item, make_pointer) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [serialized_fields(item, make_pointer) for item in value]
    if isinstance(value, float):
        return extended(value)
    if isinstance(value, bytes):
        return list(value)
    return value


def animation_fields(obj, make_pointer, paths):
    from UnityPy.helpers.TypeTreeHelper import TypeTreeConfig, read_value
    from UnityPy.streams import EndianBinaryReader

    if obj.assets_file.header.endian != "<":
        raise ValueError("expected a little-endian AnimationClip")
    raw = obj.get_raw_data()

    def read_inline(field, r):
        node = next(n for n in obj._get_typetree_node().m_Children if n.m_Name == field)
        reader = EndianBinaryReader(raw, endian="<", offset=0)
        reader.Position = r.pos
        data = read_value(node, reader, TypeTreeConfig(True, obj.assets_file, False))
        r.take(reader.Position - r.pos)
        return serialized_fields(data, make_pointer)

    return read_animation(raw, make_pointer, paths, read_inline)


def rig_paths(lib, target):
    """Resolve CRC32 paths using one explicit rig. Ambiguous hashes stay unresolved."""
    selected = list(asset_objects(lib, target, ("Avatar", "GameObject")))
    if len(selected) != 1:
        raise ValueError("--rig requires an exact asset path to one Avatar or prefab root")
    bundle, obj = selected[0]
    candidates = defaultdict(set, {0: {""}})
    if obj.type.name == "Avatar":
        for key, path in obj.read(check_read=False).m_TOS:
            candidates[key].add(path)
    else:
        tree = prefab(lib, obj.assets_file, bundle, obj.path_id)
        paths = {}
        for node in tree["nodes"]:
            parent = node["parent"]
            prefix = paths[parent] if parent is not None else ""
            path = "/".join(x for x in (prefix, node["name"]) if x) if parent is not None else ""
            paths[node["id"]] = path
            candidates[zlib.crc32(path.encode("utf-8"))].add(path)
    return dict(bundle=bundle, id=str(obj.path_id), type=obj.type.name, target=target), {
        key: next(iter(paths)) for key, paths in candidates.items() if len(paths) == 1
    }


def builtin_shaders(source):
    import UnityPy
    from manifest import decode

    bundle = "globalgamemanagers.assets"
    with ZipFile(source / "apk/base.apk") as apk:
        version = decode(apk.read("assets/files_list.json"))["versionId"]
        prefix = "assets/bin/Data/" + bundle
        parts = [f"{prefix}.split{i}" for i in range(6)]
        data = b"".join(apk.read(part) for part in parts)
    env = UnityPy.Environment()
    sf = env.load_file(data, name=bundle)
    return version, parts, [(bundle, obj, None) for obj in sf.objects.values() if obj.type.name in ASSET_KINDS["shader"]]


def export_assets(db, work, args, source=None):
    cmd = args.command
    kinds = ASSET_KINDS[cmd]
    all_assets = getattr(args, "all", False)
    parts = None
    if source is not None:
        version, parts, candidates = builtin_shaders(source)
        lib = None
        (work / "game_catalog").mkdir(parents=True, exist_ok=True)
    else:
        lib = Library(db, work)
        version = db.execute("SELECT value FROM metadata WHERE key='version'").fetchone()[0]
        candidates = select_assets(lib, args.target, kinds, args.name, args.id, all_assets)
    output = Output(work, cmd)
    material_shaders = None
    if cmd == "material" and getattr(args, "shader_profile", None):
        from shader_export import MaterialShaders

        material_shaders = MaterialShaders(lib, output, args.shader_profile)
    rig, paths = rig_paths(lib, args.rig) if getattr(args, "rig", None) else (None, {0: ""})
    report = dict(schema="ea.asset_export.v1", command=cmd, target=args.target, name=args.name,
                  id=str(args.id) if args.id is not None else None, rig=rig, exports=[], errors=[], game_version=version)
    if parts:
        report["apk_members"] = parts
    if all_assets:
        report["indexed_bundles"] = len(lib.index)
    lookups = {}
    for bundle, obj, label in candidates:
        if args.id is not None and obj.path_id != args.id:
            continue
        kind = obj.type.name
        entry = dict(bundle=bundle, id=str(obj.path_id), name=label, type=kind)

        def make_pointer(file_id, path_id):
            return pointer_record(lib, bundle, obj.assets_file, file_id, path_id)

        try:
            if args.name:
                label = label if label and kind not in ("MonoBehaviour", "Shader") else asset_name(obj)
                if args.name.casefold() not in (label or "").casefold():
                    continue
                entry["name"] = label
            if cmd == "material":
                data = serialized_fields(obj.read_typetree(), make_pointer)
                entry.update(name=data["m_Name"], shader_status=data["m_Shader"]["status"])
                content = dict(material=entry, fields=data)
                if material_shaders is not None:
                    try:
                        selection = material_shaders.get(data["m_Shader"])
                    except Exception as exc:
                        selection = dict(status="error", error=f"{type(exc).__name__}: {exc}")
                    content["shader_selection"] = entry["shader_selection"] = selection
                    if selection["status"] not in ("exported", "null"):
                        report["errors"].append(dict(entry, error=selection.get("error", selection["status"])))
            elif cmd == "animation":
                data = animation_fields(obj, make_pointer, paths)
                entry.update(name=data["name"], bindings=len(data["bindings"]), events=len(data["events"]),
                             inline_curves=sum(map(len, data["inline_curves"].values())),
                             unresolved_paths=sum(b["path"] is None for b in data["bindings"]))
                content = dict(clip=entry, space="Unity", quaternion_order="xyzw", rig=rig, **data)
            elif cmd == "animator":
                from animator_data import animator_view

                data = serialized_fields(obj.read_typetree(), make_pointer)
                entry["name"] = data["m_Name"]
                content = dict(animator=entry, fields=data)
                if kind == "AnimatorController":
                    content["view"] = animator_view(data)
            elif cmd == "behaviour":
                from nodecanvas import NODECANVAS
                from mono_data import mono_fields, script_lookup

                lookup = lookups.get(obj.assets_file.name)
                if lookup is None:
                    # Keep only the active serialized file alive during bundle-wide selection.
                    lookup = script_lookup(lib, obj.assets_file)
                    lookups = {obj.assets_file.name: lookup}
                result = mono_fields(obj, lookup, assembly=NODECANVAS)
                if result is None or result[1] != "nodecanvas":
                    continue
                data, decoder, script = result
                entry["name"] = data["m_Name"]
                content = dict(behaviour=entry, script=dict(zip(("assembly", "namespace", "class"), script)),
                               fields=serialized_fields(data, make_pointer))
            elif cmd == "shader":
                from shader_export import shader_fields

                content = shader_fields(obj, output, make_pointer, entry)
            stem = f"{cmd}_{slug(entry['name'])[:40]}_{entry['id']}"
            file = output.save(stem, "json", encoded(dict(schema=f"ea.{cmd}.v1", **content)))
        except Exception as exc:
            report["errors"].append(dict(entry, error=f"{type(exc).__name__}: {exc}"))
        else:
            report["exports"].append(dict(entry, files=[file]))
            if len(report["exports"]) <= 12 or len(report["exports"]) % 100 == 0:
                print(f"{entry['name']}: {file['file']}", flush=True)
    dest = output.dir / output.save("manifest", "json", encoded(report))["file"]
    print(f"exports={len(report['exports'])}  errors={len(report['errors'])}\n{dest}")
    if report["errors"]:
        raise ValueError(f"incomplete export, see {dest}; first: {report['errors'][0]['error']}")
    if not report["exports"]:
        raise ValueError(f"no matching {' / '.join(kinds)}; check exact asset path, bundle or filters")
    return dest

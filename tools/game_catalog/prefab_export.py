"""Export prefab nodes and component fields with explicit decode status."""

from base64 import b64encode
from collections import Counter
from functools import lru_cache

from asset_export import pointer_record, serialized_fields
from component_data import read_component
from exports import slug
from library import pointer
from model_export import asset_objects, encoded
from mono_data import mono_fields, script_lookup
from rig_data import prefab


def component_fields(obj, make_pointer, lookup=None):
    script = None
    mono_error = None
    decoded = None
    if obj.type.name == "MonoBehaviour" and lookup:
        try:
            decoded = mono_fields(obj, lookup)
        except Exception as exc:
            mono_error = f"{type(exc).__name__}: {exc}"
    try:
        if decoded is None:
            fields, decoder = read_component(obj)
        else:
            fields, decoder, script = decoded
        fields = serialized_fields(fields, make_pointer)
    except Exception as exc:
        raw = obj.get_raw_data()
        result = dict(status="raw", error=f"{type(exc).__name__}: {exc}",
                      raw_bytes=len(raw), raw_base64=b64encode(raw).decode("ascii"))
        if mono_error:
            result["script_decode_error"] = mono_error
        if obj.type.name == "MonoBehaviour":
            try:
                header = obj.parse_monobehaviour_head()
                result["header"] = dict(
                    m_Name=header.m_Name, m_Enabled=header.m_Enabled,
                    m_GameObject=make_pointer(*pointer(header.m_GameObject)),
                    m_Script=make_pointer(*pointer(header.m_Script)),
                )
            except Exception as exc:
                result["header_error"] = f"{type(exc).__name__}: {exc}"
            else:
                if lookup:
                    try:
                        script = lookup(*pointer(header.m_Script))
                    except Exception:
                        pass
                if script:
                    result["script"] = dict(zip(("assembly", "namespace", "class"), script))
        return result
    unknown = fields.pop("_unknown_ranges", [])
    result = dict(status="partial" if unknown else "decoded", decoder=decoder, fields=fields)
    if unknown:
        result["unknown_ranges"] = unknown
        raw = obj.get_raw_data()
        result.update(raw_bytes=len(raw), raw_base64=b64encode(raw).decode("ascii"))
    if script:
        result["script"] = dict(zip(("assembly", "namespace", "class"), script))
    return result


def prefab_fields(lib, bundle, obj):
    sf = obj.assets_file
    data = prefab(lib, sf, bundle, obj.path_id, include_renderers=False)
    del data["renderers"]
    stats = Counter(decoded=0, partial=0, raw=0, unavailable=0)
    lookup = script_lookup(lib, sf)

    @lru_cache(maxsize=8192)
    def make_pointer(file_id, path_id):
        return pointer_record(lib, bundle, sf, file_id, path_id)

    for node in data["nodes"]:
        go = sf.objects[int(node["game_object"])]
        fields = serialized_fields(go.read_typetree(), make_pointer)
        node["game_object_fields"] = fields
        node["components"] = []
        for slot, entry in enumerate(fields["m_Component"]):
            ref = entry["component"]
            rec = dict(slot=slot, reference=ref, status="unavailable")
            if ref["status"] == "local":
                rec.update(component_fields(sf.objects[int(ref["path_id"])], make_pointer, lookup))
            node["components"].append(rec)
            stats[rec["status"]] += 1
    data.update(schema="ea.prefab.v1", space="Unity", matrix_order="rows", quaternion_order="xyzw")
    return data, dict(stats)


def export_prefabs(lib, target, out, report):
    for bundle, obj in asset_objects(lib, target, ("GameObject",)):
        entry = dict(bundle=bundle, id=str(obj.path_id))
        try:
            data, stats = prefab_fields(lib, bundle, obj)
            name = data["name"]
            stem = f"p_{slug(name)[:44]}_{entry['id']}"
            file = out.save(stem, "prefab.json", encoded(data))
        except Exception as exc:
            report["errors"].append(dict(entry, error=f"{type(exc).__name__}: {exc}"))
        else:
            report["exports"].append(dict(entry, name=name, nodes=len(data["nodes"]), components=stats, files=[file]))
            print(f"{name}: {len(data['nodes'])} nodes, {stats['decoded']} decoded, {stats['partial']} partial, {stats['raw']} raw, "
                  f"{stats['unavailable']} unavailable", flush=True)

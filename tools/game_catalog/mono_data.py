"""Decode verified MonoBehaviour payloads using their MonoScript identities."""

from functools import lru_cache
import re

from component_data import UNITY_PLAYER
from cloth_data import read_bone_cloth
from library import pointer
from nodecanvas import NODECANVAS, NODECANVAS_TYPES, read_nodecanvas
from scene_data import bakery_fields, poi_fields, unknown_range
from story_binary import Reader


NAVMESH = "NavMeshComponents.dll", "UnityEngine.AI"
RENDERING = "Unity.RenderPipelines.Core.Runtime.dll", "UnityEngine.Rendering"
MAGICA = "MagicaCloth.dll", "MagicaCloth"
MODEL_SCRIPTS = {
    ("Assembly-CSharp.dll", "", "EntityComp_CharacterMeshCtrl"),
    ("Assembly-CSharp.dll", "", "Entity_Animal"),
}
MODEL_FOLDERS = {"characters", "npcs", "enemy", "animal", "drone"}
PREFAB_PREFIX = re.compile(rb"assets/res/prefabs/", re.IGNORECASE)


def ptr_value(ptr):
    return dict(m_FileID=ptr[0], m_PathID=ptr[1])


def script_lookup(lib, sf):
    @lru_cache(maxsize=512)
    def resolve(file_id, path_id):
        obj = sf.objects.get(path_id) if file_id == 0 else lib.resolve(sf, (file_id, path_id))
        if obj is None or obj.type.name != "MonoScript":
            return None
        script = obj.read()
        return script.m_AssemblyName, script.m_Namespace, script.m_ClassName

    return resolve


def vector(reader, names="xyz"):
    return dict(zip(names, reader.get(f"{len(names)}f")))


def read_navmesh(kind, r):
    if kind == "NavMeshSurface":
        return dict(m_AgentTypeID=r.i(), m_CollectObjects=r.i(), m_Size=vector(r),
                    m_Center=vector(r), m_LayerMask=dict(m_Bits=r.get("I")[0]),
                    m_UseGeometry=r.i(), m_DefaultArea=r.i(), m_IgnoreNavMeshAgent=r.flag(),
                    m_IgnoreNavMeshObstacle=r.flag(), m_OverrideTileSize=r.flag(), m_TileSize=r.i(),
                    m_OverrideVoxelSize=r.flag(), m_VoxelSize=r.f(), m_BuildHeightMesh=r.flag(),
                    m_NavMeshData=ptr_value(r.ptr()))
    if kind == "NavMeshModifier":
        return dict(m_Area=r.i(), m_OverrideArea=r.flag(), m_IgnoreFromBuild=r.flag(),
                    m_AffectedAgents=[r.i() for _ in range(r.count())])
    return dict(m_AgentTypeID=r.i(), m_StartPoint=vector(r), m_EndPoint=vector(r),
                m_Width=r.f(), m_CostModifier=r.i(), m_Bidirectional=r.flag(),
                m_AutoUpdatePosition=r.flag(), m_Area=r.i())


def read_volume(kind, r):
    if kind == "Volume":
        return dict(isGlobal=r.flag(), priority=r.f(), blendDistance=r.f(), weight=r.f(),
                    sharedProfile=ptr_value(r.ptr()))
    return dict(components=[ptr_value(p) for p in r.refs()])


def read_magica(kind, r):
    if kind.endswith("Collider"):
        fields = dict(isGlobal=r.flag(), center=vector(r))
        if kind == "MagicaSphereCollider":
            fields["radius"] = r.f()
        elif kind == "MagicaCapsuleCollider":
            fields.update(axis=r.i(), length=r.f(), startRadius=r.f(), endRadius=r.f())
        return fields
    fields = dict(main=r.f(), turbulence=r.f(), frequency=r.f(), areaSize=vector(r),
                  areaRadius=r.f(), directionAngleX=r.f(), directionAngleY=r.f(), directionType=r.i())
    fields["attenuation"] = dict(startValue=r.f(), endValue=r.f(), useEndValue=r.flag(),
                                 curveValue=r.f(), useCurveValue=r.flag())
    if kind == "MagicaAreaWind":
        fields.update(shapeType=r.i(), isAddition=r.flag())
    return fields


def model_paths(obj, script):
    """Read authored model paths without assigning a layout to the other fields."""
    if (script not in MODEL_SCRIPTS or obj.assets_file.unity_version != UNITY_PLAYER
            or obj.assets_file.header.endian != "<"):
        return []
    r = Reader.mono(obj)
    body = r.pos
    if script[2] == "Entity_Animal":
        offsets = (body,)
    else:
        # The model controller stores several model entries with variable-sized tails.
        offsets = (match.start() - 4 for match in PREFAB_PREFIX.finditer(r.data, body + 4))
    fields = []
    for offset in offsets:
        if offset % 4:
            continue
        r.pos = offset
        try:
            path = r.text()
        except ValueError:
            continue
        parts = path.casefold().split("/")
        if (len(parts) >= 5 and parts[:3] == ["assets", "res", "prefabs"]
                and parts[3] in MODEL_FOLDERS and parts[-1].endswith(".prefab")
                and all(part not in ("", ".", "..") and part.isprintable() for part in parts)
                and "\\" not in path):
            fields.append((path, offset, r.pos))
    return fields


def read_mono_fields(obj, script):
    if obj.assets_file.unity_version != UNITY_PLAYER:
        return None
    r = Reader.mono(obj)
    assembly, namespace, kind = script
    group = assembly, namespace
    if script in MODEL_SCRIPTS:
        refs = model_paths(obj, script)
        if not refs:
            return None
        fields, unknown = [], []
        for path, offset, end in refs:
            if offset > r.pos:
                unknown.append(unknown_range(r, offset - r.pos))
            fields.append(dict(path=path, offset=offset))
            r.pos = end
        if r.remaining():
            unknown.append(unknown_range(r))
        return dict(model_prefab_paths=fields, _unknown_ranges=unknown), "android_player_model_paths"
    if assembly == NODECANVAS and (namespace, kind) in NODECANVAS_TYPES:
        return read_nodecanvas(kind, r, ptr_value), "nodecanvas"
    if group == NAVMESH and kind in ("NavMeshSurface", "NavMeshModifier", "NavMeshLink"):
        data = read_navmesh(kind, r)
    elif group == RENDERING and kind in ("Volume", "VolumeProfile"):
        data = read_volume(kind, r)
    elif group == MAGICA and kind in ("MagicaSphereCollider", "MagicaCapsuleCollider", "MagicaPlaneCollider",
                                     "MagicaAreaWind", "MagicaDirectionalWind"):
        data = read_magica(kind, r)
    elif group == MAGICA and kind in ("MagicaBoneCloth", "MagicaBoneSpring"):
        data = read_bone_cloth(kind, r, ptr_value)
    elif script == ("BakeryRuntimeAssembly.dll", "", "ftLightmapsStorage"):
        data = bakery_fields(r, ptr_value)
    elif script == ("Assembly-CSharp.dll", "GameLogic", "POIChunkRoot"):
        data = poi_fields(r)
    else:
        return None
    r.end()
    return data, "android_player_script"


def mono_fields(obj, lookup, assembly=None):
    header = obj.parse_monobehaviour_head()
    script = lookup(*pointer(header.m_Script))
    if not script or (assembly and script[0] != assembly):
        return None
    decoded = read_mono_fields(obj, script)
    if decoded is None:
        return None
    fields, decoder = decoded
    return (dict(m_Name=header.m_Name, m_Enabled=header.m_Enabled,
                 m_GameObject=ptr_value(pointer(header.m_GameObject)),
                 m_Script=ptr_value(pointer(header.m_Script)), **fields), decoder, script)

"""TypeTree adjustments for serialized components in the Android player build."""

from functools import lru_cache


COLLIDERS = {"BoxCollider", "CapsuleCollider", "SphereCollider", "MeshCollider"}
RENDERERS = {"MeshRenderer", "SkinnedMeshRenderer", "ParticleSystemRenderer",
             "SpriteRenderer", "TrailRenderer", "LineRenderer"}
CUSTOM_LAYOUTS = COLLIDERS | RENDERERS | {"ParticleSystem", "ReflectionProbe", "LightProbes"}
UNITY_PLAYER = "2020.3.45f1"


@lru_cache(maxsize=None)
def component_tree(class_id, version, kind):
    from UnityPy.helpers.Tpk import get_typetree_node
    from UnityPy.helpers.TypeTreeNode import TypeTreeNode

    root = get_typetree_node(class_id, version)

    def with_children(node, children):
        return TypeTreeNode(node.m_Level, node.m_Type, node.m_Name, node.m_ByteSize,
                            node.m_Version, children, m_MetaFlag=node.m_MetaFlag)

    def insert(children, before, fields):
        i = next(i for i, member in enumerate(children) if member.m_Name == before)
        level = children[i].m_Level
        children[i:i] = [TypeTreeNode(level, type_, name, size, 1, [], m_MetaFlag=0)
                         for type_, name, size in fields]

    children = list(root.m_Children)
    if kind in COLLIDERS:
        after_enabled = next(i for i, member in enumerate(children) if member.m_Name == "m_Enabled") + 1
        insert(children, children[after_enabled].m_Name, [("int", "m_ColliderType", 4)])
    elif kind in RENDERERS:
        insert(children, "m_MotionVectors", [("bool", name, 1) for name in (
            "m_UsedWithDynamicReflection", "m_UsedWithDistortion", "m_UsedWithSmokeDepth",
            "m_UsedShadingRateLowLevel")])
        insert(children, "m_RenderingLayerMask", [("unsigned int", "m_RenderLayer", 4)])
    elif kind == "ParticleSystem":
        i = next(i for i, member in enumerate(children) if member.m_Name == "TrailModule")
        trail = list(children[i].m_Children)
        insert(trail, "worldSpace", [("bool", "localAlignment", 1)])
        children[i] = with_children(children[i], trail)
    return with_children(root, children)


def read_component(obj):
    kind = obj.type.name
    if (kind not in CUSTOM_LAYOUTS or (obj.serialized_type and obj.serialized_type.node)
            or obj.assets_file.unity_version != UNITY_PLAYER or obj.assets_file.header.endian != "<"):
        return obj.read_typetree(), "typetree"

    if kind == "LightProbes":
        from scene_data import light_probes

        return light_probes(obj), "android_player_light_probes"
    if kind == "ReflectionProbe":
        from scene_data import reflection_probe

        return reflection_probe(obj), "android_player_reflection_probe"
    fields = obj.read_typetree(nodes=component_tree(obj.class_id, obj.version, kind))
    owner = fields["m_GameObject"]
    game_object = obj.assets_file.objects.get(owner["m_PathID"])
    if owner["m_FileID"] or game_object is None or game_object.type.name != "GameObject":
        raise ValueError("invalid component GameObject reference")
    return fields, "android_player_typetree"

"""Serialization layouts for lighting and map components in the Android build."""

from base64 import b64encode

from story_binary import Reader


def unknown_range(r, size=None):
    offset = r.pos
    raw = r.take(r.remaining() if size is None else size)
    return dict(offset=offset, bytes=len(raw), base64=b64encode(raw).decode("ascii"))


def reflection_probe(obj):
    from UnityPy.helpers.TypeTreeHelper import read_typetree
    from UnityPy.streams import EndianBinaryReader

    raw = obj.get_raw_data()
    if len(raw) != 360:
        raise ValueError("unexpected Android ReflectionProbe size")
    base = raw[:64] + raw[68:120] + raw[336:]
    fields = read_typetree(obj._get_typetree_node(), EndianBinaryReader(base, endian="<"),
                           assetsfile=obj.assets_file, as_dict=True, byte_size=len(base))
    r = Reader(raw, 120)
    fields["player_sh_coefficients"] = [r.get("27f"), r.get("27f")]
    fields["_unknown_ranges"] = [unknown_range(Reader(raw, 64), 4)]
    return fields


def light_probes(obj):
    r = Reader(obj.get_raw_data())
    name = r.text()
    header = unknown_range(r, 48)
    count, position_count = r.get("2I")
    if count != position_count or r.remaining() != count * 168 + 12:
        raise ValueError("invalid LightProbes sample directory")
    positions = [r.get("3f") for _ in range(count)]
    extra = unknown_range(r, 4)
    if r.get("I")[0] != count:
        raise ValueError("inconsistent LightProbes coefficient count")
    sh = [r.get("27f") for _ in range(count)]
    if r.get("I")[0] != count:
        raise ValueError("inconsistent LightProbes occlusion count")
    occlusion = [r.get("12I") for _ in range(count)]
    r.end()
    return dict(m_Name=name, samples=count, positions=positions, sh_coefficients=sh,
                occlusion_words=occlusion, _unknown_ranges=[header, extra])


def bakery_fields(r, ref):
    def refs():
        return [ref(p) for p in r.refs()]

    def ints():
        return [r.i() for _ in range(r.count())]

    def offsets():
        return [r.get("4f") for _ in range(r.count(16))]

    data = {key: refs() for key in ("maps", "masks", "dirMaps", "rnmMaps0", "rnmMaps1", "rnmMaps2")}
    data["mapsMode"] = ints()
    data.update(bakedRenderers=refs(), bakedIDs=ints(), bakedScaleOffset=offsets(), bakedVertexColorMesh=refs(),
                nonBakedRenderers=refs(), bakedLights=refs(), bakedLightChannels=ints(), bakedRenderersTerrain=refs(),
                bakedIDsTerrain=ints(), bakedScaleOffsetTerrain=offsets(),
                bakedLightProbesPaths=[r.text() for _ in range(r.count())])
    if r.count():
        r.pos -= 4
        data["_unknown_ranges"] = [unknown_range(r)]
        return data
    data.update(bakedObbs=[], assetList=[r.text() for _ in range(r.count())],
                uvOverlapAssetList=ints(), idremap=ints(), usesRealtimeGI=r.flag(),
                emptyDirectionTex=ref(r.ptr()), anyVolumes=r.flag(), compressedVolumes=r.flag())
    return data


def poi_fields(r):
    def bounds():
        return dict(m_AABB=dict(m_Center=r.vec(), m_Extent=r.vec()), m_EulerY=r.f())

    data = dict(m_streamingPath=r.text(), m_streamingOrientedBounds=bounds(), m_hlodDistance=r.f(),
                m_subEnvironmentCachedTime=r.f(), m_hlodUnloadOrientedBoundsList=[bounds() for _ in range(r.count(28))])
    if r.count():
        r.pos -= 4
        data["_unknown_ranges"] = [unknown_range(r)]
    else:
        data["m_poiSubEnvironments"] = []
    return data

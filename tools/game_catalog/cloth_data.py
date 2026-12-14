"""Read the game's serialized MagicaCloth bone components and ClothParams."""

from scene_data import unknown_range


# In declaration order. bool fields align to the next field's storage boundary.
CLOTH_PARAMS = """
i algorithm
c radius mass
b useGravity
c gravity
v gravityDirection
b useDrag
c drag
b useMaxVelocity
c maxVelocity
p influenceTarget
f maxMoveSpeed maxRotationSpeed
c worldMoveInfluence worldRotationInfluence
f massInfluence
c depthInfluence
f windInfluence windRandomScale windSynchronization
b useDistanceDisable
p disableReferenceObject
f disableDistance disableFadeDistance
b useResetTeleport
f teleportDistance teleportRotation
i teleportMode
f resetStabilizationTime
b useClampDistanceRatio
f clampDistanceMinRatio clampDistanceMaxRatio clampDistanceVelocityInfluence
b useClampPositionLength
c clampPositionLength
f clampPositionRatioX clampPositionRatioY clampPositionRatioZ clampPositionVelocityInfluence
b useClampRotation
c clampRotationAngle clampRotationAngle2
f clampRotationVelocityLimit clampRotationVelocityInfluence restoreDistanceVelocityInfluence
c structDistanceStiffness
b useBendDistance
i bendDistanceMaxCount
c bendDistanceStiffness
b useNearDistance
i nearDistanceMaxCount
f nearDistanceMaxDepth
c nearDistanceLength nearDistanceStiffness
b useRestoreRotation
c restoreRotation restoreRotation2
f restoreRotationVelocityInfluence restoreRotationVelocityInfluence2
b useSpring
f springPower springRadius springScaleX springScaleY springScaleZ springIntensity
c springDirectionAtten springDistanceAtten
i adjustMode
f adjustRotationPower
b useTriangleBend
c triangleBend triangleBend2
b useTwistCorrection
f twistRecoveryPower
b useVolume
f maxVolumeLength
c volumeStretchStiffness volumeShearStiffness
b useCollision
f friction staticFriction
b usePenetration
i penetrationMode penetrationAxis
f penetrationMaxDepth
c penetrationConnectDistance penetrationDistance penetrationRadius
b useLineAvarageRotation useFixedNonRotation
i changeSet
""".strip().splitlines()


def cloth_params(r, ref):
    def boolean():
        value = r.get("B")[0]
        if value > 1:
            raise ValueError("invalid ClothParams boolean")
        return bool(value)

    def bezier():
        start, end = r.get("2f")
        use_end = boolean()
        r.align()
        curve = r.f()
        use_curve = boolean()
        r.align()
        return dict(startValue=start, endValue=end, useEndValue=use_end, curveValue=curve, useCurveValue=use_curve)

    def pointer():
        return ref(r.ptr())

    start = r.pos
    data = {}
    readers = dict(i=r.i, c=bezier, b=boolean, v=r.vec, p=pointer, f=r.f)
    for row in CLOTH_PARAMS:
        kind, *names = row.split()
        if kind != "b":
            r.align()
        for name in names:
            data[name] = readers[kind]()
    if r.pos - start != 804 or data["algorithm"] not in (0, 1):
        raise ValueError("unexpected MagicaCloth ClothParams layout")
    return data


def read_bone_cloth(kind, r, ref):
    def refs():
        return [ref(p) for p in r.refs()]

    def named_ref(name):
        return {name: ref(r.ptr()), name + "Hash": r.i(), name + "Version": r.i()}

    data = dict(isCalcPersistent=r.flag(), dataHash=r.i(), dataVersion=r.i(),
                teamData=dict(colliderList=refs(), penetrationIgnoreColliderList=refs(), mergeAvatarCollider=r.flag()),
                userBlendWeight=r.f(), updateMode=r.i(), cullingMode=r.i(), skinningMode=r.i(), calcHalfFrame=r.flag())
    data["clothParams"] = cloth_params(r, ref)
    count = r.count()
    if count != 23:
        raise ValueError(f"unexpected MagicaCloth parameter-hash count {count}")
    data["clothParamDataHashList"] = list(r.get(f"{count}i"))
    tail_start = r.pos
    try:
        tail = named_ref("clothData")
        tail.update(named_ref("clothSelection"))
        tail["cullRendererList"] = refs()
        tail.update(named_ref("meshData"))
        tail["clothTarget"] = dict(rootList=refs(), connection=r.i(), sameSurfaceAngle=r.f())
        transforms = refs()
        tail["useTransformList"] = transforms
        for name, fmt, stride in (("useTransformPositionList", "3f", 12), ("useTransformRotationList", "4f", 16),
                                  ("useTransformScaleList", "3f", 12)):
            n = r.count(stride)
            if n != len(transforms):
                raise ValueError(f"MagicaCloth {name} count disagrees with Transform list")
            tail[name] = [r.get(fmt) for _ in range(n)]
        if kind == "MagicaBoneCloth" and r.remaining() == 4:
            tail["refreshComp"] = r.flag()
    except ValueError:
        r.pos = tail_start
    else:
        data.update(tail)
    if r.remaining():
        data["_unknown_ranges"] = [unknown_range(r)]
    return data

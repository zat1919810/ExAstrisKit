"""Decode this game's Unity AnimationClip layout without resampling its curves."""

import math
import struct

from story_binary import Reader, extended


TRANSFORM = {1: ("position", 3), 2: ("rotation", 4), 3: ("scale", 3), 4: ("euler", 3)}
INLINE = ("m_RotationCurves", "m_CompressedRotationCurves", "m_EulerCurves",
          "m_PositionCurves", "m_ScaleCurves", "m_FloatCurves", "m_PPtrCurves")
CLIP_FLAGS = (
    "mirror", "loop_time", "loop_blend", "loop_blend_orientation", "loop_blend_position_y",
    "loop_blend_position_xz", "start_at_origin", "keep_original_orientation",
    "keep_original_position_y", "keep_original_position_xz", "height_from_feet",
)


class ClipReader(Reader):
    def array(self, stride):
        return self.take(self.i() * stride)

    def flags(self, count):
        values = self.get(f"{count}B")
        self.align()
        if any(x > 1 for x in values):
            raise ValueError(f"invalid animation flags at {self.pos}")
        return [bool(x) for x in values]


def read_streamed(data, component_count):
    tracks = [[] for _ in range(component_count)]
    r = ClipReader(data)
    previous_time = -math.inf
    while r.remaining():
        time, count = r.get("fi")
        if math.isnan(time) or time <= previous_time or not 0 <= count <= min(component_count, r.remaining() // 20):
            raise ValueError(f"invalid StreamedClip frame at {r.pos - 8}")
        previous_time = time
        if math.isinf(time) and (count or r.remaining()):
            raise ValueError("unexpected StreamedClip terminator")
        for _ in range(count):
            index, *coefficients = r.get("i4f")
            if not 0 <= index < component_count:
                raise ValueError(f"invalid StreamedClip component {index}")
            keys = tracks[index]
            timestamp = extended(time)
            if keys and keys[-1][0] == timestamp:
                raise ValueError(f"duplicate StreamedClip key for component {index}")
            keys.append([timestamp, *(extended(v) for v in coefficients)])
    return tracks


def read_storage(r):
    streamed_data = r.array(4)
    streamed_count = r.get("I")[0]
    frames, dense_count, rate, begin = r.get("iIff")
    float_data = r.array(4)
    acl_type = r.i()
    if acl_type not in (0, 16):
        raise ValueError(f"unsupported DenseClip ACL type {acl_type}")
    dense_header = dict(zip(("position", "rotation", "euler", "scale", "float"), r.get("5i")))
    factors = dict(zip(("euler", "position", "scale", "float"), r.get("4f")))
    factors["rotation"] = 1.0
    dense_data = r.array(1)
    r.align()
    constants = [extended(v) for (v,) in struct.iter_unpack("<f", r.array(4))]
    if not all(math.isfinite(v) and v >= 0 for v in factors.values()):
        raise ValueError("invalid ACL factors")
    if not math.isfinite(rate) or not math.isfinite(begin) or frames < 0 or dense_count and (not frames or rate <= 0):
        raise ValueError("invalid DenseClip sample grid")
    samples = frames * dense_count
    if acl_type == 0:
        if len(float_data) != samples * 4 or dense_data:
            raise ValueError("float DenseClip sample count disagrees with its grid")
        dense_data = float_data
    else:
        expected = samples * 2
        if float_data or (len(dense_data) != expected and (
            expected % 4 != 2 or len(dense_data) != expected + 2 or any(dense_data[expected:])
        )):
            raise ValueError("ACL sample byte count does not match frame and component counts")
        dense_data = dense_data[:expected]
    dense = dict(count=dense_count, frames=frames, rate=rate, begin=begin, acl_type=acl_type,
                 header_counts=dense_header, factors=factors)
    return streamed_data, streamed_count, dense_data, dense, constants


def read_bindings(r, counts, make_pointer, paths):
    bindings = []
    offset = 0
    stop = 0
    storage = None
    segments = iter(zip(("streamed", "dense", "constant"), counts))
    for _ in range(r.count(24)):
        path_hash, attribute = r.get("II")
        script = make_pointer(*r.ptr())
        class_id = r.i()
        custom_type, is_pointer = r.get("BB")
        r.align()
        if is_pointer > 1:
            raise ValueError("invalid animation PPtr binding flag")
        kind, dimension = TRANSFORM.get(attribute, ("float", 1)) if class_id == 4 and not is_pointer else ("float", 1)
        while offset == stop:
            segment = next(segments, None)
            if segment is None:
                raise ValueError("more animation bindings than stored components")
            storage, size = segment
            start = stop
            stop += size
        if offset + dimension > stop:
            raise ValueError("animation binding crosses a storage boundary")
        bindings.append(dict(
            path_hash=path_hash, path=paths.get(path_hash), attribute=attribute, class_id=class_id,
            script=script, custom_type=custom_type, is_pptr=bool(is_pointer), kind=kind, dimension=dimension,
            storage=storage, offset=offset-start,
        ))
        offset += dimension
    if offset != sum(counts):
        raise ValueError(f"animation bindings cover {offset} of {sum(counts)} stored components")
    return bindings


def inline_curves(r, fields, read_inline):
    result = {}
    for field in fields:
        count = r.i()
        if count:
            if count < 0 or read_inline is None:
                raise ValueError(f"unsupported inline animation curves: {field}")
            r.pos -= 4
            result[field] = read_inline(field, r)
    return result


def read_animation(raw, make_pointer, paths, read_inline=None):
    r = ClipReader(raw)
    name = r.text()
    legacy, compressed, high_quality = r.flags(3)
    inline = inline_curves(r, INLINE[:2], read_inline)
    acl_type = r.i()
    if acl_type not in (0, 16):
        raise ValueError(f"unsupported AnimationClip ACL type {acl_type}")
    inline.update(inline_curves(r, INLINE[2:], read_inline))
    rate, wrap = r.get("fi")
    bounds = [extended(v) for v in r.get("6f")]
    muscle_size = r.get("I")[0]
    # HumanPose: root xform, look-at values, IK goals, two hand poses, DOF arrays.
    r.take(68)
    r.array(64)
    for _ in range(2):
        r.take(40)
        r.array(4)
        r.take(16)
    r.array(4)
    r.array(12)
    r.take(172)  # Four xforms plus the average speed.
    streamed_data, streamed_count, dense_data, dense, constants = read_storage(r)
    start, stop = r.get("2f")
    if not all(map(math.isfinite, (rate, start, stop))) or rate < 0 or start > stop:
        raise ValueError("invalid AnimationClip timing")
    r.take(16)
    r.array(4)
    r.array(8)
    r.array(4)
    flags = dict(zip(CLIP_FLAGS, r.flags(len(CLIP_FLAGS))))
    counts = (streamed_count, dense["count"], len(constants))
    if streamed_count > min(100000, r.remaining() // 24 * 4):
        raise ValueError("invalid StreamedClip component count")
    bindings = read_bindings(r, counts, make_pointer, paths)
    pptr_mapping = [make_pointer(*r.ptr()) for _ in range(r.count(12))]
    root_transform, motion_float = r.flags(2)
    events = []
    for _ in range(r.count(36)):
        time = extended(r.f())
        function, text = r.text(), r.text()
        obj = make_pointer(*r.ptr())
        events.append(dict(time=time, function=function, data=text, object=obj, float=extended(r.f()),
                           integer=r.i(), message_options=r.i()))
    r.align()
    r.end()
    components = [
        dense["factors"][b["kind"]]
        for b in bindings if b["storage"] == "dense" for _ in range(b["dimension"])
    ]
    if components and dense["acl_type"] == 16:
        row = struct.Struct(f"<{dense['count']}H")
        dense["samples"] = [
            [(code - 32768) / 32767 * factor for code, factor in zip(codes, components)]
            for codes in row.iter_unpack(dense_data)
        ]
    elif components:
        row = struct.Struct(f"<{dense['count']}f")
        dense["samples"] = [[extended(value) for value in values] for values in row.iter_unpack(dense_data)]
    else:
        dense["samples"] = []
    return dict(
        name=name, start=start, stop=stop, rate=rate, wrap_mode=wrap, bounds=bounds,
        flags=dict(flags, legacy=legacy, compressed=compressed, high_quality=high_quality,
                   root_transform=root_transform, motion_float=motion_float),
        acl_type=acl_type, muscle_clip_size=muscle_size, inline_curves=inline,
        bindings=bindings, pptr_mapping=pptr_mapping, events=events,
        streamed=read_streamed(streamed_data, streamed_count), dense=dense, constant=constants,
    )

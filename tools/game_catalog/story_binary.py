"""Little-endian, bounded readers for the serialized scene format in this build."""

import math
import struct


class Reader:
    def __init__(self, data, offset=0):
        self.data = data
        self.pos = offset

    @classmethod
    def mono(cls, obj):
        if obj.type.name != "MonoBehaviour" or obj.assets_file.header.endian != "<":
            raise ValueError("expected little-endian MonoBehaviour")
        r = cls(obj.get_raw_data(), 28)
        r.text()
        return r

    def remaining(self):
        return len(self.data) - self.pos

    def take(self, size):
        if not 0 <= size <= self.remaining():
            raise ValueError(f"invalid field size {size} at {self.pos}")
        start = self.pos
        self.pos += size
        return memoryview(self.data)[start:self.pos]

    def align(self):
        self.take(-self.pos % 4)

    def end(self):
        if self.remaining():
            raise ValueError(f"{self.remaining()} unparsed bytes at {self.pos}")

    def get(self, fmt):
        fmt = "<" + fmt
        size = struct.calcsize(fmt)
        if size > self.remaining():
            raise ValueError(f"truncated {fmt} at {self.pos}")
        vals = struct.unpack_from(fmt, self.data, self.pos)
        self.pos += size
        return vals

    def i(self):
        return self.get("i")[0]

    def f(self):
        return self.get("f")[0]

    def d(self):
        return self.get("d")[0]

    def ptr(self):
        return self.get("iq")

    def vec(self):
        return list(self.get("3f"))

    def flag(self):
        v = self.i()
        if v not in (0, 1):
            raise ValueError(f"invalid flag at {self.pos-4}: {v}")
        return bool(v)

    def count(self, stride=4):
        n = self.i()
        if not 0 <= n <= min(100000, self.remaining() // stride):
            raise ValueError(f"invalid count {n} at {self.pos-4}")
        return n

    def text(self):
        n = self.i()
        aligned = (n + 3) & ~3
        if n < 0 or aligned > self.remaining():
            raise ValueError(f"invalid string length {n} at {self.pos-4}")
        start = self.pos
        self.pos += aligned
        return self.data[start : start + n].decode("utf-8")

    def refs(self):
        return [self.ptr() for _ in range(self.count(12))]

    def floats(self):
        return list(self.get(f"{self.count()}f"))

    def curve(self):
        keys = []
        for _ in range(self.count(28)):
            t, v, ins, outs, weighted, iw, ow = self.get("4fi2f")
            if not math.isfinite(t) or not math.isfinite(v):
                raise ValueError("invalid curve key")
            keys.append([t, v, extended(ins), extended(outs), weighted, iw, ow])
        return dict(keys=keys, pre=self.i(), post=self.i(), rotation_order=self.i())


def extended(v):
    if math.isnan(v):
        raise ValueError("unexpected NaN")
    if math.isinf(v):
        return "+inf" if v > 0 else "-inf"
    return v


def timeline(r):
    version = r.i()
    roots = r.refs()
    fixed = r.d()
    fps = r.f()
    preview = r.flag()
    mode = r.i()
    marker = r.ptr()
    r.end()
    if version != 0 or not 0 < fps <= 1000 or mode not in (0, 1) or not math.isfinite(fixed):
        raise ValueError("unexpected TimelineAsset layout")
    return dict(fps=fps, fixed_duration=fixed, duration_mode=mode, scene_preview=preview), roots, marker


def clip(r, track_id, fps):
    v, start, clip_in, file_id, path_id, duration, scale, parent_file, parent_id = r.get("iddiqddiq")
    if v != 1 or (parent_file, parent_id) != (0, track_id) or not path_id:
        raise ValueError(f"bad clip version, asset or parent at {r.pos}")
    if duration < 0 or scale <= 0 or not all(map(math.isfinite, (start, clip_in, duration, scale))):
        raise ValueError("bad clip timing")
    data = dict(
        start=start,
        end=start + duration,
        duration=duration,
        clip_in=clip_in,
        speed=scale,
        start_frame=start * fps,
        end_frame=(start + duration) * fps,
        ease_in=r.d(),
        ease_out=r.d(),
        blend_in=r.d(),
        blend_out=r.d(),
        mix_in=r.curve(),
        mix_out=r.curve(),
        blend_in_mode=r.i(),
        blend_out_mode=r.i(),
        parameters=[r.text() for _ in range(r.count())],
    )
    curves = r.ptr()
    data.update(
        recordable=r.flag(),
        post_mode=r.i(),
        pre_mode=r.i(),
        post_time=extended(r.d()),
        pre_time=extended(r.d()),
        display=r.text(),
    )
    return data, (file_id, path_id), curves


def animation_track(r, ref):
    return dict(
        infinite_pre=r.i(),
        infinite_post=r.i(),
        infinite_position=r.vec(),
        infinite_euler=r.vec(),
        infinite_time_offset=r.d(),
        remove_offset=r.flag(),
        foot_ik=r.flag(),
        loop=r.i(),
        match_fields=r.i(),
        position=r.vec(),
        euler=r.vec(),
        mask=ref(r.ptr()),
        apply_mask=r.flag(),
        track_offset=r.i(),
        infinite_clip=ref(r.ptr()),
        legacy_clip_rotation=r.get("4f"),
        legacy_rotation=r.get("4f"),
        legacy_apply_offsets=r.flag(),
    )


def payload(kind, r, ref, exposed):
    """Read the behaviour, not just a clip's name. Unknown types stay opaque."""
    if kind == "FaceClip":
        data = dict(
            weight=r.f(),
            base_weight=r.f(),
            base_animation=ref(r.ptr()),
            loop=r.flag(),
            release_time_control=r.flag(),
            speed=r.f(),
            brows=r.floats(),
            eyes=r.floats(),
            mouth=r.floats(),
        )
    elif kind == "BlinkClip":
        data = dict(weight=r.f(), eye_close=r.curve())
    elif kind == "LipClip":
        data = dict(weight=r.f(), happiness=r.f(), lip_curves=ref(r.ptr()))
    elif kind == "LookAtClip":
        data = dict(
            weight=r.f(),
            target=exposed(r.text(), r.ptr()),
            head=r.f(),
            neck=r.f(),
            spine=r.f(),
            use_lip_curves=r.flag(),
            lip_curves=ref(r.ptr()),
            lip_weight=r.f(),
        )
    elif kind == "EyeDartClip":
        data = dict(
            weight=r.f(),
            eye_x=r.f(),
            eye_y=r.f(),
            x_offset=r.f(),
            horizontal=r.get("2f"),
            vertical=r.get("2f"),
            custom=r.flag(),
            custom_weight=r.f(),
            custom_loop=r.flag(),
            custom_x=r.curve(),
            custom_y=r.curve(),
            use_lip_curves=r.flag(),
            lip_weight=r.f(),
            lip_curves=ref(r.ptr()),
            lip_loop=r.flag(),
        )
    elif kind == "BodyClip":
        data = dict(
            weight=r.f(),
            mode=r.i(),
            animation=ref(r.ptr()),
            loop=r.flag(),
            release_time_control=r.flag(),
            blend_space=ref(r.ptr()),
            blend_threshold=r.f(),
        )
    elif kind in ("UpperBodyClip", "HeadClip"):
        data = dict(
            weight=r.f(),
            animation=ref(r.ptr()),
            loop=r.flag(),
            release_time_control=r.flag(),
            speed=r.f(),
        )
    elif kind == "AnimationPlayableAsset":
        data = dict(
            animation=ref(r.ptr()),
            position=r.vec(),
            euler=r.vec(),
            use_track_match=r.flag(),
            match_fields=r.i(),
            remove_start_offset=r.flag(),
            apply_foot_ik=r.flag(),
            loop=r.i(),
            version=r.i(),
            legacy_rotation=r.get("4f"),
        )
    elif kind == "AudioClip":
        data = dict(event=r.text(), dont_stop=r.flag())
    elif kind == "SubtitileClip":
        data = dict(
            speaker_key=r.text(),
            speaker_id=r.i(),
            key=r.text(),
            color=r.get("4f"),
            font_size=r.i(),
            alien=r.flag(),
        )
    elif kind == "TransformClip":
        data = dict(
            position_mode=r.i(),
            point=exposed(r.text(), r.ptr()),
            path=exposed(r.text(), r.ptr()),
            path_t=r.f(),
            offset=r.vec(),
            euler=r.vec(),
            ignore_y=r.flag(),
            direction_mode=r.i(),
            direction_path=exposed(r.text(), r.ptr()),
            direction_t=r.f(),
            target=exposed(r.text(), r.ptr()),
            target_offset=r.vec(),
        )
    elif kind == "ControlPlayableAsset":
        data = dict(
            source=exposed(r.text(), r.ptr()),
            prefab=ref(r.ptr()),
            update_particle=r.flag(),
            seed=r.get("I")[0],
            update_director=r.flag(),
            update_time_control=r.flag(),
            search_hierarchy=r.flag(),
            active=r.flag(),
            cross_link_age=r.i(),
            post_playback=r.i(),
        )
    elif kind == "PlayCutsceneVideoClip":
        data = dict(path=r.text(), path_jp=r.text())
    elif kind == "ActivationPlayableAsset":
        data = {}
    else:
        return {"opaque_bytes": r.remaining()}
    r.end()
    return data


# EffectAuxiliaryInfoEx and the numeric EffectAuxiliaryType values from this build.
AUX = {
    3: ("HookEffect", {"ControlTrack"}),
    4: ("HookEffectAnim", {"AnimationTrack"}),
    10: ("IsolatePrefabAnim", {"AnimationTrack"}),
    11: ("IsolatePrefabObj", {"ActivationTrack"}),
    12: ("IsolateEffectObj", {"ControlTrack"}),
    13: ("IsolateEffectAnim", {"AnimationTrack"}),
    14: (
        "Face_Body_Anim",
        {"BodyTrack", "HeadTrack", "UpperBodyTrack", "FaceTrack", "LipTrack", "BlinkTrack"},
    ),
    15: ("LookAtComp", {"EyeDartTrack", "LookAtTrack"}),
    16: ("TransformObj", {"TransformTrack"}),
}


def scene_info(r, did):
    if r.ptr() != (0, did):
        raise ValueError("CutSceneInfo does not point to the director")
    flags = dict(
        use_once=r.flag(),
        effect_children=[r.text() for _ in range(r.count())],
        effect_meshes=[r.text() for _ in range(r.count())],
        fade=r.i(),
        vignette=r.i(),
    )
    r.ptr()  # blenderSettings
    flags.update(force_play=r.flag(), wait_load=r.flag(), designer_cg=r.flag())
    bindings = []
    for _ in range(r.count(72)):
        index, code, empty = r.i(), r.i(), r.flag()
        entry = dict(
            index=index,
            code=code,
            kind=AUX.get(code, ("unknown",))[0],
            empty=empty,
            name=r.text(),
            prefab=r.text(),
            hook_type=r.i(),
            hook_parent=r.text(),
            position=r.vec(),
            rotation=r.vec(),
            scale=r.vec(),
            instance=r.i(),
            hook_index=r.i(),
            hook_path=r.text(),
        )
        bindings.append(entry)
    # Only the prefix through m_sortedMarkerList is decoded; the tail has camera/editor fields.
    return flags, bindings, r.refs()


def marker(r):
    data = dict(
        time=r.d(),
        codes=[r.i() for _ in range(r.count())],
        parameter=r.text(),
        position=r.vec(),
        rotation=r.vec(),
        delta_position=r.vec(),
    )
    r.end()
    return data

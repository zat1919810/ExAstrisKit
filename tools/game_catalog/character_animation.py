"""Bind decoded Unity Transform curves to nodes of an assembled glTF model."""

from bisect import bisect_right
from collections import Counter
import math
import struct
import zlib

from asset_export import animation_fields, pointer_record
from mesh_formats import gltf_rotation, normalized_rotation
from model_export import asset_objects
from rig_data import PTR


ROTATION_ORDERS = ('xyz', 'xzy', 'yzx', 'yxz', 'zxy', 'zyx')
TARGET_PATH = dict(position='translation', rotation='rotation', scale='scale', euler='rotation')
INLINE_TRANSFORMS = {'m_RotationCurves', 'm_CompressedRotationCurves', 'm_EulerCurves',
                     'm_PositionCurves', 'm_ScaleCurves'}
FLOAT_MAX = 3.4028234663852886e38


def animation_selector(selection):
    target, sep, path_id = selection.rpartition('#')
    digits = path_id.removeprefix('-')
    if sep and target and digits.isascii() and digits.isdigit():
        return target, int(path_id)
    return selection, None


def load_clips(lib, selections, report):
    clips = {}
    seen = set()
    for selection in dict.fromkeys(selections):
        target, path_id = animation_selector(selection)
        try:
            sources = [(bundle, obj) for bundle, obj in asset_objects(lib, target, ('AnimationClip',))
                       if path_id is None or obj.path_id == path_id]
            if not sources:
                raise ValueError('selection identifies no AnimationClip')
        except Exception as exc:
            report['errors'].append(dict(animation=selection, error=f'{type(exc).__name__}: {exc}'))
            continue
        for bundle, obj in sources:
            key = (bundle, str(obj.path_id))
            if key in seen:
                continue
            seen.add(key)
            ref = dict(bundle=bundle, id=key[1], selection=selection)
            try:
                def make_pointer(file_id, pid):
                    return pointer_record(lib, bundle, obj.assets_file, file_id, pid)

                clip = animation_fields(obj, make_pointer, {})
                clips[key] = (dict(ref, name=clip['name']), clip)
            except Exception as exc:
                report['errors'].append(dict(animation=ref, error=f'{type(exc).__name__}: {exc}'))
    return clips


def animation_roots(sf, tree):
    owners = set()
    for obj in sf.objects.values():
        if obj.type.name in ('Animator', 'Animation'):
            file_id, go = PTR.unpack_from(obj.get_raw_data())
            if not file_id:
                owners.add(str(go))
    nodes = tree['nodes']
    indices = {node['id']: index for index, node in enumerate(nodes)}
    roots = set(tree['roots']) | {node['id'] for node in nodes if node['game_object'] in owners}
    result = []
    for root in sorted(roots, key=indices.__getitem__):
        paths = {root: ''}
        matches = {0: indices[root]}
        for index in range(indices[root] + 1, len(nodes)):
            node = nodes[index]
            if node['parent'] in paths:
                parent = paths[node['parent']]
                path = f"{parent}/{node['name']}" if parent else node['name']
                paths[node['id']] = path
                key = zlib.crc32(path.encode('utf-8', 'surrogateescape'))
                matches[key] = None if key in matches else index
        result.append((root, matches))
    return result


def float32(value):
    return struct.unpack('<f', struct.pack('<f', value))[0]


def sample_times(start, stop, *sources):
    # Round to the accessor's precision before merging close end and source keys.
    pairs = {float32(t - start): t for source in sources for t in source if start < t < stop}
    pairs.update({0.: start, float32(stop - start): stop})
    return sorted(pairs.items())


def euler_quaternion(values, order):
    # Unity's serialized order is the order of rotations about fixed axes.
    x, y, z, w = 0., 0., 0., 1.
    for axis in ROTATION_ORDERS[order]:
        index = 'xyz'.index(axis)
        half = math.radians(values[index]) / 2
        s, c = math.sin(half), math.cos(half)
        if axis == 'x':
            x, y, z, w = c*x + s*w, c*y - s*z, c*z + s*y, c*w - s*x
        elif axis == 'y':
            x, y, z, w = c*x + s*z, c*y + s*w, c*z - s*x, c*w - s*y
        else:
            x, y, z, w = c*x - s*y, c*y + s*x, c*z + s*w, c*w - s*z
    return x, y, z, w


def stream_columns(clip, offset, width):
    result = []
    for column in clip['streamed'][offset:offset + width]:
        # The initial float.MinValue entry is a guard, outside the playback interval.
        keys = [key for key in column if key[0] > -FLOAT_MAX]
        if not keys and column:
            keys = [[clip['start'], 0., 0., 0., column[0][-1]]]
        if not keys or not all(map(math.isfinite, (x for key in keys for x in key))):
            raise ValueError('missing or non-finite streamed curve keys')
        result.append(([key[0] for key in keys], keys))
    return result


def stream_value(times, keys, time):
    index = max(0, bisect_right(times, time) - 1)
    t, a, b, c, d = keys[index]
    # Clamp outside real keys and take the right-side value at a discontinuity.
    delta = max(0., time - t) if index + 1 < len(times) else 0.
    return ((a * delta + b) * delta + c) * delta + d


def dense_value(times, samples, start, stop, rotation, time):
    right = bisect_right(times, time)
    if right == 0:
        return samples[0][start:stop]
    a = samples[right - 1][start:stop]
    if right == len(times) or time == times[right - 1]:
        return a
    b = samples[right][start:stop]
    if rotation and sum(x*y for x, y in zip(a, b)) < 0:
        b = [-x for x in b]
    fraction = (time - times[right - 1]) / (times[right] - times[right - 1])
    return [x + (y - x) * fraction for x, y in zip(a, b)]


def bake_track(clip, binding, dense_times, dense_keys, stream_grid, endpoints, *, unity_space=False):
    storage, offset, width, kind = (binding[k] for k in ('storage', 'offset', 'dimension', 'kind'))
    end = offset + width
    mode = 'LINEAR'
    if storage == 'constant':
        times = endpoints
        rows = [clip['constant'][offset:end]] * len(times)
    elif storage == 'dense':
        times = dense_keys
        rows = [dense_value(dense_times, clip['dense']['samples'], offset, end, kind == 'rotation', t)
                for _, t in times]
    else:
        columns = stream_columns(clip, offset, width)
        step = all(not any(key[1:4]) for _, keys in columns for key in keys)
        mode = 'STEP' if step else 'LINEAR'
        times = sample_times(clip['start'], clip['stop'], () if step else stream_grid,
                             *(ts for ts, _ in columns))
        rows = [tuple(stream_value(ts, keys, t) for ts, keys in columns) for _, t in times]

    if any(len(row) != width or not all(abs(v) <= FLOAT_MAX for v in row) for row in rows):
        raise ValueError('invalid Transform curve values')
    if kind in ('rotation', 'euler'):
        order = binding['custom_type']
        if kind == 'euler' and order >= len(ROTATION_ORDERS):
            raise ValueError(f'unknown Euler rotation order {order}')
        quaternions = []
        for row in rows:
            native = euler_quaternion(row, order) if kind == 'euler' else row
            q = normalized_rotation(native) if unity_space else gltf_rotation(native)
            if quaternions and sum(a*b for a, b in zip(quaternions[-1], q)) < 0:
                q = [-v for v in q]
            quaternions.append(q)
        rows = quaternions
    elif kind == 'position' and not unity_space:
        rows = [(x, y, -z) for x, y, z in rows]
    if all(rows[0] == row for row in rows[1:]):
        times, rows = endpoints, [rows[0]] * len(endpoints)
    return tuple(t for t, _ in times), rows, mode


def sampling_times(clip, bindings):
    start, stop = clip['start'], clip['stop']
    dense = clip['dense']
    dense_times = [dense['begin'] + i / dense['rate'] for i in range(len(dense['samples']))]
    stream_grid = ()
    if any(b['storage'] == 'streamed' for b in bindings):
        rate = max(60., 2 * clip['rate'], 2 * dense['rate'])
        stream_grid = [start + i / rate for i in range(math.ceil((stop - start) * rate))]
    return dense_times, sample_times(start, stop, dense_times), stream_grid, sample_times(start, stop)


def attach_clip(writer, roots, ref, clip):
    bindings = [b for b in clip['bindings'] if b['kind'] in TARGET_PATH and not b['is_pptr']]
    result = dict(clip=ref, transform_bindings=len(bindings),
                  other_bindings=dict(Counter(f"{b['class_id']}:{b['custom_type']}"
                                             for b in clip['bindings'] if b['kind'] not in TARGET_PATH or b['is_pptr'])),
                  inline_curves={name: len(curves) for name, curves in clip['inline_curves'].items()},
                  events=len(clip['events']))
    if INLINE_TRANSFORMS.intersection(clip['inline_curves']):
        return dict(result, status='unsupported_inline_transforms')
    if not bindings:
        return dict(result, status='no_transform_bindings')

    required = {b['path_hash'] for b in bindings}
    options = [(root, paths, sorted(h for h in required if paths.get(h) is None)) for root, paths in roots]
    full = [(root, paths) for root, paths, missing in options if not missing]
    if len(full) != 1:
        scores = [dict(root=root, matched_paths=len(required) - len(missing),
                       missing_paths=len(missing), sample_missing_hashes=missing[:16])
                  for root, _, missing in options]
        return dict(result, status='ambiguous_root' if full else 'no_matching_root',
                    required_paths=len(required), candidates=scores)
    root, paths = full[0]

    start, stop = clip['start'], clip['stop']
    times = sampling_times(clip, bindings)

    tracks = {}
    for binding in bindings:
        channel = (paths[binding['path_hash']], TARGET_PATH[binding['kind']])
        if channel in tracks:
            raise ValueError(f'multiple Transform curves target glTF node {channel[0]} {channel[1]}')
        try:
            tracks[channel] = bake_track(clip, binding, *times)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError(f"{binding['storage']} {binding['kind']} at hash {binding['path_hash']}: {exc}") from exc

    channels, samplers, inputs = [], [], {}
    for (node, path), (times, rows, interp) in tracks.items():
        if times not in inputs:
            inputs[times] = writer.accessor(times, 'SCALAR', bounds=True)
        output = writer.accessor(rows, 'VEC4' if path == 'rotation' else 'VEC3')
        channels.append(dict(sampler=len(samplers), target=dict(node=node, path=path)))
        samplers.append(dict(input=inputs[times], output=output, interpolation=interp))
    extras = dict(unityClip=ref, unityAnimationRootId=root, unityStart=start, unityStop=stop,
                  unitySampleRate=clip['rate'], unityLoopTime=clip['flags']['loop_time'])
    index = writer.add('animations', dict(name=clip['name'], channels=channels, samplers=samplers, extras=extras))
    return dict(result, status='exported', root=root, required_paths=len(required), duration=stop-start,
                gltf_animation=index, channels=len(channels), source_storage=dict(Counter(b['storage'] for b in bindings)))

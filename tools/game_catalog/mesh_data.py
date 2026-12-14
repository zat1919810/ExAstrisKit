"""Unity 2020 Mesh streams. Preserve vertex / bind indices, no scene or editor dependency."""

from dataclasses import dataclass
import math
import struct

import cache

# Unity 2019+ VertexAttributeFormat, in enum order. High bits of dimension are flags.
FORMATS = 'feBbHhBbHhIi'
DIVISOR = {2: 255, 3: 127, 4: 65535, 5: 32767}
CHANNELS = ('position', 'normal', 'tangent', 'color', *(f'uv{i}' for i in range(8)), 'weights', 'joints')


def read_mesh(obj):
    """Some original streams start four bytes later than the standard type tree says."""
    if obj.type.name != 'Mesh' or obj.assets_file.header.endian != '<':
        raise ValueError('expected a little-endian Mesh')
    raw = obj.get_raw_data()
    tail = cache.streaming_tail(raw)
    if not tail:
        m = obj.read(check_read=False)
        if m.m_StreamData and m.m_StreamData.path:
            raise ValueError('invalid or non-local mesh stream')
        return m
    from UnityPy.helpers.TypeTreeHelper import TypeTreeConfig, read_value
    from UnityPy.helpers.TypeTreeNode import TypeTreeNode
    from UnityPy.streams import EndianBinaryReader

    start, info = tail
    tree = obj._get_typetree_node()
    if tree.m_Children[-1].m_Name != 'm_StreamData':
        raise ValueError('unknown Mesh layout')
    prefix = TypeTreeNode(0, tree.m_Type, tree.m_Name, tree.m_ByteSize, tree.m_Version, tree.m_Children[:-1])
    reader = EndianBinaryReader(raw[:start], endian='<')
    m = read_value(prefix, reader, TypeTreeConfig(False, obj.assets_file, False))
    if start - reader.Position not in (0, 4) or m.m_VertexData.m_DataSize:
        raise ValueError('invalid mesh stream displacement')
    src = obj.assets_file.environment.get_cab(cache.file_name(info.path))
    if src is None or info.offset + info.size > src.Length:
        raise ValueError('absent or out-of-bounds local mesh stream')
    src.Position = info.offset
    data = src.read_bytes(info.size)
    if len(data) != info.size:
        raise ValueError('truncated mesh stream')
    m.m_VertexData.m_DataSize = data
    return m


def mesh_prefix(obj, last_field):
    from UnityPy.helpers.TypeTreeNode import TypeTreeNode

    if obj.type.name != 'Mesh' or obj.assets_file.header.endian != '<':
        raise ValueError('expected a little-endian Mesh')
    tree = obj._get_typetree_node()
    for end, node in enumerate(tree.m_Children, 1):
        if node.m_Name == last_field:
            prefix = TypeTreeNode(0, tree.m_Type, tree.m_Name, tree.m_ByteSize,
                                  tree.m_Version, tree.m_Children[:end])
            return obj.read_typetree(prefix, check_read=False)
    raise ValueError(f'Mesh layout has no {last_field}')


def read_blend_shapes(obj):
    fields = mesh_prefix(obj, 'm_Shapes')
    shapes = fields['m_Shapes']
    if not isinstance(shapes, dict) or not {'channels', 'shapes', 'fullWeights', 'vertices'} <= shapes.keys():
        raise ValueError('unsupported BlendShape layout')
    return fields['m_Name'], shapes


def blendshape_data(shapes, vertex_count):
    channels, frames, weights, vertices = (shapes[key] for key in ('channels', 'shapes', 'fullWeights', 'vertices'))
    if len(weights) != len(frames):
        raise ValueError('BlendShape frame and weight counts differ')
    channel_rows, frame_rows, deltas = [], [], []
    for channel in channels:
        first, count = channel['frameIndex'], channel['frameCount']
        if first < 0 or count < 0 or first + count > len(frames):
            raise ValueError('BlendShape channel frame range outside frame table')
        channel_rows.append(dict(name=channel['name'], name_hash=channel['nameHash'],
                                 first_frame=first, frame_count=count))
    for frame, weight in zip(frames, weights):
        first, count = frame['firstVertex'], frame['vertexCount']
        if first < 0 or count < 0 or first + count > len(vertices):
            raise ValueError('BlendShape frame delta range outside delta table')
        frame_rows.append(dict(weight=weight, first_delta=first, delta_count=count,
                               has_normals=frame['hasNormals'], has_tangents=frame['hasTangents']))
    for vertex in vertices:
        index = vertex['index']
        if not 0 <= index < vertex_count:
            raise ValueError(f'BlendShape vertex index {index} outside Mesh vertex count {vertex_count}')
        deltas.append(dict(vertex_index=index, **{
            key: [vertex[field][axis] for axis in 'xyz']
            for key, field in (('position', 'vertex'), ('normal', 'normal'), ('tangent', 'tangent'))
        }))
    return dict(vertex_count=vertex_count, channels=channel_rows, frames=frame_rows, deltas=deltas)


def interleaved(vd, wanted):
    data = bytes(vd.m_DataSize)
    n = vd.m_VertexCount
    strides, layout = {}, {}
    for i, ch in enumerate(vd.m_Channels):
        dim = ch.dimension & 15
        if not dim:
            continue
        if not (dim <= 4 and 0 <= ch.format < len(FORMATS) and i < len(CHANNELS)):
            raise ValueError(f'unsupported vertex channel {i}: {ch}')
        fmt = struct.Struct('<' + str(dim) + FORMATS[ch.format])
        stream = ch.stream
        strides[stream] = max(strides.get(stream, 0), ch.offset + fmt.size)
        layout[CHANNELS[i]] = (stream, ch.offset, fmt, DIVISOR.get(ch.format))
    base, end = {}, 0
    for stream, stride in sorted(strides.items()):
        base[stream] = (end + 15) & ~15
        end = base[stream] + n * stride
        if end > len(data):
            raise ValueError(f'truncated vertex stream {stream}: need {end}, have {len(data)}')
    attrs = {}
    for key, (stream, offset, fmt, div) in layout.items():
        if key not in wanted:
            continue
        start, step = base[stream] + offset, strides[stream]
        rows = (fmt.unpack_from(data, start + i * step) for i in range(n))
        attrs[key] = [tuple(max(-1.0, x / div) for x in v) for v in rows] if div else list(rows)
    return attrs


def packed_skin(weights, indices, n):
    # The first three weights are 5-bit integers; the fourth is the remaining fraction.
    w, j, wi, ji = [], [], 0, 0
    for _ in range(n):
        row, ids, remaining = [], [], 31
        while remaining:
            if ji >= len(indices) or (len(row) < 3 and wi >= len(weights)):
                raise ValueError('truncated packed skin')
            x = remaining
            if len(row) < 3:
                x = weights[wi]
                wi += 1
            if not 0 <= x <= remaining:
                raise ValueError('invalid packed skin weight')
            remaining -= x
            ids.append(indices[ji]); ji += 1
            row.append(x / 31)
        w.append(row + [0.] * (4 - len(row)))
        j.append(ids + [0] * (4 - len(ids)))
    if wi != len(weights) or ji != len(indices):
        raise ValueError('surplus packed skin data')
    return w, j


def packed_data(cm, skin):
    from UnityPy.helpers.PackedBitVector import unpack_floats, unpack_ints

    n, rem = divmod(cm.m_Vertices.m_NumItems, 3)
    if rem:
        raise ValueError('incomplete compressed position')
    if skin:
        attrs = {}
        if cm.m_Weights.m_NumItems:
            attrs['weights'], attrs['joints'] = packed_skin(unpack_ints(cm.m_Weights), unpack_ints(cm.m_BoneIndices), n)
        elif cm.m_BoneIndices.m_NumItems:
            attrs['joints'] = unpack_ints(cm.m_BoneIndices, shape=(1,))
        return n, attrs
    attrs = {'position': unpack_floats(cm.m_Vertices, shape=(3,))}
    if cm.m_UV.m_NumItems:
        offset = 0
        for i in range(8):
            if cm.m_UVInfo:
                info = (cm.m_UVInfo >> (4 * i)) & 15
                if not info & 4:
                    continue
                dim = (info & 3) + 1
            else:
                if offset == cm.m_UV.m_NumItems:
                    break
                dim = 2
            if offset + n * dim > cm.m_UV.m_NumItems:
                raise ValueError('truncated compressed UVs')
            attrs[f'uv{i}'] = unpack_floats(cm.m_UV, offset, n * dim, shape=(dim,))
            offset += n * dim
        if offset != cm.m_UV.m_NumItems:
            raise ValueError('unexpected compressed UV length')
    for key, xy, signs in [('normal', cm.m_Normals, cm.m_NormalSigns), ('tangent',cm.m_Tangents,cm.m_TangentSigns)]:
        if not xy.m_NumItems:
            continue
        step = 2 if key == 'tangent' else 1
        if signs.m_NumItems != n * step or xy.m_NumItems != n * 2:
            raise ValueError('invalid packed vector dimensions')
        bits = unpack_ints(signs)
        vectors = []
        for i, (x,y) in enumerate(unpack_floats(xy, shape=(2,))):
            z = math.sqrt(max(0, 1-x*x-y*y)) * (1 if bits[step*i] else -1)
            vectors.append((x,y,z) if step == 1 else (x,y,z,1 if bits[step*i+1] else -1))
        attrs[key] = vectors
    if cm.m_FloatColors and cm.m_FloatColors.m_NumItems:
        attrs['color'] = unpack_floats(cm.m_FloatColors, shape=(4,))
    return n, attrs


def channels(m, skin=False):
    cm = m.m_CompressedMesh
    if cm and cm.m_Vertices.m_NumItems:
        n, attrs = packed_data(cm, skin)
    else:
        vd = m.m_VertexData
        n = vd.m_VertexCount
        attrs = interleaved(vd, CHANNELS[12:] if skin else CHANNELS[:12])
    if not n:
        raise ValueError('empty Mesh')
    for key, values in attrs.items():
        if len(values) != n or not all(math.isfinite(x) for row in values for x in row):
            raise ValueError(f'invalid {key} channel')
    return n, attrs


def skin_data(m):
    bind = m.m_BindPose or []
    if not bind:
        cm = m.m_CompressedMesh
        compressed_skin = cm and (
            cm.m_Weights.m_NumItems or cm.m_BoneIndices.m_NumItems
        )
        vertex_data = m.m_VertexData
        channel_skin = any(
            channel.dimension & 15
            for channel in vertex_data.m_Channels[12:14]
        )
        variable = getattr(m, 'm_VariableBoneCountWeights', None)
        variable_skin = variable is not None and bool(variable.m_Data)
        if compressed_skin or channel_skin or variable_skin:
            raise ValueError('skin channels exist without bind poses')
        return None
    if m.m_VariableBoneCountWeights and m.m_VariableBoneCountWeights.m_Data:
        raise ValueError('variable bone counts not supported; not truncating weights')
    n, a = channels(m, True)
    joints, weights = a.get('joints'), a.get('weights')
    source = 'packed' if m.m_CompressedMesh.m_Vertices.m_NumItems else 'channels'
    if not joints and not weights and len(bind) == 1:
        joints = [(0,)] * n
        source = 'implicit_single_bind'
    if joints and len(joints[0]) == 1 and not weights:
        weights = [(1.,)] * n
        if source != 'implicit_single_bind':
            source = 'implicit_unit_weight'
    if not joints or not weights:
        raise ValueError('missing joint or weight channel')
    max_error = 0.
    used = set()
    for vertex, (ids, row) in enumerate(zip(joints, weights)):
        if len(ids) != len(row) or not 1 <= len(ids) <= 4 or sum(row) <= 0:
            raise ValueError(f'invalid or unweighted vertex {vertex}')
        max_error = max(max_error, abs(sum(row) - 1))
        for idx, w in zip(ids, row):
            if w < 0 or w > 1.01 or int(idx) != idx or (w and not 0 <= idx < len(bind)):
                raise ValueError(f'invalid joint/weight at vertex {vertex}: {idx}, {w}')
            if w:
                used.add(int(idx))
    return dict(vertex_count=n, weight_source=source, max_weight_sum_error=max_error,
                used_slots=sorted(used), joint_indices=joints, weights=weights,
                root_bone_hash=m.m_RootBoneNameHash, bone_name_hashes=m.m_BoneNameHashes or [],
                bind_poses=[[[getattr(mat,f'e{r}{c}') for c in range(4)] for r in range(4)] for mat in bind])


@dataclass
class Part:
    slot: int
    mode: int  # glTF primitive mode
    indices: list


def parts(m, n):
    if m.m_IndexFormat not in (0,1):
        raise ValueError('unknown index format')
    size = 2 if m.m_IndexFormat == 0 else 4
    cm = m.m_CompressedMesh
    if cm and cm.m_Triangles.m_NumItems:
        from UnityPy.helpers.PackedBitVector import unpack_ints
        indices = unpack_ints(cm.m_Triangles)
    else:
        data = bytes(m.m_IndexBuffer)
        if len(data) % size:
            raise ValueError('misaligned index buffer')
        indices = struct.unpack(f'<{len(data)//size}' + ('H' if size == 2 else 'I'), data)
    result = []
    for slot, sub in enumerate(m.m_SubMeshes):
        start, rem = divmod(sub.firstByte, size)
        end = start + sub.indexCount
        if rem or start < 0 or end > len(indices):
            raise ValueError(f'invalid index range for submesh {slot}')
        if end == start:
            continue
        ix = [i+(sub.baseVertex or 0) for i in indices[start:end]]
        if min(ix) < 0 or max(ix) >= n:
            raise ValueError(f'out-of-range vertex in submesh {slot}')
        t = int(sub.topology)
        if t not in range(6) or len(ix) % (3,1,4,2,1,1)[t] or len(ix) < (3,3,4,2,2,1)[t]:
            raise ValueError(f'invalid topology or index count for submesh {slot}')
        # Reflect Z for right-handed output and reverse triangle winding once.
        if t == 0:
            ix[1::3], ix[2::3] = ix[2::3], ix[1::3]
        elif t == 1:
            tri = []
            for i in range(len(ix)-2):
                a,b,c = ix[i:i+3]
                if a != b and b != c and a != c:
                    tri.extend((b,c,a) if i%2 else (a,c,b))
            ix = tri
        elif t == 2:
            ix = [v for a,b,c,d in zip(*[iter(ix)]*4) for v in (a,c,b,a,d,c)]
        if ix:
            result.append(Part(slot, (4,4,4,1,3,0)[t], ix))
    if not result:
        raise ValueError('mesh contains no indexed primitives')
    return result


def unit(v, fallback):
    length = math.hypot(*v)
    return tuple(x / length for x in v) if length > 1e-12 else fallback


@dataclass
class Geometry:
    name: str
    positions: list
    normals: list
    tangents: list
    colors: list
    uvs: dict
    parts: list


def geometry(m):
    n, a = channels(m)
    if 'position' not in a or len(a['position'][0]) < 3:
        raise ValueError('missing XYZ positions')
    pos = [(v[0], v[1], -v[2]) for v in a['position']]
    normals = [unit((v[0],v[1],-v[2]), (0.,1.,0.)) for v in a.get('normal', [])]
    tangents = []
    if normals and 'tangent' in a and len(a['tangent'][0]) == 4:
        tangents = [(*unit((x,y,-z), (1.,0.,0.)), -1. if w < 0 else 1.) for x,y,z,w in a['tangent']]
    uv = {i: [v[:2] for v in a[f'uv{i}']] for i in range(8) if f'uv{i}' in a and len(a[f'uv{i}'][0]) >= 2}
    return Geometry(m.m_Name, pos, normals, tangents, a.get('color',[]), uv, parts(m,n))

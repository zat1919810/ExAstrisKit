"""Assemble visible prefab renderers, skins and native morphs into glTF."""

from collections import defaultdict
import math

from character_animation import animation_roots, attach_clip, load_clips
from component_data import read_component
from exports import slug
from mesh_data import blendshape_data, geometry, read_blend_shapes, read_mesh, skin_data
from mesh_formats import Gltf, gltf_attributes, gltf_primitive, gltf_rotation
from model_export import asset_objects, encoded, prefab_model_trees
from model_materials import PreviewMaterials, helper_material, material_pointer
from rig_data import PTR


def skin_bindings(renderer, node_ids, skin):
    """Compact positive-weight slots without guessing missing renderer bones."""
    bones = renderer['bones']
    joints, matrices, remap, by_joint = [], [], {}, {}
    signs = (1, 1, -1, 1)
    for slot in skin['used_slots']:
        bone = bones[slot] if slot < len(bones) else None
        if bone not in node_ids:
            raise ValueError(f'no Transform for weighted bone slot {slot}')
        matrix = skin['bind_poses'][slot]
        if matrix[3] != [0, 0, 0, 1] or not all(math.isfinite(x) for row in matrix for x in row):
            raise ValueError(f'invalid inverse bind matrix at slot {slot}')
        # Reflect the Unity Z axis on both sides, then serialize column-major.
        column_major = tuple(signs[r] * matrix[r][c] * signs[c] for c in range(4) for r in range(4))
        joint = node_ids[bone]
        if joint not in by_joint:
            by_joint[joint] = len(joints)
            joints.append(joint)
            matrices.append(column_major)
        index = by_joint[joint]
        if matrices[index] != column_major:
            raise ValueError(f'Transform {bone} has different inverse binds in one skin')
        remap[slot] = index
    if len(joints) > 65536:
        raise ValueError('too many joints for unsigned-short glTF joint indices')

    joint_rows, weight_rows = [], []
    for slots, weights in zip(skin['joint_indices'], skin['weights']):
        merged = defaultdict(float)
        for slot, weight in zip(slots, weights):
            if weight:
                merged[remap[int(slot)]] += weight
        total = sum(merged.values())
        pad = 4 - len(merged)
        joint_rows.append([*merged, *([0] * pad)])
        weight_rows.append([*(w / total for w in merged.values()), *([0.] * pad)])
    return joints, matrices, joint_rows, weight_rows


def morph_frames(data, geo, renderer_weights):
    channels, frames, deltas = (data[key] for key in ('channels', 'frames', 'deltas'))
    if renderer_weights and len(renderer_weights) != len(channels):
        raise ValueError('renderer BlendShape weight count does not match mesh channels')
    result, coefficients = [], []
    used = set()
    for i, channel in enumerate(channels):
        first = channel['first_frame']
        count = channel['frame_count']
        weight = renderer_weights[i] if renderer_weights else 0.
        if not math.isfinite(weight):
            raise ValueError('non-finite renderer BlendShape weight')
        initial = len(result)
        anchors = [(0., None)]
        for j in range(first, first + count):
            frame = frames[j]
            full = frame['weight']
            if j in used or not math.isfinite(full):
                raise ValueError('reused BlendShape frame or non-finite frame weight')
            used.add(j)
            start = frame['first_delta']
            rows = deltas[start:start + frame['delta_count']]
            axes = ['position']
            if geo.normals and frame['has_normals']:
                axes.append('normal')
            if geo.tangents and frame['has_tangents']:
                axes.append('tangent')
            indices = [row['vertex_index'] for row in rows]
            if len(set(indices)) != len(indices):
                raise ValueError('multiple deltas for one vertex in a BlendShape frame')
            values = {}
            for axis in axes:
                vectors = [(0., 0., 0.)] * len(geo.positions)
                for row in rows:
                    x, y, z = row[axis]
                    if not all(map(math.isfinite, (x, y, z))):
                        raise ValueError('non-finite BlendShape delta')
                    vectors[row['vertex_index']] = (x, y, -z)
                values[axis.upper()] = vectors
            name = channel['name'] if count == 1 else f"{channel['name']} [frame {j - first + 1}]"
            anchors.append((full, len(result)))
            result.append((dict(name=name, channel=channel['name'], frame=j, unityWeight=full), values))
            coefficients.append(0.)
        if weight and count:
            anchors.sort(key=lambda anchor: anchor[0])
            intervals = list(zip(anchors, anchors[1:]))
            if any(a[0] == b[0] for a, b in intervals):
                raise ValueError('ambiguous BlendShape frame weights')
            (a, x), (b, y) = next(((a, b) for a, b in intervals if weight <= b[0]), intervals[-1])
            fraction = (weight - a) / (b - a)
            if x is not None:
                coefficients[x] = 1 - fraction
            if y is not None:
                coefficients[y] = fraction
        if weight and len(result) == initial:
            raise ValueError('active BlendShape has no frames')
    if len(used) != len(frames):
        raise ValueError('mesh has BlendShape frames outside its channel table')
    return result, coefficients


def transform_node(source, children):
    t, q, s = (source['local'][key] for key in ('position', 'rotation', 'scale'))
    node = dict(name=source['name'], translation=[t[0], t[1], -t[2]],
                rotation=gltf_rotation(q), scale=s,
                extras=dict(unityTransformId=source['id'], unityActive=source['active']))
    if children:
        node['children'] = children
    return node


def add_mesh(writer, obj, mesh, geo, source, native_weights, *, skin=None, materials=None, refs=()):
    native = mesh.m_Shapes
    morphs, weights = [], []
    if native and (native.shapes or native.channels or native.vertices or native.fullWeights):
        _, raw_shapes = read_blend_shapes(obj)
        shape_data = blendshape_data(raw_shapes, len(geo.positions))
        morphs, weights = morph_frames(shape_data, geo, native_weights)
    elif native_weights:
        raise ValueError('renderer has BlendShape weights but mesh has no native shapes')

    # A single custom attribute keeps source indices readable in Blender 4.x as well.
    attrs = gltf_attributes(writer, geo, source_color=False)
    node = dict(name=source.get('name') or mesh.m_Name, extras=source)
    if skin:
        joints, matrices, joint_rows, weight_rows = skin
        attrs['JOINTS_0'] = writer.accessor(joint_rows, 'VEC4', 5123, 34962)
        attrs['WEIGHTS_0'] = writer.accessor(weight_rows, 'VEC4', target=34962)
        node['skin'] = writer.add('skins', dict(joints=joints,
                                              inverseBindMatrices=writer.accessor(matrices, 'MAT4')))

    targets = [{axis: writer.accessor(rows, 'VEC3', target=34962, bounds=(axis == 'POSITION'))
                for axis, rows in vectors.items()} for _, vectors in morphs]
    primitives = []
    uv_channels = list(geo.uvs)
    for part in geo.parts:
        primitive = gltf_primitive(writer, part, attrs)
        if materials and part.slot < len(refs):
            mat = materials.get(refs[part.slot], uv_channels)
            if mat is not None:
                primitive['material'] = mat
        if targets:
            primitive['targets'] = targets
        primitives.append(primitive)
    extras = dict(unityUVChannels=uv_channels)
    doc_mesh = dict(name=mesh.m_Name, primitives=primitives, extras=extras)
    if targets:
        names = [frame['name'] for frame, _ in morphs]
        extras.update(targetNames=names, unityBlendShapeFrames=[frame for frame, _ in morphs])
        doc_mesh['weights'] = weights
    node['mesh'] = writer.add('meshes', doc_mesh)
    return writer.add('nodes', node), dict(vertices=len(geo.positions), submeshes=len(primitives),
                                          joints=len(skin[0]) if skin else 0, morph_targets=len(targets))


def assemble_prefab(lib, tree, include_textures, report):
    writer = Gltf()
    bundle = tree['bundle']
    sf = lib.load(bundle)
    entry = dict(bundle=bundle, prefab_id=tree['id'])
    materials = PreviewMaterials(lib, writer, include_textures, report['warnings'])
    active = {}
    node_ids = {node['id']: i for i, node in enumerate(tree['nodes'])}
    owners = {node['id']: int(node['game_object']) for node in tree['nodes']}
    for n in tree['nodes']:
        active[n['id']] = n['active'] and active.get(n['parent'], True)
        writer.add('nodes', transform_node(n, [node_ids[c] for c in n['children']]))
    roots = writer.doc['scenes'][0]['nodes']
    roots.extend(node_ids[n] for n in tree['roots'])
    static_renderers = defaultdict(list)
    for obj in sf.objects.values():
        if obj.type.name == 'MeshRenderer':
            file_id, pid = PTR.unpack_from(obj.get_raw_data())
            if not file_id:
                static_renderers[pid].append(obj)

    parts = []
    for renderer in tree['renderers']:
        transform = renderer['transform']
        src = dict(entry, renderer_id=renderer['id'], name=renderer['name'], transform=transform)
        mesh_ref = renderer['mesh']
        if not mesh_ref:
            report['empty_mesh_slots'].append(src)
            continue
        if not active[transform]:
            report['skipped'].append(dict(src, reason='inactive_game_object'))
            continue
        skinned = renderer['type'] == 'SkinnedMeshRenderer'
        try:
            objects = ([sf.objects[int(renderer['id'])]] if skinned else static_renderers[owners[transform]])
            if not objects:
                report['skipped'].append(dict(src, reason='mesh_filter_without_renderer'))
                continue
            if len(objects) != 1:
                raise ValueError('multiple MeshRenderers on one MeshFilter owner')
            obj = objects[0]
            src['renderer_id'] = str(obj.path_id)
            fields, _ = read_component(obj)
            if not fields['m_Enabled'] or fields['m_CastShadows'] == 3:
                report['skipped'].append(dict(src, reason='disabled_or_shadows_only'))
                continue
            refs = [material_pointer(lib, bundle, sf, p) for p in fields['m_Materials']]
            if refs and all(helper_material(ref) for ref in refs):
                report['skipped'].append(dict(src, reason='render_helper', materials=refs))
                continue
            mesh_obj = lib.load(mesh_ref['bundle']).objects[int(mesh_ref['id'])]
            mesh = read_mesh(mesh_obj)
            geo = geometry(mesh)
            data = skin_data(mesh) if skinned else None
            binding = skin_bindings(renderer, node_ids, data) if data else None
            if skinned and not data and any(renderer['bones']):
                raise ValueError('renderer bones without mesh skin data')
            if data and len(renderer['bones']) != len(data['bind_poses']):
                report['warnings'].append(dict(src, reason='renderer_bind_slot_count_differs',
                                               renderer_slots=len(renderer['bones']),
                                               bind_poses=len(data['bind_poses'])))
            if len(refs) > len(mesh.m_SubMeshes):
                report['warnings'].append(dict(src, reason='extra_material_passes',
                                               materials=refs[len(mesh.m_SubMeshes):]))
            node_source = dict(name=renderer['name'], unityRendererId=src['renderer_id'],
                               unityTransformId=transform, unityMesh=mesh_ref)
            index, stats = add_mesh(writer, mesh_obj, mesh, geo, node_source, fields.get('m_BlendShapeWeights', []),
                                    skin=binding, materials=materials, refs=refs)
            if binding:
                # glTF skinning applies world joint matrices directly to the mesh coordinates.
                roots.append(index)
            else:
                writer.doc['nodes'][node_ids[transform]].setdefault('children', []).append(index)
            parts.append(dict(src, mesh=mesh_ref, materials=refs, gltf_node=index, **stats))
        except Exception as exc:
            report['errors'].append(dict(src, error=f'{type(exc).__name__}: {exc}'))
    return writer, parts


def model_targets(lib, target, path_id):
    if path_id is None:
        # Exact asset paths may resolve to a Mesh. Bundle-wide mode selects prefab roots.
        is_asset = lib.db.execute('SELECT 1 FROM assets WHERE path=?', (target,)).fetchone()
        yield from asset_objects(lib, target, ('GameObject', 'Mesh') if is_asset else ('GameObject',))
        return
    if not lib.db.execute('SELECT 1 FROM bundles WHERE name=?', (target,)).fetchone():
        raise ValueError('model --id requires an exact bundle name')
    obj = lib.load(target).objects.get(path_id)
    if obj is None or obj.type.name != 'Mesh':
        raise ValueError('model --id must identify a Mesh in the selected bundle')
    yield target, obj


def export_characters(lib, args, out, report):
    report['include_textures'] = not args.no_textures
    requested = args.animation
    if requested:
        report.update(animation_requests=requested, animation_attempts=[])
    clips = load_clips(lib, requested, report)
    embedded = set()
    seen = set()
    for bundle, obj in model_targets(lib, args.target, args.id):
        try:
            if obj.type.name == 'Mesh':
                mesh = read_mesh(obj)
                if skin_data(mesh):
                    raise ValueError('skinned Mesh requires a prefab with renderer bones')
                name = mesh.m_Name
                writer = Gltf()
                ref = dict(bundle=bundle, id=str(obj.path_id), name=name)
                index, stats = add_mesh(writer, obj, mesh, geometry(mesh), dict(name=name, unityMesh=ref), [])
                writer.doc['scenes'][0]['nodes'].append(index)
                publish_model(out, args.format, writer, ref, [dict(mesh=ref, gltf_node=index, **stats)], report)
                continue
            for tree in prefab_model_trees(lib, bundle, obj, report):
                key = (tree['bundle'], tree['id'])
                if key in seen:
                    continue
                seen.add(key)
                ref = {key: tree[key] for key in ('bundle', 'id', 'name')}
                writer, parts = assemble_prefab(lib, tree, not args.no_textures, report)
                if parts:
                    animations = set()
                    if clips:
                        roots = animation_roots(lib.load(tree['bundle']), tree)
                        for identity, (source, clip) in clips.items():
                            try:
                                attempt = attach_clip(writer, roots, source, clip)
                            except Exception as exc:
                                attempt = dict(clip=source, status='error', error=f'{type(exc).__name__}: {exc}')
                            report['animation_attempts'].append(dict(model=ref, **attempt))
                            if attempt['status'] == 'exported':
                                animations.add(identity)
                    publish_model(out, args.format, writer, ref, parts, report)
                    embedded.update(animations)
                else:
                    report['skipped'].append(dict(ref, reason='no_visible_mesh_renderers'))
        except Exception as exc:
            report['errors'].append(dict(bundle=bundle, id=str(obj.path_id), error=f'{type(exc).__name__}: {exc}'))
    for identity, (source, _) in clips.items():
        if identity not in embedded:
            outcomes = [row['status'] for row in report['animation_attempts'] if row['clip'] == source]
            reasons = ', '.join(dict.fromkeys(outcomes)) or 'no assembled prefab'
            report['errors'].append(dict(animation=source, error=f"{source['name']} was not embedded: {reasons}"))


def publish_model(out, fmt, writer, ref, parts, report):
    stem = f"model_{slug(ref['name'])[:36]}_{ref['id']}"
    file = out.save(stem, fmt, writer.finish(fmt == 'glb'))
    counts = {key: len(writer.doc.get(key, [])) for key in ('nodes', 'skins', 'materials', 'images')}
    animations = [item['extras']['unityClip'] for item in writer.doc.get('animations', ())]
    export = dict(ref, parts=parts, **counts, files=[file])
    if 'animation_requests' in report:
        export['animations'] = animations
    report['exports'].append(export)
    suffix = f', {len(animations)} animations' if animations else ''
    print(f"{file['file']}: {len(parts)} meshes, {counts['skins']} skins, {counts['images']} images{suffix}", flush=True)

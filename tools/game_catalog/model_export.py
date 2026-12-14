"""Standalone mesh, skin, skeleton and BlendShape selection and publication."""

from collections import defaultdict
import gc
from hashlib import sha256
import json

from exports import slug
from library import Library, pointer
from mesh_data import blendshape_data, geometry, mesh_prefix, read_blend_shapes, read_mesh, skin_data
from mesh_formats import WRITERS
from mono_data import model_paths, script_lookup
from rig_data import avatar, prefab
from unpack import publish


def encoded(data):
    # UnityPy can preserve invalid UTF-8 bytes as surrogate escapes in asset strings.
    doc = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    return doc.encode('utf-8', errors='backslashreplace')


class Output:
    def __init__(self, work, kind):
        self.dir = work / 'game_catalog' / kind
        if not self.dir.resolve().is_relative_to(work.resolve()):
            raise ValueError('model output outside work directory')
        self.dir.mkdir(exist_ok=True)

    def save(self, stem, ext, data):
        digest = sha256(data).hexdigest()
        dest = self.dir / f'{stem}_{digest[:16]}.{ext}'
        if not dest.exists() and not dest.is_symlink():
            try:
                publish(dest, data, None)
                return {'file':dest.name, 'sha256':digest, 'bytes':len(data)}
            except FileExistsError:
                pass  # Verify an identical output published by a concurrent worker.
        if dest.is_symlink():
            raise ValueError(f'unexpected link: {dest}')
        if dest.is_file():
            if dest.read_bytes()!=data:
                raise ValueError(f'file conflict, move it and retry: {dest}')
        else:
            raise ValueError(f'unexpected output path: {dest}')
        return {'file':dest.name, 'sha256':digest, 'bytes':len(data)}


def asset_objects(lib, target, kinds=('GameObject', 'Mesh', 'Avatar')):
    """An asset path is not a bundle-wide filter. Respect AssetBundle.m_Container."""
    row = lib.db.execute('SELECT bundle,path FROM assets WHERE path=?',(target,)).fetchone()
    if not row:
        item = lib.db.execute('SELECT name FROM bundles WHERE name=?',(target,)).fetchone()
        if not item:
            raise ValueError('expected an exact asset path or bundle; use find first')
        bundle = item[0]
        sf = lib.load(bundle)
        for o in sf.objects.values():
            if o.type.name in kinds and o.type.name != 'GameObject':
                yield bundle, o
            elif 'GameObject' in kinds and o.type.name in ('Transform','RectTransform'):
                t = o.read(check_read=False)
                if not t.m_Father.m_PathID:
                    yield bundle, sf.objects[t.m_GameObject.m_PathID]
        return
    bundle, path = row
    sf = lib.load(bundle)
    seen = set()
    for container in sf.objects.values():
        if container.type.name!='AssetBundle':
            continue
        for key, info in container.read(check_read=False).m_Container:
            if key.casefold()!=path.casefold():
                continue
            ptr = pointer(info.asset)
            addr = lib.address(sf,ptr) if ptr[0] else (bundle, ptr[1]) if ptr[1] else None
            if not addr or addr in seen:
                continue
            seen.add(addr)
            obj = lib.resolve(sf,ptr) if ptr[0] else sf.objects.get(ptr[1])
            if obj is None:
                raise ValueError(f'missing PathID {ptr[1]}: {bundle}')
            if obj.type.name in kinds:
                yield addr[0],obj
    if not seen:
        raise ValueError('asset missing in AssetBundle container; try exact bundle + --id')


def prefab_model_links(lib, obj, tree):
    # Local meshes take precedence. The wrapper path is a fallback for entities
    # whose render hierarchy is loaded from an asset at runtime.
    if any(renderer['mesh'] for renderer in tree['renderers']):
        return []
    sf = obj.assets_file
    lookup = script_lookup(lib, sf)
    links = {}
    for node in tree['nodes']:
        owner = sf.objects[int(node['game_object'])].read(check_read=False)
        for entry in owner.m_Component:
            file_id, path_id = pointer(entry.component)
            component = sf.objects.get(path_id) if not file_id else None
            if component is None or component.type.name != 'MonoBehaviour':
                continue
            try:
                script = lookup(*pointer(component.parse_monobehaviour_head().m_Script))
                refs = model_paths(component, script)
            except (ValueError, KeyError):
                continue
            for path, offset, _ in refs:
                key = path.casefold()
                if key in links:
                    continue
                record = lib.db.execute('SELECT path,bundle FROM assets WHERE path=?', (path,)).fetchone()
                asset, bundle = record if record else (path, None)
                links[key] = dict(asset=asset, bundle=bundle, source_bundle=tree['bundle'],
                                  source_prefab=tree['id'], component=str(path_id), offset=offset)
    return list(links.values())


def model_link_seeds(lib, target):
    seeds = []
    for bundle, obj in asset_objects(lib, target, ('GameObject',)):
        tree = prefab(lib, obj.assets_file, bundle, obj.path_id)
        seeds.extend((link['bundle'], link['asset']) for link in prefab_model_links(lib, obj, tree)
                     if link['bundle'] is not None)
    return seeds


def prefab_model_trees(lib, bundle, obj, report):
    tree = prefab(lib, obj.assets_file, bundle, obj.path_id)
    yield tree
    links = prefab_model_links(lib, obj, tree)
    if not links:
        return
    report.setdefault('model_links', []).extend(links)
    seen = {(bundle, obj.path_id)}
    for link in links:
        if link['bundle'] is None:
            link['status'] = 'not_in_catalog'
            continue
        try:
            if link['bundle'] not in lib.index:
                raise ValueError('linked model bundle is not indexed; rerun with --prepare')
            targets = list(asset_objects(lib, link['asset'], ('GameObject',)))
            if not targets:
                raise ValueError('linked model asset has no GameObject in its container')
            for b, model in targets:
                key = (b, model.path_id)
                if key not in seen:
                    yield prefab(lib, model.assets_file, b, model.path_id)
                    seen.add(key)
        except (ValueError, KeyError, OSError) as exc:
            link['status'] = 'unavailable'
            report['errors'].append(dict(asset=link['asset'], bundle=link['bundle'], error=str(exc)))
        else:
            link['status'] = 'resolved'


def mesh_selection(lib, target, name, path_id, report):
    meshes = {}
    bindings = defaultdict(list)
    if not target:
        if not name and path_id is None:
            raise ValueError('choose an asset/bundle or filter indexed meshes by --name / --id')
        rows = lib.db.execute('''SELECT s.bundle, o.path_id, o.name FROM obj.scanned s JOIN obj.objects o ON o.source=s.id
            WHERE o.kind='Mesh' AND instr(lower(coalesce(o.name,'')),lower(?)) AND (? IS NULL OR o.path_id=?)
            ORDER BY s.bundle,o.path_id''',(name,path_id,path_id))
        for b,p,label in rows:
            if b in lib.index:
                meshes[b,str(p)] = label
    else:
        exact_bundle = lib.db.execute(
            'SELECT name FROM bundles WHERE name=?', (target,)
        ).fetchone()
        if exact_bundle and path_id is not None:
            b = exact_bundle[0]
            sf = lib.load(b)
            obj = sf.objects.get(path_id)
            if obj and obj.type.name == 'Mesh':
                meshes[b,str(path_id)] = obj.peek_name()
        else:
            selected = asset_objects(lib,target)
            for b,obj in selected:
                if obj.type.name=='Mesh':
                    meshes[b,str(obj.path_id)] = obj.peek_name()
                elif obj.type.name=='GameObject':
                    for pf in prefab_model_trees(lib, b, obj, report):
                        by_id = {v['id']:v['name'] for v in pf['nodes']}
                        for r in pf['renderers']:
                            x = r['mesh']
                            ref = dict(bundle=pf['bundle'], prefab_id=pf['id'], renderer_id=r['id'],
                                       name=r['name'], type=r['type'], transform=r['transform'])
                            if not x:
                                report['empty_mesh_slots'].append(ref)
                                continue
                            k = (x['bundle'],x['id'])
                            meshes[k] = x['name']
                            if 'bones' in r:
                                ref.update(enabled=r['enabled'], shadows_only=r['shadows_only'],root_bone=r['root_bone'],
                                           bones=r['bones'],bone_names=[by_id.get(v) for v in r['bones']],missing_bone_slots=r['missing_bone_slots'])
                            bindings[k].append(ref)
    for k,label in meshes.items():
        b,p=k
        if name.casefold() in (label or '').casefold() and (path_id is None or int(p)==path_id):
            yield b,p,label,bindings[k]


def skeletons(lib, target, out, report):
    for b,obj in asset_objects(lib,target):
        if obj.type.name=='Avatar':
            trees = (avatar(obj,b),)
        elif obj.type.name=='GameObject':
            trees = prefab_model_trees(lib, b, obj, report)
        else:
            continue
        for data in trees:
            data.update(schema='ea.skeleton.v1',space='Unity',matrix_order='rows',quaternion_order='xyzw')
            renderers = data.get('renderers',[])
            joints = {pid for r in renderers for pid in r.get('bones',[]) if pid}
            entry = dict(bundle=data['bundle'], id=data['id'], name=data['name'], type=data['type'],
                         nodes=len(data['nodes']), renderers=len(renderers), distinct_renderer_bones=len(joints),
                         missing_bone_slots=sum(len(r.get('missing_bone_slots',[])) for r in renderers))
            for r in renderers:
                if not r['mesh']:
                    report['empty_mesh_slots'].append(dict(bundle=data['bundle'], prefab_id=data['id'],
                                                          renderer_id=r['id'], name=r['name']))
            file = out.save('rig_'+slug(data['name'])[:44]+'_'+data['id'],'json',encoded(data))
            report['exports'].append(dict(entry,files=[file]))
            print(f"{file['file']}  nodes={entry['nodes']}  renderer bones={len(joints)}")


def export_mesh(lib,b,p,label,bindings,formats,out,report):
    obj = lib.load(b).objects[int(p)]
    if report['command'] == 'blendshape':
        export_blendshape(obj, b, p, label, bindings, out, report)
        return
    m = read_mesh(obj)
    if label and label!=m.m_Name:
        raise ValueError('mesh index name mismatch; run scan --force')
    key = dict(bundle=b,id=p,name=m.m_Name)
    stem = 'm_'+slug(m.m_Name)[:44]+'_'+p
    files = []
    if report['command']=='skin':
        skin = skin_data(m)
        if not skin:
            report['skipped'].append(dict(key, reason='no_bind_poses'))
            return
        bind_pose_count = len(skin['bind_poses'])
        for r in bindings:
            if 'bones' in r:
                renderer_slots = len(r['bones'])
                missing = sorted(set(skin['used_slots']).intersection(r['missing_bone_slots']))
                r['slot_count_matches'] = renderer_slots == bind_pose_count
                r['missing_weighted_slots'] = missing
                if missing or not r['slot_count_matches']:
                    report['warnings'].append(dict(key, renderer=r['renderer_id'], renderer_bundle=r['bundle'],
                                                   prefab_id=r['prefab_id'], reason='incomplete_renderer_bones',
                                                   renderer_slots=renderer_slots, bind_poses=bind_pose_count,
                                                   missing_weighted_slots=missing))
        data = dict(schema='ea.skin.v1',space='Unity',matrix_order='rows',mesh=key,renderers=bindings,**skin)
        files.append(out.save(stem,'skin.json',encoded(data)))
        entry = dict(key,vertices=skin['vertex_count'],bind_poses=bind_pose_count,
                    used_slots=len(skin['used_slots']),max_weight_sum_error=skin['max_weight_sum_error'],
                    weight_source=skin['weight_source'],renderers=len(bindings))
    else:
        geo = geometry(m)
        subs = [dict(slot=part.slot,mode=part.mode,index_count=len(part.indices)) for part in geo.parts]
        entry = dict(key,vertices=len(geo.positions),submeshes=subs,uv_channels=list(geo.uvs),
                     triangles=sum(len(part.indices)//3 for part in geo.parts if part.mode==4),
                     renderers=[{k:v for k,v in r.items() if k not in ('bones','bone_names','missing_bone_slots')} for r in bindings])
        for ext in formats:
            try:
                files.append(out.save(stem,ext,WRITERS[ext](geo)))
            except (ValueError,OSError,OverflowError) as exc:
                report['errors'].append(dict(key,format=ext,error=str(exc)))
    if files:
        report['exports'].append(dict(entry,files=files))
        print(f"{m.m_Name}: {entry['vertices']} vertices, {len(files)} file(s)",flush=True)


def export_blendshape(obj, bundle, path_id, label, bindings, out, report):
    name, shapes = read_blend_shapes(obj)
    if label and label != name:
        raise ValueError('mesh index name mismatch; run scan --force')
    key = dict(bundle=bundle, id=path_id, name=name)
    if not any(shapes[field] for field in ('channels', 'shapes', 'fullWeights', 'vertices')):
        report['skipped'].append(dict(key, reason='no_native_blendshapes'))
        return

    fields = mesh_prefix(obj, 'm_CompressedMesh')
    compressed_count = fields['m_CompressedMesh']['m_Vertices']['m_NumItems']
    if compressed_count % 3:
        raise ValueError('incomplete compressed position')
    vertex_count = compressed_count // 3 or fields['m_VertexData']['m_VertexCount']
    shape_data = blendshape_data(shapes, vertex_count)
    renderers = [
        {key: ref[key] for key in ('bundle', 'prefab_id', 'renderer_id', 'name', 'type', 'transform')}
        for ref in bindings
    ]
    data = dict(schema='ea.blendshape.v1', space='Unity', mesh=key, renderers=renderers, **shape_data)
    file = out.save('m_' + slug(name)[:44] + '_' + path_id, 'blendshape.json', encoded(data))
    stats = {field: len(shape_data[field]) for field in ('channels', 'frames', 'deltas')}
    report['exports'].append(dict(key, vertices=vertex_count, **stats, files=[file]))
    print(f"{name}: {stats['channels']} BlendShape channel(s), {stats['frames']} frame(s)", flush=True)


def export_models(db,work,args):
    cmd, target = args.command,args.target
    lib = Library(db,work)
    out = Output(work,cmd)
    formats = getattr(args,'format',None)
    formats = list(WRITERS) if formats=='all' else [formats] if formats else []
    name, pid = getattr(args,'name',''),getattr(args,'id',None)
    report = dict(schema='ea.model_export.v1',command=cmd,target=target,name=name,id=str(pid) if pid is not None else None,
                  game_version=db.execute("SELECT value FROM metadata WHERE key='version'").fetchone()[0],
                  formats=formats,exports=[],empty_mesh_slots=[],skipped=[],warnings=[],errors=[])
    if cmd=='skeleton':
        skeletons(lib,target,out,report)
    elif cmd=='prefab':
        from prefab_export import export_prefabs

        export_prefabs(lib,target,out,report)
    elif cmd=='model':
        from character_export import export_characters

        export_characters(lib,args,out,report)
    else:
        for i,(b,p,label,bindings) in enumerate(mesh_selection(lib,target,name,pid,report),1):
            try:
                export_mesh(lib,b,p,label,bindings,formats,out,report)
            except Exception as e:
                report['errors'].append(dict(bundle=b,id=p,name=label,error=f'{type(e).__name__}: {e}'))
            if i%32==0:
                gc.collect()
    dest = out.dir / out.save('manifest','json',encoded(report))['file']
    print('  '.join(f'{k}={len(report[k])}' for k in ('exports','empty_mesh_slots','skipped','warnings','errors')))
    print(dest)
    if report['errors']:
        raise ValueError(f"incomplete export, see {dest}; first: {report['errors'][0]['error']}")
    if cmd == 'blendshape' and report['skipped'] and not report['exports']:
        print('No native BlendShapes in the selected meshes.')
        return dest
    if not report['exports']:
        suffix = {
            'skeleton': 'choose a prefab or Avatar instead of a standalone mesh',
            'model': f'choose a prefab with active mesh renderers or a standalone static Mesh, see {dest}',
        }.get(cmd, 'check target, scan and filters')
        raise ValueError(f'no matching {cmd} data; {suffix}')
    return dest

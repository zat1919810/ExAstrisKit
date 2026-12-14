"""Read prefab Transform trees, the skin's actual bone order, and standalone Avatars."""

from collections import defaultdict
import math
import struct

from library import pointer

PTR = struct.Struct('<iq')
U32 = struct.Struct('<I')


def vec(v):
    return [v.x,v.y,v.z]


def trs(pos, rot, scale):
    return dict(position=vec(pos), rotation=[*vec(rot),rot.w], scale=vec(scale))


def local_matrix(local):
    t, q, scale = local['position'],local['rotation'],local['scale']
    norm = math.hypot(*q)
    if norm < 1e-12 or not math.isfinite(norm):
        raise ValueError('invalid rotation quaternion')
    x,y,z,w = (v/norm for v in q)
    r = [[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],
         [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],
         [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]]
    return [[a*s for a,s in zip(row,scale)] + [p] for row,p in zip(r,t)] + [[0,0,0,1]]


def multiply(a,b):
    return [[sum(x*y for x,y in zip(row,col)) for col in zip(*b)] for row in a]


def hierarchy(nodes, roots, children):
    """Validate backlinks and emit parent-before-child in serialized sibling order."""
    ordered, seen = [], set()
    stack = [(key,None) for key in reversed(roots)]
    while stack:
        key,parent = stack.pop()
        if key not in nodes or key in seen:
            raise ValueError(f'unknown, duplicate or cyclic node: {key}')
        seen.add(key)
        node = nodes[key]
        if node['parent'] != parent:
            raise ValueError(f'inconsistent transform parent: {key}')
        m = local_matrix(node['local'])
        node['world_matrix'] = m if parent is None else multiply(nodes[parent]['world_matrix'],m)
        node['children'] = children.get(key,[])
        ordered.append(node)
        stack.extend((c,key) for c in reversed(node['children']))
    if len(nodes)!=len(seen):
        raise ValueError('unreachable transform or parent cycle')
    return ordered


def avatar(obj, bundle):
    a = obj.read(check_read=False)
    av = a.m_Avatar
    sk = av.m_AvatarSkeleton.data
    pose = av.m_AvatarSkeletonPose.data.m_X
    default = av.m_DefaultPose.data.m_X if av.m_DefaultPose else []
    if not sk.m_Node or not len(sk.m_Node)==len(sk.m_ID)==len(pose) or (default and len(default)!=len(pose)):
        raise ValueError('invalid Avatar skeleton/pose size')
    lookup = defaultdict(set)
    for key, path in a.m_TOS:
        lookup[key].add(path)
    nodes, children, roots = {}, defaultdict(list), []
    for i,(node,key,x) in enumerate(zip(sk.m_Node,sk.m_ID,pose)):
        paths = sorted(lookup[key])
        path = paths[0] if len(paths)==1 else None
        parent = node.m_ParentId
        if parent < -1 or parent >= len(pose):
            raise ValueError('invalid Avatar parent index')
        if parent==-1:
            roots.append(i)
        else:
            children[parent].append(i)
        rec = dict(index=i, parent=None if parent==-1 else parent, hash=key, path=path,
                   name=path.rsplit('/',1)[-1] if path is not None else None, local=trs(x.t,x.q,x.s))
        if path is None:
            rec['path_candidates'] = paths
        if default:
            d = default[i]
            rec['default_local'] = trs(d.t,d.q,d.s)
        nodes[i]=rec
    return dict(type='Avatar',name=a.m_Name,bundle=bundle,id=str(obj.path_id),roots=roots,
                nodes=hierarchy(nodes,roots,children))


def skinned_renderer(raw):
    # Layout of this build, not the standard UnityPy SkinnedMeshRenderer tree.
    if len(raw)<80:
        raise ValueError('short skinned renderer header')
    mesh_start = 80 + U32.unpack_from(raw,76)[0]*PTR.size + 56
    start = mesh_start + PTR.size + 4
    if start+44>len(raw):
        raise ValueError('truncated renderer materials')
    end = start + U32.unpack_from(raw,start-4)[0]*PTR.size
    if end+44>len(raw):
        raise ValueError('truncated renderer bones')
    root = end + 4 + 4*U32.unpack_from(raw,end)[0]
    if root+40!=len(raw):
        raise ValueError('invalid renderer blend weights or root offset')
    return PTR.unpack_from(raw,mesh_start), list(PTR.iter_unpack(raw[start:end])), PTR.unpack_from(raw,root)


def _local(ptr):
    f,p = ptr
    if f:
        raise ValueError('non-local hierarchy pointer')
    return str(p) if p else None


def prefab(lib, sf, bundle, root_go, *, include_renderers=True, detach_root=False):
    """Use the selected root only, never all Transforms from another prefab in the bundle."""
    if sf.header.endian!='<':
        raise ValueError('unsupported prefab endianness')
    transforms, renderer_objects = {}, defaultdict(list)
    transform_types = ('Transform', 'RectTransform')
    component_types = transform_types + (('MeshFilter', 'SkinnedMeshRenderer') if include_renderers else ())
    for o in sf.objects.values():
        if o.type.name in component_types:
            go = PTR.unpack_from(o.get_raw_data())
            if go[0]:
                continue
            if o.type.name in transform_types:
                if go[1] in transforms:
                    raise ValueError('duplicate Transform on GameObject')
                transforms[go[1]] = o
            else:
                renderer_objects[go[1]].append(o)
    if root_go not in transforms:
        raise ValueError('selected GameObject has no Transform')
    root = str(transforms[root_go].path_id)
    nodes, children, renderers = {}, {}, []
    pending = [root]
    while pending:
        pid = pending.pop()
        o = sf.objects.get(int(pid))
        if pid in nodes or not o or o.type.name not in transform_types:
            raise ValueError(f'missing or duplicate Transform {pid}')
        t = o.read(check_read=False)
        gid = _local(pointer(t.m_GameObject))
        go = sf.objects[int(gid)].read(check_read=False)
        parent = None if detach_root and pid == root else _local(pointer(t.m_Father))
        nodes[pid] = dict(id=pid,game_object=gid,name=go.m_Name,active=bool(go.m_IsActive),
                          parent=parent,local=trs(t.m_LocalPosition,t.m_LocalRotation,t.m_LocalScale))
        children[pid] = [_local(pointer(c)) for c in t.m_Children]
        pending.extend(reversed(children[pid]))
        for renderer in renderer_objects[int(gid)]:
            kind = renderer.type.name
            raw = renderer.get_raw_data()
            rec = dict(type=kind,id=str(renderer.path_id),transform=pid,name=go.m_Name)
            if kind=='MeshFilter':
                if len(raw)!=24:
                    raise ValueError('unexpected MeshFilter layout')
                ptr = PTR.unpack_from(raw,12)
            else:
                ptr, bones, root_bone = skinned_renderer(raw)
                rec.update(enabled=bool(raw[12]),shadows_only=raw[13]==3,
                           bones=[_local(p) for p in bones],root_bone=_local(root_bone))
            rec['mesh'] = lib.ref(sf,ptr)
            if rec['mesh'] and rec['mesh']['type']!='Mesh':
                raise ValueError('renderer points to a non-Mesh object')
            renderers.append(rec)
    ordered = hierarchy(nodes,[root],children)
    for r in renderers:
        if r['type']=='SkinnedMeshRenderer':
            r['missing_bone_slots'] = [i for i,p in enumerate(r['bones']) if p not in nodes]
            if r['root_bone'] and r['root_bone'] not in nodes:
                raise ValueError(f"missing root bone for renderer {r['id']}")
    return dict(type='GameObject',name=nodes[root]['name'],id=str(root_go),bundle=bundle,roots=[root],
                nodes=ordered,renderers=renderers)

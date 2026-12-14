"""Mesh writers and the shared glTF buffer writer. No editor dependency."""

import base64
from itertools import chain
import json
import math
import struct
import zlib

from exports import slug


def obj(g):
    lines = ['o ' + slug(g.name)]
    for key, rows in (('v',g.positions),('vt',g.uvs.get(0,[])),('vn',g.normals)):
        lines.extend(key + ' ' + ' '.join(format(x,'.9g') for x in row) for row in rows)
    uv = 0 in g.uvs
    fmt = ('{0}/{0}' if uv else '{0}/')+'/{0}' if g.normals else ('{0}/{0}' if uv else '{0}')
    refs = [fmt.format(i+1) for i in range(len(g.positions))]
    for part in g.parts:
        lines.append(f'g submesh_{part.slot}')
        ix = part.indices
        if part.mode == 4:
            lines.extend(f'f {refs[a]} {refs[b]} {refs[c]}' for a,b,c in zip(*[iter(ix)]*3))
        elif part.mode == 1:
            lines.extend(f'l {a+1} {b+1}' for a,b in zip(*[iter(ix)]*2))
        else:
            lines.append(('p ' if part.mode==0 else 'l ')+' '.join(str(i+1) for i in ix))
    return ('\n'.join(lines)+'\n').encode()


class Gltf:
    def __init__(self):
        self.doc = dict(asset={'version': '2.0', 'generator': 'ExAstrisKit'}, scene=0,
                        scenes=[{'nodes': []}])
        self.buf = bytearray()

    def add(self, table, record):
        entries = self.doc.setdefault(table, [])
        entries.append(record)
        return len(entries) - 1

    def view(self, data, target=None):
        self.buf.extend(bytes(-len(self.buf) % 4))
        view = dict(buffer=0, byteOffset=len(self.buf), byteLength=len(data))
        if target is not None:
            view['target'] = target
        self.buf.extend(data)
        return self.add('bufferViews', view)

    def accessor(self, rows, kind, component=5126, target=None, *, bounds=False):
        width = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}[kind]
        code = {5123: 'H', 5125: 'I', 5126: 'f'}[component]
        if kind == 'SCALAR':
            data = struct.pack(f'<{len(rows)}{code}', *rows)
        else:
            pack = struct.Struct(f'<{width}{code}').pack
            data = b''.join(pack(*row) for row in rows)
        acc = dict(bufferView=self.view(data, target), componentType=component,
                   count=len(rows), type=kind)
        if bounds:
            if kind == 'SCALAR':
                acc.update(min=[min(rows)], max=[max(rows)])
            else:
                acc.update(min=list(map(min, zip(*rows))), max=list(map(max, zip(*rows))))
        return self.add('accessors', acc)

    def finish(self, binary):
        self.doc['buffers'] = [{'byteLength': len(self.buf)}]
        if not binary:
            self.doc['buffers'][0]['uri'] = ('data:application/octet-stream;base64,'
                                             + base64.b64encode(self.buf).decode('ascii'))
        head = json.dumps(self.doc, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        head = head.encode('utf-8', errors='backslashreplace')
        if not binary:
            return head
        head += b' ' * (-len(head) % 4)
        buf = self.buf + bytes(-len(self.buf) % 4)
        return (struct.pack('<4sIII4s', b'glTF', 2, 28 + len(head) + len(buf), len(head), b'JSON')
                + head + struct.pack('<I4s', len(buf), b'BIN\0') + buf)


def normalized_rotation(q):
    length = math.hypot(*q)
    if not length or not math.isfinite(length):
        raise ValueError('invalid rotation quaternion')
    return [value / length for value in q]


def gltf_rotation(q):
    x, y, z, w = normalized_rotation(q)
    return [-x, -y, z, w]


def gltf_attributes(writer, g, *, source_color=True):
    vertex_count = len(g.positions)
    if vertex_count > (1 << 24) + 1:
        raise ValueError('too many vertices for exact float32 _UNITY_VERTEX_ID values')
    add = writer.accessor
    attrs = {'POSITION': add(g.positions, 'VEC3', target=34962, bounds=True)}
    # An importer can split or reorder vertices; keep the original skin JSON row key.
    attrs['_UNITY_VERTEX_ID'] = add(range(vertex_count), 'SCALAR', target=34962)
    if g.normals:
        attrs['NORMAL'] = add(g.normals, 'VEC3', target=34962)
    if g.tangents:
        attrs['TANGENT'] = add(g.tangents, 'VEC4', target=34962)
    if source_color and g.colors and len(g.colors[0]) in (3, 4):
        # Game colors can encode shader masks.
        attrs['_UNITY_COLOR'] = add(g.colors, f'VEC{len(g.colors[0])}', target=34962)
    for slot, uv in enumerate(g.uvs.values()):
        attrs[f'TEXCOORD_{slot}'] = add([(u, 1-v) for u, v in uv], 'VEC2', target=34962)
    return attrs


def gltf_primitive(writer, part, attrs):
    return dict(attributes=attrs, indices=writer.accessor(part.indices, 'SCALAR', 5125, 34963),
                mode=part.mode, extras={'unitySubMesh': part.slot})


def gltf(g, binary):
    """One mesh, one shared vertex bank. Preserve source vertex indices."""
    writer = Gltf()
    writer.doc['scenes'][0]['nodes'] = [0]
    writer.doc.update(nodes=[dict(name=g.name, mesh=0)],
                      meshes=[dict(name=g.name, primitives=[], extras=dict(unityUVChannels=list(g.uvs)))],
                      bufferViews=[], accessors=[])
    attrs = gltf_attributes(writer, g)
    writer.doc['meshes'][0]['primitives'] = [gltf_primitive(writer, part, attrs) for part in g.parts]
    return writer.finish(binary)


# FBX 7.4 binary: 32-bit end offsets, 13-byte end-of-scope records.
def _array(code, values):
    values = list(values)
    data = zlib.compress(struct.pack(f'<{len(values)}{code}',*values), 2)
    return code.encode() + struct.pack('<III',len(values),1,len(data)) + data


def _prop(value):
    if isinstance(value,bytes):
        return value
    if isinstance(value,str):
        data = value.encode('utf-8')
        return b'S' + struct.pack('<I',len(data)) + data
    if isinstance(value,float):
        return b'D' + struct.pack('<d',value)
    return b'I' + struct.pack('<i',value)


def _node(key, *values, children=()):
    return key.encode('ascii'), len(values), b''.join(map(_prop, values)), children


def _fbx_binary(nodes):
    version = struct.pack('<I',7400)
    buf = bytearray(b'Kaydara FBX Binary  \x00\x1a\x00' + version)
    def write(items):
        for key, count, props, children in items:
            start = len(buf)
            buf.extend(struct.pack('<IIIB',0,count,len(props),len(key)) + key + props)
            if children:
                write(children)
            struct.pack_into('<I',buf,start,len(buf))
        buf.extend(bytes(13))
    write(nodes)
    buf.extend(bytes.fromhex('fabcab09d0c8d466b176fb831cf7267e')+bytes(4))
    buf.extend(bytes(16-len(buf)%16)+version+bytes(120)+bytes.fromhex('f85a8c6adef5d97eece90ce3758f290b'))
    return bytes(buf)


def fbx(g):
    if any(p.mode != 4 for p in g.parts):
        raise ValueError('FBX supports polygon meshes only; use GLB or OBJ for lines/points')
    N = _node
    def ref(i):
        return b'L'+struct.pack('<q',i)
    def layer_element(kind, i, label, mapping, reference, *values):
        return N('LayerElement'+kind,i,children=[N('Version',101),N('Name',label),
                 N('MappingInformationType',mapping),N('ReferenceInformationType',reference),*values])
    def layer_ref(kind,i=0):
        return N('LayerElement',children=[N('Type','LayerElement'+kind),N('TypedIndex',i)])

    props = [N('P',name,'int','Integer','',value) for name,value in (
        ('UpAxis',1),('UpAxisSign',1),('FrontAxis',2),('FrontAxisSign',1),('CoordAxis',0),('CoordAxisSign',1))]
    props += [N('P',key,'double','Number','',100.) for key in ('UnitScaleFactor','OriginalUnitScaleFactor')]
    idx = [i for p in g.parts for i in p.indices]
    poly = idx.copy()
    poly[2::3] = [~i for i in idx[2::3]]
    geo = [N('GeometryVersion',124),N('Vertices',_array('d',chain.from_iterable(g.positions))),
           N('PolygonVertexIndex',_array('i',poly))]
    layers = [[] for _ in range(max(1,len(g.uvs)))]
    if g.normals:
        geo.append(layer_element('Normal',0,'','ByVertice','Direct',N('Normals',_array('d',chain.from_iterable(g.normals)))))
        layers[0].append(layer_ref('Normal'))
    for j,(slot,uv) in enumerate(g.uvs.items()):
        geo.append(layer_element('UV',j,f'UV{slot}','ByPolygonVertex','IndexToDirect',
                      N('UV',_array('d',chain.from_iterable(uv))),N('UVIndex',_array('i',idx))))
        layers[j].append(layer_ref('UV',j))
    # Neutral slots preserve submesh boundaries without reading game materials.
    geo.append(layer_element('Material',0,'','ByPolygon','IndexToDirect',
          N('Materials',_array('i',(j for j,p in enumerate(g.parts) for _ in range(len(p.indices)//3))))))
    layers[0].append(layer_ref('Material'))
    for i, layer in enumerate(layers):
        geo.append(N('Layer',i,children=[N('Version',100),*layer]))
    objects = [N('Geometry',ref(1),g.name+'\0\1Geometry','Mesh',children=geo),
               N('Model',ref(2),g.name+'\0\1Model','Mesh',children=[N('Version',232),N('Properties70'),N('Culling','CullingOff')])]
    links = [N('C','OO',ref(1),ref(2)), N('C','OO',ref(2),ref(0))]
    for j,p in enumerate(g.parts):
        objects.append(N('Material',ref(3+j),f'submesh_{p.slot}\0\1Material','',children=[N('Version',102),N('ShadingModel','lambert'),N('Properties70')]))
        links.append(N('C','OO',ref(3+j),ref(2)))
    return _fbx_binary([
        N('FBXHeaderExtension',children=[N('FBXHeaderVersion',1003),N('FBXVersion',7400),N('Creator','ExAstrisKit')]),
        N('GlobalSettings',children=[N('Version',1000),N('Properties70',children=props)]),
        N('Definitions',children=[N('Version',100),N('Count',len(objects)),
          *(N('ObjectType',kind,children=[N('Count',cnt)]) for kind,cnt in [('Geometry',1),('Model',1),('Material',len(g.parts))])]),
        N('Objects',children=objects),N('Connections',children=links)])


WRITERS = {'obj':obj,'fbx':fbx,'glb':lambda g: gltf(g,True),'gltf':lambda g: gltf(g,False)}

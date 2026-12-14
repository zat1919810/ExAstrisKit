"""Offline tests for mesh, skin, skeleton, and model publication helpers."""

from pathlib import Path
import json
import math
import sqlite3
import struct
import sys
import tempfile
import unittest
import zlib
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mesh_data
import mesh_formats
import model_export
import rig_data
from character_animation import animation_roots, animation_selector, attach_clip, euler_quaternion, stream_value
from character_export import morph_frames, skin_bindings


def submesh(first_byte, index_count, base_vertex=0, topology=0):
    return SimpleNamespace(
        firstByte=first_byte,
        indexCount=index_count,
        baseVertex=base_vertex,
        topology=topology,
    )


def identity_pose():
    return [
        SimpleNamespace(**{
            f"e{row}{column}": int(row == column)
            for row in range(4)
            for column in range(4)
        })
    ]


def geometry_fixture():
    return mesh_data.Geometry(
        name="Fixture",
        positions=[(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)],
        normals=[],
        tangents=[],
        colors=[],
        uvs={},
        parts=[mesh_data.Part(slot=0, mode=4, indices=[0, 2, 1])],
    )


class ModelAnimationTests(unittest.TestCase):
    def test_nested_animator_and_duplicate_paths(self):
        nodes = [dict(id=str(i), game_object=str(i + 10), name=name, parent=parent)
                 for i, (name, parent) in enumerate([('Model', None), ('Rig', '0'), ('hip', '1'), ('hip', '0'),
                                                     ('face', '0'), ('face', '0')])]
        anim = SimpleNamespace(type=SimpleNamespace(name='Animator'), get_raw_data=lambda: struct.pack('<iq', 0, 11))
        roots = dict(animation_roots(SimpleNamespace(objects={5: anim}), dict(nodes=nodes, roots=['0'])))
        self.assertEqual(roots['0'][zlib.crc32(b'Rig/hip')], 2)
        self.assertEqual(roots['1'][zlib.crc32(b'hip')], 2)
        self.assertIsNone(roots['0'][zlib.crc32(b'face')])
        self.assertEqual(animation_selector('clip.fbx#-42'), ('clip.fbx', -42))

    def test_animation_bakes_dense_rotation_and_streamed_steps(self):
        writer = mesh_formats.Gltf()
        writer.add('nodes', dict(name='Root'))
        writer.add('nodes', dict(name='Bone'))
        clip = dict(name='fixture', start=2., stop=2.25, rate=8., flags=dict(loop_time=True),
                    dense=dict(begin=2., rate=8., samples=[[0., 0., 0., 1.], [0., 0., -1., 0.], [0., 0., 1., 0.]]),
                    streamed=[[[-3.4028234663852886e38, 0., 0., 0., 99.],
                               [2., 0., 0., 0., value], [2.125, 0., 0., 0., 2 * value]] for value in (1., 2., 3.)],
                    inline_curves={}, events=[], constant=[1., 1., 1.])
        clip['bindings'] = [dict(path_hash=17, kind=kind, storage=storage, offset=0, dimension=width,
                                 is_pptr=False, class_id=4, custom_type=0)
                            for kind, storage, width in [('rotation', 'dense', 4), ('position', 'streamed', 3),
                                                         ('scale', 'constant', 3)]]
        roots = [('0', {17: 1})]
        ref = dict(bundle='clip.ab', id='9')
        rejected = attach_clip(writer, roots + [('1', {17: 1})], ref, clip)
        self.assertEqual(rejected['status'], 'ambiguous_root')
        self.assertNotIn('animations', writer.doc)
        result = attach_clip(writer, roots, ref, clip)
        self.assertEqual(result['channels'], 3)
        anim = writer.doc['animations'][0]
        self.assertEqual(anim['extras']['unityAnimationRootId'], '0')
        self.assertEqual([entry['target']['node'] for entry in anim['channels']], [1, 1, 1])

        def data(index):
            acc = writer.doc['accessors'][index]
            view = writer.doc['bufferViews'][acc['bufferView']]
            first = view['byteOffset']
            last = first + view['byteLength']
            return tuple(value for (value,) in struct.iter_unpack('<f', writer.buf[first:last]))

        rotation, translation, scale = anim['samplers']
        self.assertEqual(data(rotation['input']), (0., 0.125, 0.25))
        self.assertEqual(writer.doc['accessors'][rotation['input']]['max'], [0.25])
        q = data(rotation['output'])
        self.assertEqual(q[4:8], q[8:12])
        self.assertEqual(translation['interpolation'], 'STEP')
        self.assertEqual(data(translation['output']), (1., 2., -3., 2., 4., -6., 2., 4., -6.))
        self.assertEqual(data(scale['input']), (0., 0.25))

    def test_euler_order_changes_rotation(self):
        expected = 0.5, 0.5, -0.5, 0.5
        self.assertLess(math.dist(euler_quaternion((90., 90., 0.), 0), expected), 1e-12)
        self.assertAlmostEqual(euler_quaternion((90., 90., 0.), 2)[2], 0.5)

    def test_streamed_samples_follow_cubic_and_clamp(self):
        keys = [(0.25, 8., -4., 2., 1.), (0.75, 0., 0., 0., 2.)]
        times = [k[0] for k in keys]
        self.assertEqual(stream_value(times, keys, 0.), 1.)
        self.assertEqual(stream_value(times, keys, .5), 1.375)
        self.assertEqual(stream_value(times, keys, .75), 2.)
        self.assertEqual(stream_value(times, keys, 1.), 2.)


class MeshDataTests(unittest.TestCase):
    def test_blendshape_keeps_sparse_indices_and_multiple_frames(self):
        key = dict(x=0.25, y=-0.0, z=-0.125)
        zero = dict(x=0.0, y=0.0, z=0.0)
        shapes = dict(
            channels=[dict(name="face.smile", nameHash=0xFFFFFFFE, frameIndex=0, frameCount=2)],
            shapes=[dict(firstVertex=0, vertexCount=1, hasNormals=False, hasTangents=True),
                    dict(firstVertex=1, vertexCount=1, hasNormals=True, hasTangents=False)],
            fullWeights=[25.0, 100.0],
            vertices=[dict(index=3, vertex=key, normal=zero, tangent=key),
                      dict(index=3, vertex=key, normal=key, tangent=zero)],
        )
        result = mesh_data.blendshape_data(shapes, 5)
        self.assertEqual(result['channels'], [dict(name="face.smile", name_hash=0xFFFFFFFE,
                                                   first_frame=0, frame_count=2)])
        self.assertEqual(result['frames'], [dict(weight=25.0, first_delta=0, delta_count=1,
                                                 has_normals=False, has_tangents=True),
                                            dict(weight=100.0, first_delta=1, delta_count=1,
                                                 has_normals=True, has_tangents=False)])
        self.assertEqual(result['deltas'][0]['vertex_index'], 3)
        self.assertEqual(struct.pack('<3f', *result['deltas'][0]['tangent']), struct.pack('<3f', 0.25, -0.0, -0.125))
        with self.assertRaisesRegex(ValueError, 'vertex index 3'):
            mesh_data.blendshape_data(shapes, 3)
        shapes['shapes'][1]['vertexCount'] = 2
        with self.assertRaisesRegex(ValueError, 'frame delta range'):
            mesh_data.blendshape_data(shapes, 5)
        shapes['channels'][0]['frameCount'] = 3
        with self.assertRaisesRegex(ValueError, 'channel frame range'):
            mesh_data.blendshape_data(shapes, 5)

    def test_interleaved_stream_alignment_and_dimension_flags(self):
        data = bytearray(48)
        struct.pack_into("<3f", data, 0, 1.0, 2.0, 3.0)
        struct.pack_into("<3f", data, 12, 4.0, 5.0, 6.0)
        struct.pack_into("<2f", data, 32, 0.25, 0.5)
        struct.pack_into("<2f", data, 40, 0.75, 1.0)
        channels = [
            SimpleNamespace(stream=0, offset=0, format=0, dimension=0x83),
            SimpleNamespace(stream=0, offset=0, format=0, dimension=0),
            SimpleNamespace(stream=0, offset=0, format=0, dimension=0),
            SimpleNamespace(stream=0, offset=0, format=0, dimension=0),
            SimpleNamespace(stream=1, offset=0, format=0, dimension=0xF2),
        ]
        vertex_data = SimpleNamespace(m_DataSize=data, m_VertexCount=2, m_Channels=channels)

        result = mesh_data.interleaved(vertex_data, {"position", "uv0"})

        self.assertEqual(result["position"], [(1.0, 2.0, 3.0), (4.0, 5.0, 6.0)])
        self.assertEqual(result["uv0"], [(0.25, 0.5), (0.75, 1.0)])

    def test_16_and_32_bit_indices_apply_base_vertex(self):
        cases = ((0, "<3H"), (1, "<3I"))
        for index_format, encoding in cases:
            with self.subTest(index_format=index_format):
                mesh = SimpleNamespace(
                    m_IndexFormat=index_format,
                    m_CompressedMesh=None,
                    m_IndexBuffer=struct.pack(encoding, 0, 1, 2),
                    m_SubMeshes=[submesh(0, 3, base_vertex=4)],
                )

                result = mesh_data.parts(mesh, 7)

                self.assertEqual(result[0].indices, [4, 6, 5])

    def test_geometry_reflects_z_and_reverses_triangle_winding(self):
        vertex_data = SimpleNamespace(
            m_DataSize=struct.pack("<9f", 0, 0, 1, 1, 0, 2, 0, 1, 3),
            m_VertexCount=3,
            m_Channels=[SimpleNamespace(stream=0, offset=0, format=0, dimension=3)],
        )
        mesh = SimpleNamespace(
            m_Name="Triangle",
            m_CompressedMesh=SimpleNamespace(
                m_Vertices=SimpleNamespace(m_NumItems=0),
                m_Triangles=SimpleNamespace(m_NumItems=0),
            ),
            m_VertexData=vertex_data,
            m_IndexFormat=0,
            m_IndexBuffer=struct.pack("<3H", 0, 1, 2),
            m_SubMeshes=[submesh(0, 3)],
        )

        result = mesh_data.geometry(mesh)

        self.assertEqual(result.positions, [(0.0, 0.0, -1.0), (1.0, 0.0, -2.0), (0.0, 1.0, -3.0)])
        self.assertEqual(result.parts[0].indices, [0, 2, 1])

    def test_packed_skin_computes_fourth_weight_as_remainder(self):
        weights, joints = mesh_data.packed_skin([10, 10, 5], [1, 2, 3, 4], 1)

        self.assertEqual(joints, [[1, 2, 3, 4]])
        self.assertEqual(weights[0][:3], [10 / 31, 10 / 31, 5 / 31])
        self.assertEqual(weights[0][3], 6 / 31)

    def test_skin_preserves_weights_and_ignores_zero_weight_invalid_slot(self):
        mesh = SimpleNamespace(
            m_BindPose=identity_pose(),
            m_VariableBoneCountWeights=SimpleNamespace(m_Data=[]),
            m_CompressedMesh=SimpleNamespace(m_Vertices=SimpleNamespace(m_NumItems=0)),
            m_RootBoneNameHash=3,
            m_BoneNameHashes=[9],
        )
        raw_weights = [(0.2, 0.2, 0.0, 0.2)]
        raw_joints = [(0, 0, 999, 0)]

        with patch.object(mesh_data, "channels", return_value=(1, {
            "weights": raw_weights,
            "joints": raw_joints,
        })):
            result = mesh_data.skin_data(mesh)

        self.assertEqual(result["weights"], raw_weights)
        self.assertEqual(result["joint_indices"], raw_joints)
        self.assertEqual(result["used_slots"], [0])
        self.assertAlmostEqual(result["max_weight_sum_error"], 0.4)

    def test_skin_rejects_positive_weight_with_out_of_range_joint(self):
        mesh = SimpleNamespace(
            m_BindPose=identity_pose(),
            m_VariableBoneCountWeights=SimpleNamespace(m_Data=[]),
            m_CompressedMesh=SimpleNamespace(m_Vertices=SimpleNamespace(m_NumItems=0)),
            m_RootBoneNameHash=0,
            m_BoneNameHashes=[],
        )
        with patch.object(mesh_data, "channels", return_value=(1, {
            "weights": [(1.0,)],
            "joints": [(1,)],
        })):
            with self.assertRaisesRegex(ValueError, "invalid joint/weight"):
                mesh_data.skin_data(mesh)

    def test_skin_without_bind_pose_is_an_empty_slot(self):
        mesh = SimpleNamespace(
            m_BindPose=[],
            m_CompressedMesh=SimpleNamespace(
                m_Weights=SimpleNamespace(m_NumItems=0),
                m_BoneIndices=SimpleNamespace(m_NumItems=0),
            ),
            m_VertexData=SimpleNamespace(m_Channels=[]),
        )

        self.assertIsNone(mesh_data.skin_data(mesh))

    def test_skin_channels_without_bind_pose_are_reported(self):
        compressed = SimpleNamespace(
            m_Weights=SimpleNamespace(m_NumItems=1),
            m_BoneIndices=SimpleNamespace(m_NumItems=1),
        )
        mesh = SimpleNamespace(
            m_BindPose=[],
            m_CompressedMesh=compressed,
            m_VertexData=SimpleNamespace(m_Channels=[]),
        )

        with self.assertRaisesRegex(ValueError, "without bind poses"):
            mesh_data.skin_data(mesh)

        channels = [SimpleNamespace(dimension=0) for _ in range(12)]
        channels.append(SimpleNamespace(dimension=3))
        mesh.m_CompressedMesh.m_Weights.m_NumItems = 0
        mesh.m_CompressedMesh.m_BoneIndices.m_NumItems = 0
        mesh.m_VertexData.m_Channels = channels

        with self.assertRaisesRegex(ValueError, "without bind poses"):
            mesh_data.skin_data(mesh)

        mesh.m_VertexData.m_Channels = []
        mesh.m_VariableBoneCountWeights = SimpleNamespace(m_Data=[1])

        with self.assertRaisesRegex(ValueError, "without bind poses"):
            mesh_data.skin_data(mesh)


class RigDataTests(unittest.TestCase):
    def test_hierarchy_multiplies_parent_and_local_transforms(self):
        identity_rotation = [0.0, 0.0, 0.0, 1.0]
        nodes = {
            "root": {
                "parent": None,
                "local": {"position": [10.0, 0.0, 0.0], "rotation": identity_rotation, "scale": [1.0] * 3},
            },
            "child": {
                "parent": "root",
                "local": {"position": [2.0, 0.0, 0.0], "rotation": identity_rotation, "scale": [1.0] * 3},
            },
        }

        result = rig_data.hierarchy(nodes, ["root"], {"root": ["child"]})

        self.assertEqual([node["parent"] for node in result], [None, "root"])
        self.assertEqual(nodes["child"]["world_matrix"][0][3], 12.0)

    def test_hierarchy_rejects_unreachable_parent_cycle(self):
        local = {"position": [0.0] * 3, "rotation": [0.0, 0.0, 0.0, 1.0], "scale": [1.0] * 3}
        nodes = {
            "a": {"parent": "b", "local": local.copy()},
            "b": {"parent": "a", "local": local.copy()},
        }

        with self.assertRaisesRegex(ValueError, "unreachable"):
            rig_data.hierarchy(nodes, [], {"a": ["b"], "b": ["a"]})


class ModelFormatTests(unittest.TestCase):
    def test_glb_lengths_and_source_id_scalar_accessor(self):
        payload = mesh_formats.gltf(geometry_fixture(), binary=True)
        magic, version, total, json_length, json_kind = struct.unpack_from("<4sIII4s", payload)

        self.assertEqual((magic, version, total, json_kind), (b"glTF", 2, len(payload), b"JSON"))
        document = json.loads(payload[20:20 + json_length])
        binary_offset = 20 + json_length
        binary_length, binary_kind = struct.unpack_from("<I4s", payload, binary_offset)
        binary = payload[binary_offset + 8:]
        self.assertEqual((binary_length, binary_kind), (len(binary), b"BIN\0"))
        self.assertEqual(document["buffers"][0]["byteLength"], len(binary))
        accessor_index = document["meshes"][0]["primitives"][0]["attributes"]["_UNITY_VERTEX_ID"]
        accessor = document["accessors"][accessor_index]
        view = document["bufferViews"][accessor["bufferView"]]
        start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)

        self.assertEqual((accessor["type"], accessor["componentType"], accessor["count"]), ("SCALAR", 5126, 3))
        self.assertEqual(struct.unpack_from("<3f", binary, start), (0.0, 1.0, 2.0))

    def test_assembled_skin_uses_weighted_slots_and_reflects_bind_matrix(self):
        bind = [[1, 0, 0, 2], [0, 1, 0, 3], [0, 0, 1, 4], [0, 0, 0, 1]]
        skin = dict(used_slots=[0, 2], bind_poses=[bind, bind, bind],
                    joint_indices=[[0, 2, 99]], weights=[[0.25, 0.5, 0]])
        renderer = {'bones': ['bone', None, 'bone', 'extra']}

        joints, matrices, indices, weights = skin_bindings(renderer, {'bone': 9}, skin)

        self.assertEqual(joints, [9])
        self.assertEqual(matrices[0], (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 2, 3, -4, 1))
        self.assertEqual(indices, [[0, 0, 0, 0]])
        self.assertEqual(weights, [[1., 0., 0., 0.]])
        with self.assertRaisesRegex(ValueError, 'weighted bone slot 2'):
            skin_bindings({'bones': ['bone', None]}, {'bone': 9}, skin)

    def test_assembled_morph_interpolates_two_native_frames(self):
        data = dict(channels=[dict(name='face.smile', first_frame=0, frame_count=2)],
                    frames=[dict(weight=weight, first_delta=i, delta_count=1, has_normals=False,
                                 has_tangents=False) for i, weight in enumerate((40., 100.))],
                    deltas=[dict(vertex_index=1, position=(0., 0., z)) for z in (0.25, 1.)])

        frames, weights = morph_frames(data, geometry_fixture(), [70.])

        self.assertEqual(weights, [0.5, 0.5])
        self.assertEqual([frame['unityWeight'] for frame, _ in frames], [40., 100.])
        self.assertEqual(frames[1][1]['POSITION'], [(0., 0., 0.), (0., 0., -1.), (0., 0., 0.)])

    def test_output_refuses_same_name_and_digest_conflict(self):
        class FixedDigest:
            def hexdigest(self):
                return "a" * 64

        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "game_catalog").mkdir()
            output = model_export.Output(work, "mesh")
            with patch.object(model_export, "sha256", side_effect=lambda _data: FixedDigest()):
                output.save("same", "obj", b"first")
                with self.assertRaisesRegex(ValueError, "file conflict"):
                    output.save("same", "obj", b"different")

    def test_bundle_and_path_id_select_mesh_without_prefab_enumeration(self):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE bundles(name TEXT)")
        db.execute("INSERT INTO bundles VALUES ('fixture.bundle')")
        mesh = SimpleNamespace(
            type=SimpleNamespace(name="Mesh"),
            path_id=42,
            peek_name=lambda: "FixtureMesh",
        )
        library = SimpleNamespace(
            db=db,
            load=lambda _bundle: SimpleNamespace(objects={42: mesh}),
        )
        report = {"empty_mesh_slots": []}

        with patch.object(model_export, "asset_objects", side_effect=AssertionError("enumerated bundle")):
            result = list(model_export.mesh_selection(library, "fixture.bundle", "", 42, report))

        self.assertEqual(result, [("fixture.bundle", "42", "FixtureMesh", [])])

    def test_skin_export_keeps_weights_when_renderer_has_an_extra_bone_slot(self):
        mesh = SimpleNamespace(
            m_Name='Fixture', m_BindPose=identity_pose(), m_VariableBoneCountWeights=None,
            m_CompressedMesh=SimpleNamespace(m_Vertices=SimpleNamespace(m_NumItems=0)),
            m_VertexData=SimpleNamespace(m_VertexCount=1, m_DataSize=b'', m_Channels=[]),
            m_RootBoneNameHash=0, m_BoneNameHashes=[],
        )
        renderer = dict(bundle='actor.ab', prefab_id='20', renderer_id='12',
                        bones=['15', '16'], missing_bone_slots=[])
        report = dict(command='skin', skipped=[], warnings=[], exports=[])
        source = SimpleNamespace(load=lambda bundle: SimpleNamespace(objects={42: object()}))

        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            (work / 'game_catalog').mkdir()
            out = model_export.Output(work, 'skin')
            with patch.object(model_export, 'read_mesh', return_value=mesh):
                model_export.export_mesh(source, 'model.ab', '42', 'Fixture', [renderer], [], out, report)
            filename = report['exports'][0]['files'][0]['file']
            data = json.loads((out.dir / filename).read_bytes())

        self.assertEqual(data['weights'], [[1.0]])
        self.assertEqual(data['renderers'][0]['bones'], ['15', '16'])
        self.assertEqual(report['warnings'][0]['renderer'], '12')
        self.assertEqual(report['warnings'][0]['renderer_slots'], 2)
        self.assertEqual(report['warnings'][0]['bind_poses'], 1)


if __name__ == "__main__":
    unittest.main()

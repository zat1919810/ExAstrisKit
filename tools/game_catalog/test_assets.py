"""Offline tests for asset export, animation storage, and component decoding."""

from base64 import b64decode
from io import BytesIO
import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from animation_data import read_animation, read_streamed
from asset_export import pointer_record, serialized_fields
from character_animation import bake_track, sampling_times
from audio_export import VOICE_TABLE_XOR, external_voice_rows
from model_export import encoded
from prefab_export import component_fields
from shader_export import CHARACTER_SHADER_CAB, MaterialShaders, SHADER_PROFILES
from unity_export import path_index, preview_candidates


def pack(fmt, *values):
    return struct.pack("<" + fmt, *values)


def unity_text(value):
    raw = value.encode('utf-8')
    return pack('i', len(raw)) + raw + bytes(-len(raw) % 4)


def model_component_fields(kind, raw):
    component = SimpleNamespace(
        type=SimpleNamespace(name='MonoBehaviour'),
        assets_file=SimpleNamespace(unity_version='2020.3.45f1', header=SimpleNamespace(endian='<')),
        get_raw_data=lambda: raw,
        read_typetree=Mock(side_effect=ValueError('unread fields')),
        parse_monobehaviour_head=lambda: SimpleNamespace(
            m_Name='', m_Enabled=1,
            m_GameObject=SimpleNamespace(m_FileID=0, m_PathID=19),
            m_Script=SimpleNamespace(m_FileID=0, m_PathID=7),
        ),
    )
    return component_fields(component, lambda file, path: dict(file_id=file, path_id=str(path)),
                            lambda *_: ('Assembly-CSharp.dll', '', kind))


def binding(path, attribute, class_id):
    return pack("IIiqiBB2x", path, attribute, 0, 0, class_id, 0, 0)


def sample_clip(acl_type, dense_data, stream_data, clip_bindings):
    # Streamed scalar, dense vector and one constant scalar.
    float_samples = dense_data if acl_type == 0 else b""
    acl_samples = dense_data if acl_type == 16 else b""
    return b"".join((
        pack("i4s", 4, b"Test"), bytes(4), pack("2ii5i", 0, 0, acl_type, *([0] * 5)),
        pack("fi6fI", 30, 0, *([0] * 6), 0),
        bytes(68 + 4 + 2 * (40 + 4 + 16) + 4 + 4 + 172),
        pack("i", len(stream_data) // 4), stream_data, pack("I", 1),
        pack("iIffi", 1, 3, 30, 0, len(float_samples) // 4), float_samples,
        pack("i5i4fi", acl_type, 3, 0, 0, 0, 0, 1, 2, 1, 1, len(acl_samples)),
        acl_samples, bytes(-len(acl_samples) % 4), pack("if", 1, 0.25),
        pack("6f", 0, 1, 0, 0, 0, 0), bytes(3 * 4 + 12),
        pack("i", len(clip_bindings)), *clip_bindings, bytes(4 + 4 + 4),
    ))


class AssetExportTests(unittest.TestCase):
    def test_shader_profile_requires_exact_bundle_even_with_one_indexed_cab_match(self):
        full = SHADER_PROFILES['full']
        hq = SHADER_PROFILES['hq-taau-on']
        lib = SimpleNamespace(index={full: (CHARACTER_SHADER_CAB,)}, load=Mock())
        ref = dict(status='indexed', cab=CHARACTER_SHADER_CAB, bundle=full, path_id='9007199254740993')
        resolver = MaterialShaders(lib, None, 'hq-taau-on')
        result = resolver.get(ref)
        self.assertEqual((result['status'], result['bundle']), ('profile_not_indexed', hq))
        lib.index[hq] = ('cab-other',)
        self.assertEqual(resolver.get(ref)['status'], 'profile_cab_mismatch')
        lib.load.assert_not_called()

    def test_unity_paths_keep_ambiguous_names_unbound(self):
        nodes = [dict(id='1', parent=None, name='Rig'),
                 dict(id='2', parent='1', name='Bone'),
                 dict(id='3', parent='1', name='Bone')]
        self.assertEqual(list(path_index(nodes).values()), ['', None])

    def test_timeline_preview_candidate_requires_conflict_free_isolated_prefab(self):
        row = dict(track_id='123', status='not_preloaded', track_type='AnimationTrack',
                   kind='IsolatePrefabAnim', empty=False, hook_type=0, hook_path='', hook_parent='')
        self.assertEqual(preview_candidates(dict(review_bindings=False, bindings=[row])), {'123': row})
        self.assertEqual(preview_candidates(dict(review_bindings=True, bindings=[row])), {})
        self.assertEqual(preview_candidates(dict(review_bindings=False, bindings=[dict(row, hook_type=1)])), {})

    def test_unity_bake_preserves_source_axis(self):
        source = dict(start=0.0, stop=1.0, rate=30.0, constant=[1., 2., 3.],
                      dense=dict(begin=0., rate=30., samples=[]))
        position = dict(storage='constant', offset=0, dimension=3, kind='position')
        grid = sampling_times(source, [position])
        self.assertEqual(bake_track(source, position, *grid, unity_space=True)[1][0], [1., 2., 3.])
        self.assertEqual(bake_track(source, position, *grid)[1][0], (1., 2., -3.))

    def test_asset_strings_keep_surrogate_escapes_in_utf8_json(self):
        value = {"name": "材质" + b"\xff".decode("utf-8", "surrogateescape")}
        document = encoded(value).decode("utf-8")
        self.assertIn("材质", document)
        self.assertEqual(json.loads(document), value)

    def test_external_voice_preserves_nonconsecutive_row_ids(self):
        def row(id_):
            return pack("6I2f", id_, 0, 0, 0, 0, 0, 1, 2)

        table = pack("iH2si", 1, 2, b"AB", 2) + row(1) + row(4)
        body = bytes(value ^ VOICE_TABLE_XOR[i % 4] for i, value in enumerate(table))
        apk = SimpleNamespace(open=lambda _: BytesIO(pack("4sI", b"EVLC", len(body)) + body))
        rows = dict(external_voice_rows(apk))
        self.assertEqual(list(rows), [1, 4])
        self.assertEqual(rows[4]["name"], "AB")
        self.assertEqual(rows[4]["duration"], {"Chinese": 1, "Japanese": 2})

    def test_component_keeps_raw_bytes_and_header_when_tree_is_incomplete(self):
        raw = b'\x00\x80\xff'
        component = SimpleNamespace(
            type=SimpleNamespace(name="MonoBehaviour"),
            read_typetree=Mock(side_effect=ValueError("unread fields")),
            get_raw_data=lambda: raw,
            parse_monobehaviour_head=lambda: SimpleNamespace(
                m_Name="controller", m_Enabled=1,
                m_GameObject=SimpleNamespace(m_FileID=0, m_PathID=19),
                m_Script=SimpleNamespace(m_FileID=2, m_PathID=9007199254740993),
            ),
        )
        result = component_fields(component, lambda file, path: dict(file_id=file, path_id=str(path)))
        self.assertEqual(result['status'], 'raw')
        self.assertEqual(result['raw_bytes'], len(raw))
        self.assertEqual(b64decode(result['raw_base64'], validate=True), raw)
        self.assertEqual(result['header']['m_Script'], dict(file_id=2, path_id='9007199254740993'))
        self.assertNotIn('fields', result)

    def test_animal_model_field_preserves_unread_component_bytes(self):
        path = 'Assets/Res/Prefabs/Animal/Fox/P_Fox.prefab'
        tail = pack('if', 7, 0.5)
        raw = bytes(32) + unity_text(path) + tail
        result = model_component_fields('Entity_Animal', raw)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['fields']['model_prefab_paths'], [dict(path=path, offset=32)])
        self.assertEqual(result['unknown_ranges'][0]['offset'], len(raw) - len(tail))
        self.assertEqual(b64decode(result['raw_base64']), raw)

    def test_character_model_fields_require_aligned_strings_and_keep_variants(self):
        scene = 'Assets/Res/Prefabs/Characters/Hero/P_Scene.prefab'
        battle = 'Assets/Res/Prefabs/Characters/Hero/P_Battle.prefab'
        unrelated = 'Assets/Res/Prefabs/Effect/P_Effect.prefab'
        # The battle path appears first as unframed bytes and later as a Unity string.
        unframed = bytes(4) + battle.encode('ascii')
        unframed += bytes(-len(unframed) % 4)
        raw = bytes(44) + unity_text(scene) + unframed + unity_text(unrelated) + unity_text(battle)
        result = model_component_fields('EntityComp_CharacterMeshCtrl', raw)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual([ref['path'] for ref in result['fields']['model_prefab_paths']], [scene, battle])

    def test_dense_storage_and_bindings(self):
        stream = pack("fii4f", 0, 1, 0, 1, 2, 3, 4) + pack("fi", float("inf"), 0)
        bindings = [binding(0, 89, 95), binding(17, 1, 4), binding(18, 92, 95)]
        for acl_type, data in ((16, pack("4H", 1, 32768, 65535, 0)), (0, pack("3f", -2, 0, 2))):
            with self.subTest(acl_type=acl_type):
                raw = sample_clip(acl_type, data, stream, bindings)
                clip = read_animation(raw, lambda file, path: None, {0: "", 17: "root/hip"})
                self.assertEqual(clip["dense"]["samples"], [[-2.0, 0.0, 2.0]])
                self.assertEqual(clip["constant"], [0.25])
                self.assertEqual(clip["streamed"], [[[0.0, 1.0, 2.0, 3.0, 4.0]]])
                self.assertEqual([x["path"] for x in clip["bindings"]], ["", "root/hip", None])

    def test_animation_rejects_nonzero_acl_padding_and_trailing_bytes(self):
        stream = pack("fii4f", 0, 1, 0, 0, 0, 0, 0)
        bindings = [binding(0, 89, 95), binding(17, 1, 4), binding(18, 92, 95)]
        raw = sample_clip(16, pack("4H", 1, 32768, 65535, 1), stream, bindings)
        with self.assertRaisesRegex(ValueError, "ACL sample byte count"):
            read_animation(raw, lambda file, path: None, {})
        raw = sample_clip(16, pack("3H", 1, 32768, 65535), stream, bindings)
        with self.assertRaisesRegex(ValueError, "unparsed bytes"):
            read_animation(raw + bytes(4), lambda file, path: None, {})

    def test_streamed_curve_rejects_duplicate_component_at_one_time(self):
        raw = pack("fi", 0.0, 2) + pack("i4f", 0, 0, 0, 0, 0) * 2
        with self.assertRaisesRegex(ValueError, "duplicate StreamedClip key"):
            read_streamed(raw, 2)

    def test_material_preserves_property_order_and_unresolved_identity(self):
        lib = SimpleNamespace(by_cab={"cab-a": ["b2", "b1"]})
        sf = SimpleNamespace(objects={}, externals=[SimpleNamespace(path="archive:/test/CAB-a")])
        source = {"m_Floats": [("p", 0.123456789), ("p", 2.0)],
                  "m_Shader": {"m_FileID": 1, "m_PathID": -9007199254740993}}
        data = serialized_fields(source, lambda file, path: pointer_record(lib, "source", sf, file, path))
        self.assertEqual(data["m_Floats"], [["p", 0.123456789], ["p", 2.0]])
        self.assertEqual(data["m_Shader"]["path_id"], "-9007199254740993")
        self.assertEqual(data["m_Shader"]["status"], "ambiguous_cab")
        self.assertEqual(data["m_Shader"]["indexed_candidates"], ["b1", "b2"])

"""Offline regression tests. No game files or running editor required."""

import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cache
import catalog
import content
import manifest


class SerializedTables(unittest.TestCase):
    def test_tokens_outside_strings_only(self):
        obj = manifest.decode(
            rb'{"text":"quote: \"$iref:3\"","ref":$iref:7,"v":{"$type":4,-0.3,0,2e2}}'
        )
        self.assertEqual(obj["text"], 'quote: "$iref:3"')
        self.assertEqual(obj["ref"], {"$iref": 7})
        self.assertEqual(obj["v"]["$coords"], [-0.3, 0, 200])
        with self.assertRaises(json.JSONDecodeError):
            manifest.decode(b'{"invalid": $ref:bad}')

    def test_length_and_duplicate_keys(self):
        entries = [{"$k": 5, "$v": 1}, {"$k": 5, "$v": 2}]
        self.assertEqual(manifest.items({"$rlength": 1, "$rcontent": entries}), entries)
        with self.assertRaises(ValueError):
            manifest.items({"$rlength": 3, "$rcontent": entries})
        with self.assertRaises(ValueError):
            manifest.items({"$plength": 1, "$pcontent": [0, 0]}, "p")

    def test_positions_keep_file_order_and_types(self):
        p = {"$type": "2|UnityEngine.Vector3, Test", "$coords": [0, 1, 2]}
        rotation = {"$type": "3|UnityEngine.Quaternion, Test", "$coords": [0, 0, 0, 1]}
        a = {
            "$type": "1|Test.Spawn, Test",
            "nodeId": 4,
            "isActiveDefault": True,
            "defaultPosition": p,
            "defaultRotation": rotation,
        }
        b = {
            "$type": 1,
            "nodeId": 4,
            "isActiveDefault": False,
            "position": {"$type": 2, "$coords": [0, 1, 4]},
            "eulerAngle": {"$type": 2, "$coords": [0, 180, 0]},
        }
        root = {"rootId": 3, "nodeData": {"$rlength": 2, "$rcontent": [{"$k": 4, "$v": a}, b]}}
        one, two = content.unpack_nodes(root)
        self.assertEqual(one[:4], (3, 0, 4, "Test.Spawn"))
        self.assertEqual(two[:4], (3, 1, 4, "Test.Spawn"))
        self.assertEqual(one[-5:], ("quaternion", 0, 0, 0, 1))
        self.assertEqual(two[-5:], ("euler", 0, 180, 0, None))
        a["nodeId"] = 5
        with self.assertRaises(ValueError):
            list(content.unpack_nodes(root))

    def test_paths_must_be_relative(self):
        for path in ("../out", "C:/path", "a/../b", "//server/file", "/a", "a\\b", "a/./b", "a:stream"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                manifest.check_path(path)
        self.assertEqual(manifest.check_path("ab/a.b"), "ab/a.b")


class Plans(unittest.TestCase):
    def test_cycle_and_preloads(self):
        db = sqlite3.connect(":memory:")
        db.executescript("""
            CREATE TABLE deps(src,dst);
            INSERT INTO deps VALUES ('a','b'), ('b','c'), ('c','b'), ('p','c'), ('p','extra');
            CREATE TABLE scenes(scene,asset); INSERT INTO scenes VALUES ('s','scene.prefab');
            CREATE TABLE preloads(scene,slot,asset); INSERT INTO preloads VALUES ('s',0,'actor.prefab');
            CREATE TABLE assets(path,bundle); INSERT INTO assets VALUES ('scene.prefab','a'),('actor.prefab','p');
            CREATE TABLE bundles(name); INSERT INTO bundles VALUES ('a'),('p');
        """)
        self.assertEqual(set(catalog.plan(db, "scene.prefab")), {"a", "b", "c"})
        self.assertEqual(catalog.plan(db, "s", True)["c"], (1, "p"))
        self.assertEqual(catalog.plan(db, "S", True), catalog.plan(db, "s", True))
        self.assertEqual(set(catalog.plan(db, "s", True)), {"a", "b", "c", "p", "extra"})
        with self.assertRaises(ValueError):
            catalog.plan(db, "nonexistent")

    def test_preserve_existing_index_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "catalog.sqlite"
            path.write_bytes(b"existing")
            with self.assertRaises(FileNotFoundError):
                catalog.build(root, root, False, False)
            self.assertEqual(path.read_bytes(), b"existing")


class IncrementalCache(unittest.TestCase):
    def test_invalidated_file_and_failure_cleanup(self):
        db = sqlite3.connect(":memory:")
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            cache, "reader_version", return_value="r1"
        ), patch.object(cache, "inspect_bundle") as inspect:
            root = Path(tmp)
            path = root / "decrypted/test.ab"
            path.parent.mkdir()
            path.write_bytes(b"test")
            inspect.return_value = ("cab-a", ["cab-b"], [(1, "Mesh", "X", 3)], [], {})

            def run(tag="hash1", force=False):
                return cache.scan(db, root, [("test.ab", "download", tag)], force)

            self.assertEqual(run()["read"], 1)
            self.assertEqual(run()["hit"], 1)
            self.assertEqual(inspect.call_count, 1)
            self.assertEqual(run("hash2")["read"], 1)
            self.assertEqual(run("hash2", True)["read"], 1)
            path.write_bytes(b"changed")
            inspect.side_effect = ValueError("bad layout")
            self.assertEqual(run("hash2")["error"], 1)
            for table in ["objects", "external", "scanned"]:
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)
            self.assertIn("bad layout", db.execute("SELECT error FROM failures").fetchone()[0])
            inspect.side_effect = None
            self.assertEqual(run("hash2")["read"], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM failures").fetchone()[0], 0)

    def test_inline_texture_bounds(self):
        raw = bytes(80) + struct.pack("<I", 16) + bytes(16) + bytes(16)
        self.assertEqual(cache.inline_info(raw, 0, 16, 2, 2, 4, 1, "tex"), ("inline", 84))
        self.assertEqual(
            cache.inline_info(bytes(100), 0, 0, 0, 0, 4, 1, "Font Texture"), ("empty_font", 0)
        )
        for bad in (raw[:-1], raw + b"a", raw[:-1] + b"x"):
            with self.assertRaises(ValueError):
                cache.inline_info(bad, 0, 16, 2, 2, 4, 1, "tex")
        with self.assertRaises(ValueError):
            cache.inline_info(raw, 0, 16, 2, 3, 4, 1, "tex")


if __name__ == "__main__":
    unittest.main()

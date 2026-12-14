"""Offline tests; all archives and script payloads below are synthetic."""

from hashlib import md5
import os
from pathlib import Path
import sqlite3
import struct
import sys
import tempfile
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog
import bundle_codec as codec
import exports
import manifest
import story
from story_binary import Reader, clip, payload, timeline
import unpack


def fixture(mode=5):
    import lz4.block

    data = b"A" * 277 + b"tail!"
    block = bytes([0xF1]) + b"A" + b"\x01\x00\xff\x02\x05" + b"tail!" if mode == 5 else data
    info = (
        bytes(16)
        + struct.pack(">IIIHIqqI", 1, len(data), len(block), mode, 1, 0, len(data), 4)
        + b"CAB-test\0"
    )
    table = lz4.block.compress(info, store_size=False)
    pos = codec.align16(64 + len(table))
    raw = bytearray(pos)
    raw[: len(codec.PREFIX)] = codec.PREFIX
    codec.HEADER.pack_into(raw, len(codec.PREFIX), pos + len(block), len(table), len(info), 0x243)
    raw[64 : 64 + len(table)] = table
    return bytes(raw) + block


class BundleTests(unittest.TestCase):
    def test_raw_and_variant_to_standard(self):
        for mode in [0, 5]:
            data = codec.rewrite(fixture(mode=mode))
            info, blocks, pos, total = codec.layout(data, True)
            self.assertEqual(blocks, [(282, 282, 0)])
            self.assertEqual(data[pos:], b"A" * 277 + b"tail!")
            self.assertEqual(total, 282)

    def test_extended_lengths_and_matches(self):
        import lz4.block

        block = bytes([0xF1]) + b"A" + b"\x01\x00\xff\x02\x05" + b"tail!"
        raw = lz4.block.decompress(codec.normalize_tokens(block), uncompressed_size=282)
        self.assertEqual(raw, b"A" * 277 + b"tail!")
        literal = bytes([15, 255, 1]) + bytes(271)
        self.assertEqual(codec.normalize_tokens(literal), bytes([240]) + literal[1:])
        for bad in [b"", b"\x0f", b"\x06bad", b"\x01X\x01", b"\xf1X\x01\x00\xff"]:
            with self.assertRaises(ValueError):
                codec.normalize_tokens(bad)

    def test_reject_bad_bounds_and_other_layouts(self):
        for bad in (
            fixture()[:-1],
            fixture() + b"!",
            fixture(mode=2),
            b"not an archive",
            b"X" + fixture()[1:],
        ):
            with self.assertRaises(ValueError):
                codec.rewrite(bad)
        raw = bytearray(fixture())
        struct.pack_into(">I", raw, len(codec.PREFIX) + 12, 0xFFFFFFFF)
        with self.assertRaises(ValueError):
            codec.rewrite(raw)

    def test_no_ambiguous_windows_outputs(self):
        for bad in (
            "NUL.txt",
            "a/COM1",
            "aux./x",
            "LPT3.ab",
            "a\x00b",
            "foo|bar",
            "..",
            "a/\\b",
            "a//x",
            "C:foo",
        ):
            with self.assertRaises(ValueError):
                manifest.check_path(bad)

    def test_resume_tamper_and_repair(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            work = root / "work"
            (work / "game_catalog").mkdir(parents=True)
            raw = fixture()
            digest = md5(raw).hexdigest()
            (root / "apk").mkdir()
            with ZipFile(root / "apk/base.apk", "w") as z:
                z.writestr("assets/ab/a.ab", raw)
            src = root / "data/files/Download/ab/b.ab"
            src.parent.mkdir(parents=True)
            src.write_bytes(raw)
            db = sqlite3.connect(":memory:", uri=True)
            db.executescript(
                "CREATE TABLE bundles(name,file);CREATE TABLE files(path,origin,bytes,md5);"
            )
            for name, origin in [("a.ab", "apk"), ("b.ab", "download")]:
                db.execute("INSERT INTO bundles VALUES(?,?)", (name, "ab/" + name))
                db.execute(
                    "INSERT INTO files VALUES(?,?,?,?)", ("ab/" + name, origin, len(raw), digest)
                )

            def run(**kw):
                return unpack.run(db, root, work, None, workers=1, **kw)

            self.assertEqual(run()["written"], 2)
            self.assertEqual(run()["hit"], 2)
            db.commit()
            self.assertEqual(catalog.registered_bundles(db, work / "game_catalog"), {"a.ab", "b.ab"})
            a = manifest.cache_path(work, "apk", "a.ab")
            b = manifest.cache_path(work, "download", "b.ab")
            self.assertEqual(a.read_bytes(), b.read_bytes())
            before = a.stat()
            a.write_bytes(a.read_bytes()[:-1] + b"?")
            os.utime(a, ns=(before.st_atime_ns, before.st_mtime_ns))
            from contextlib import redirect_stderr
            from io import StringIO

            with redirect_stderr(StringIO()):
                self.assertEqual(run(action="check")["error"], 1)
            self.assertEqual(a.read_bytes()[-1:], b"?")
            self.assertEqual(run(action="repair")["repaired"], 1)
            self.assertEqual(a.read_bytes(), b.read_bytes())
            self.assertEqual(src.read_bytes(), raw)
            self.assertFalse(list(work.rglob("*.part")))

    def test_unmanaged_conflict_and_source_mismatch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src = root / "data/files/Download/ab/b.ab"
            src.parent.mkdir(parents=True)
            raw = fixture()
            src.write_bytes(raw)
            dest = root / "x.ab"
            dest.write_bytes(b"mine")
            job = ("b.ab", "download", len(raw), md5(raw).hexdigest(), dest, None, "repair", True)
            source = unpack.Sources(root)
            self.assertEqual(unpack.convert(source, job)[0], "error")
            self.assertEqual(dest.read_bytes(), b"mine")
            dest.write_bytes(codec.rewrite(raw))
            self.assertEqual(unpack.convert(source, job)[0], "matched")
            src.write_bytes(raw[:-1])
            self.assertEqual(unpack.convert(source, job)[0], "error")
            source.close()


class StoryTests(unittest.TestCase):
    def test_guarded_reader(self):
        for bad in [-1, 100001, 2**30]:
            with self.assertRaises(ValueError):
                Reader(struct.pack("<i", bad)).text()
            with self.assertRaises(ValueError):
                Reader(struct.pack("<i", bad)).refs()
        with self.assertRaises(ValueError):
            Reader(struct.pack("<i", 2)).flag()
        with self.assertRaises(ValueError):
            Reader(b"abc").ptr()
        with self.assertRaises(ValueError):
            timeline(Reader(bytes(40)))

    def test_frame_times_with_subframes(self):
        asset = 2**60 + 9
        blob = (
            struct.pack("<iddiqddiq4d", 1, 1.25, 0.1, 0, asset, 2, 1.5, 0, -9, 0, 0, -1, -1)
            + bytes(32)
            + bytes(56)
        )
        c, ap, cp = clip(Reader(blob), -9, 30)
        self.assertEqual((c["start_frame"], c["end_frame"], ap, cp), (37.5, 97.5, (0, asset), (0, 0)))
        with self.assertRaises(ValueError):
            clip(Reader(blob), 9, 30)
        with self.assertRaises(ValueError):
            clip(Reader(blob[:-1]), -9, 30)

    def test_face_arrays_and_null_lip(self):
        raw = struct.pack("<ffiqiif", 1.0, 0.4, 0, 0, 1, 0, 1.0) + struct.pack(
            "<ififfi", 1, 0.25, 2, 0.5, 0.75, 0
        )
        face = payload("FaceClip", Reader(raw), lambda p: p, None)
        self.assertEqual([face["brows"], face["eyes"], face["mouth"]], [[0.25], [0.5, 0.75], []])
        lip = payload("LipClip", Reader(bytes(20)), lambda p: None, None)
        self.assertIsNone(lip["lip_curves"])
        with self.assertRaises(ValueError):
            payload("FaceClip", Reader(raw + b"X"), lambda p: p, None)

    def test_bad_slot_quarantines_other_candidates(self):
        def sample():
            tracks = [
                dict(output=i, type=k, id=str(i), clips=["1"], static_targets=[])
                for i, k in enumerate(("FaceTrack", "BodyTrack"))
            ]
            entries = [dict(index=i, code=14, empty=False, prefab="a") for i in range(2)]
            return tracks, entries

        tracks, entries = sample()
        self.assertFalse(story.link_bindings(tracks, entries, {"a"}))
        self.assertEqual(tracks[1]["prefab"], "a")
        for code, value in [("index", 7), ("code", 15), ("index", 1), ("empty", True)]:
            tracks, entries = sample()
            entries[0][code] = value
            self.assertTrue(story.link_bindings(tracks, entries, {"a"}))
            self.assertFalse(any("prefab" in t for t in tracks))
        tracks, entries = sample()
        tracks[1]["static_targets"] = [{"id": "55"}]
        self.assertTrue(story.link_bindings(tracks, entries, {"a"}))
        self.assertEqual(entries[1]["status"], "also_static")

    def test_event_name_is_not_a_unique_match(self):
        clips = [
            dict(type="AudioClip", data={"event": "x"}, uid="1", start=0, end=1),
            dict(type="LipClip", data={"lip_curves": {"name": "x"}}, uid="2", start=0.25, end=1.5),
        ]
        self.assertTrue(story.audio_links(clips)[0]["unique"])
        clips.append(dict(clips[0], uid="3", start=2, end=3))
        links = story.audio_links(clips)
        self.assertEqual([x["overlap"] for x in links], [0.75, 0])
        self.assertFalse(any(x["unique"] for x in links))

    def test_png_orientation_and_bounds(self):
        self.assertEqual(exports.decode_pixels(b"abcDEF", 1, 2, 3).tobytes(), b"DEFabc")
        with self.assertRaises(ValueError):
            exports.decode_pixels(b"bad", 6, 6, 50)
        with self.assertRaises(ValueError):
            exports.decode_pixels(b"", 65535, 10, 50)


if __name__ == "__main__":
    unittest.main()

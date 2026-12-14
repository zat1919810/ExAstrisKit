"""Exports for tools downstream of the archive reader. No editor is required."""

from collections import Counter
from functools import lru_cache
import gc
from hashlib import sha256
import json
import math
import re
import struct

from library import Library
from reports import write_csv
from story_binary import Reader
from unpack import publish
import cache


def lip_map(db, work, filter_text=""):
    lib = Library(db, work)
    rows = []
    links = []
    for path, bundle in lip_assets(db, filter_text):
        sf = lib.load(bundle)
        (obj,) = [
            o
            for o in sf.objects.values()
            if o.type.name == "MonoBehaviour" and lib.kind(o) == "LipAnimationClipLink"
        ]
        r = Reader.mono(obj)
        layers = []
        for layer in range(r.count(36)):
            refs = {}
            for slot in "NHS":
                ref = lib.ref(sf, r.ptr())
                if ref and ref["type"] != "AnimationClip":
                    raise ValueError(f"unexpected lip asset in {path}")
                refs[slot] = ref
                rows.append(
                    [path, layer, slot, *[(ref or {}).get(k) for k in ("name", "bundle", "id")]]
                )
            layers.append(refs)
        r.end()
        links.append(dict(asset=path, bundle=bundle, id=str(obj.path_id), layers=layers))
    dest = work / "game_catalog" / ("lip_map" if not filter_text else "lip_map_" + slug(filter_text))
    write_csv(
        dest.with_suffix(".csv"), ["link", "layer", "slot", "animation", "bundle", "path_id"], rows
    )
    dest.with_suffix(".json").write_text(
        json.dumps(links, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    print(f"{len(links)} links, {sum(bool(r[5]) for r in rows)}/{len(rows)} assigned: {dest}.json")


def lip_assets(db, filter_text):
    rows = db.execute(
        """SELECT path,bundle FROM assets WHERE path LIKE '%LipAnimationClip.asset'
                    AND instr(lower(path),lower(?)) ORDER BY path""",
        (filter_text,),
    ).fetchall()
    if not rows:
        raise ValueError("no matching LipAnimationClip assets")
    return rows


def slug(name):
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", name or "unnamed")[:60] or "unnamed"


@lru_cache(maxsize=3)
def astc_decoder(block):
    import astc_encoder as astc

    cfg = astc.ASTCConfig(
        astc.ASTCProfile.LDR,
        block,
        block,
        block_z=1,
        quality=100,
        flags=astc.ASTCConfigFlags.USE_DECODE_UNORM8,
    )
    return astc.ASTCContext(cfg)


def decode_pixels(data, w, h, fmt):
    """Mip zero preview, with the same vertical orientation as UnityPy. No gamma adjustment."""
    from PIL import Image

    if not 0 < w <= 8192 or not 0 < h <= 8192 or w * h > 32 * 1024 * 1024:
        raise ValueError("image dimension limit")
    if fmt in (48, 49, 50, 34, 47):
        block = {48: 4, 49: 5, 50: 6, 34: 4, 47: 4}[fmt]
        n = ((w + block - 1) // block) * ((h + block - 1) // block) * (8 if fmt == 34 else 16)
        if len(data) < n:
            raise ValueError("truncated compressed image")
        if fmt in (34, 47):
            import texture2ddecoder as tex

            pixels = (tex.decode_etc1 if fmt == 34 else tex.decode_etc2a8)(data[:n], w, h)
            image = Image.frombytes("RGBA", (w, h), pixels, "raw", "BGRA")
        else:
            import astc_encoder as astc

            img = astc.ASTCImage(astc.ASTCType.U8, w, h, 1)
            astc_decoder(block).decompress(data[:n], img, astc.ASTCSwizzle.from_str("RGBA"))
            image = Image.frombytes("RGBA", (w, h), img.data)
    elif fmt in (1, 3, 4, 63):
        mode, raw = {1: ("RGBA", "A"), 3: ("RGB", "RGB"), 4: ("RGBA", "RGBA"), 63: ("RGB", "R")}[fmt]
        image = Image.frombytes(mode, (w, h), data, "raw", raw)
    elif fmt == 17:
        if len(data) < 8 * w * h:
            raise ValueError("truncated half channels")

        def clamp(x):
            return max(0, min(255, round(x * 255))) if math.isfinite(x) else 0

        image = Image.frombytes(
            "RGBA", (w, h), bytes(clamp(x) for x, in struct.iter_unpack("<e", data[: 8 * w * h]))
        )
    else:
        raise ValueError(f"unsupported texture format: {fmt}")
    return image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)


def texture_bytes(sf, o, row):
    pid, width, height, fmt, mips, storage, offset, size = row
    if cache.texture_info(o, sf.environment, o.peek_name()) != row:
        raise ValueError("texture index mismatch")
    raw = o.get_raw_data()
    base = ((struct.unpack_from("<I", raw)[0] + 7) & ~3) + 8
    wrap = struct.unpack_from("<5I", raw, base + 56)
    if storage == "inline":
        data = raw[offset : offset + size]
    else:
        stream = sf.environment.get_cab(storage)
        stream.Position = offset
        data = stream.read_bytes(size)
    if len(data) != size:
        raise ValueError("truncated texture")
    return data, wrap


def textures(db, work, selected, filter_text="", raw=False, allow_empty=False):
    lib = Library(db, work)
    if not selected and not filter_text:
        raise ValueError("use a target or --name for textures")
    if selected:
        for name in selected:
            lib.file(name)
    out = work / "game_catalog" / "textures"
    if not out.resolve().is_relative_to(work.resolve()):
        raise ValueError("texture output outside work")
    out.mkdir(exist_ok=True)
    rows = db.execute(
        """SELECT s.bundle,o.name,t.path_id,t.width,t.height,t.format,t.mips,t.storage,t.offset,t.size
       FROM obj.textures t JOIN obj.objects o USING(source,path_id) JOIN obj.scanned s ON s.id=o.source
       WHERE t.size>0 AND instr(lower(o.name),lower(?)) ORDER BY s.bundle,t.path_id""",
        (filter_text,),
    )
    manifest = []
    counts = Counter()
    for name, label, *row in rows:
        if name not in lib.index or selected is not None and name not in selected:
            continue
        pid, w, h, fmt, mips, storage, offset, size = row
        sf = lib.load(name)
        data, wrap = texture_bytes(sf, sf.objects[pid], tuple(row))
        digest = sha256(data).hexdigest()
        stem = f"t_{slug(label)}_{pid}_{digest[:16]}"
        dest = out / (stem + (".bin" if raw else ".png"))
        if raw:
            buf = data
        else:
            from io import BytesIO

            fp = BytesIO()
            decode_pixels(data, w, h, fmt).save(fp, format="PNG", compress_level=2)
            buf = fp.getvalue()
        if dest.is_symlink():
            raise ValueError(f"unexpected link: {dest}")
        if dest.exists():
            if dest.read_bytes() != buf:
                raise ValueError(f"file conflict, move it and retry: {dest}")
            counts["identical"] += 1
        else:
            publish(dest, buf, None)
            counts["written"] += 1
        manifest.append(
            [dest.name, name, str(pid), label, w, h, fmt, mips, *wrap, digest, sha256(buf).hexdigest()]
        )
        if len(manifest) % 50 == 0:
            gc.collect()
    if not manifest and allow_empty:
        print("No non-empty textures in selection.")
        return
    if not manifest:
        raise ValueError("no matching indexed textures (run scan first)")
    prefix = "raw" if raw else "png"
    key = sha256(json.dumps(manifest).encode()).hexdigest()[:12]
    output = out / f"{prefix}_{key}.csv"
    write_csv(
        output,
        "file bundle path_id name width height format source_mips wrap_u wrap_v wrap_w lightmap color_space source_sha256 output_sha256".split(),
        manifest,
    )
    print(dict(counts, total=len(manifest)))
    print(output)

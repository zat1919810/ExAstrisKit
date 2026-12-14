"""Build a Windows distribution from the local 3.11 x64 runtime and whitelisted code only.

Run from a Windows checkout with a full CPython 3.11 x64 installation, a populated
tools/pylibs directory (see requirements.txt), and the docs at the repository root:

    py -3.11 tools/game_catalog/package_win.py --name ExAstrisKit-2.8-dev-win64
"""

import argparse
from pathlib import Path
import hashlib
import io
import os
import sys
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LIBS = HERE.parent / "pylibs"
DEFAULT_NAME = "ExAstrisKit-2.8-dev-win64"
PACKAGES = {
    "archspec",
    "astc_encoder",
    "attr",
    "attrs",
    "brotli.py",
    "_brotli.cp311-win_amd64.pyd",
    "fsspec",
    "lz4",
    "PIL",
    "texture2ddecoder",
    "tpk_ar",
    "UnityPy",
}
METADATA = {
    "archspec",
    "astc_encoder_py",
    "attrs",
    "brotli",
    "fsspec",
    "lz4",
    "pillow",
    "texture2ddecoder",
    "tpk_ar",
    "unitypy",
}
CODE = (
    "animation_data animator_data asset_export audio_export bundle_codec cache catalog character_animation character_export cloth_data "
    "component_data components content exports launch library manifest mesh_data mesh_formats model_export model_materials "
    "mono_data nodecanvas prefab_export reports rig_data scene_data scene_export shader_export smolv "
    "story story_binary test_assets test_catalog test_models test_unpack timelines unity_export unpack"
).split()
STDLIB = set(
    "asyncio collections concurrent ctypes dbm email encodings html http importlib json logging multiprocessing pydoc_data re sqlite3 tomllib unittest urllib wsgiref xml xmlrpc zoneinfo".split()
)


def pack(release_name=DEFAULT_NAME, dist=ROOT / "dist"):
    if sys.platform != "win32" or sys.version_info[:2] != (3, 11) or sys.maxsize < 2**32:
        raise SystemExit("Package with Python 3.11 x64 on Windows")
    if not LIBS.is_dir():
        raise SystemExit("Missing tools/pylibs; install requirements.txt into it or extract it from a release ZIP")
    py = Path(sys.base_prefix)
    dist = Path(dist)
    dist.mkdir(parents=True, exist_ok=True)
    target = dist / (release_name + ".zip")
    tmp = target.with_suffix(".part")
    written = {}
    with ZipFile(tmp, "w", compression=ZIP_DEFLATED, compresslevel=6) as z:

        def add(path, data):
            if isinstance(data, Path):
                data = data.read_bytes()
            if path in written:
                raise ValueError(f"duplicate {path}")
            written[path] = hashlib.sha256(data).hexdigest()
            z.writestr(release_name + "/" + path, data)

        for mod in CODE:
            add("tools/game_catalog/" + mod + ".py", HERE / (mod + ".py"))
        for script in sorted((HERE / "unity").rglob("*.cs")):
            add("tools/game_catalog/" + script.relative_to(HERE).as_posix(), script)
        add("Start.cmd", (ROOT / "Start.cmd").read_text().replace("\n", "\r\n").encode("ascii"))
        for doc in ("README.md", "README_EN.md", "GUIDE.md", "FORMAT.md", "QUICK_START.txt"):
            add(doc, ROOT / doc)
        for extra in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
            add(extra, ROOT / extra)
        for lic in sorted((ROOT / "LICENSES").iterdir()):
            if lic.is_file():
                add("LICENSES/" + lic.name, lic)
        add(
            "runtime/python311._pth",
            b"python311.zip\r\n.\r\nDLLs\r\n../tools/game_catalog\r\n../tools/pylibs\r\n",
        )
        for filename in [
            "LICENSE.txt",
            "python.exe",
            "python3.dll",
            "python311.dll",
            "vcruntime140.dll",
            "vcruntime140_1.dll",
        ]:
            add("runtime/" + filename, py / filename)
        for p in sorted((py / "DLLs").iterdir()):
            if (
                p.name in ("sqlite3.dll", "libffi-8.dll", "libcrypto-3.dll", "libssl-3.dll")
                or p.suffix == ".pyd"
                and not (
                    p.name.startswith("_test")
                    or p.stem in ("_tkinter", "_msi", "_ctypes_test", "winsound")
                )
            ):
                add("runtime/DLLs/" + p.name, p)
        buf = io.BytesIO()
        with ZipFile(buf, "w", compression=ZIP_DEFLATED) as std:
            base = py / "Lib"
            for p in sorted(base.glob("*.py")):
                if p.stem not in ("sitecustomize", "usercustomize", "antigravity", "this", "turtle"):
                    std.write(p, p.name)
            for folder in sorted(STDLIB):
                for p in sorted((base / folder).rglob("*.py")):
                    if not set(p.parts) & {"test", "tests", "__pycache__"}:
                        std.write(p, p.relative_to(base).as_posix())
        add("runtime/python311.zip", buf.getvalue())
        packages = []
        for p in sorted(LIBS.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(LIBS)
            parts = rel.parts
            first = parts[0]
            if p.is_symlink() or "__pycache__" in parts or "tests" in parts:
                continue
            if first.endswith(".dist-info") and first.split("-")[0] in METADATA:
                if p.name == "METADATA":
                    packages.append(first[:-10])
                elif p.name not in ("NOTICE", "COPYRIGHT", "WHEEL") and not p.name.startswith(
                    "LICENSE"
                ):
                    continue
            elif first in PACKAGES:
                if p.suffix not in (".py", ".pyd", ".tpk", ".json") and not p.name.startswith(
                    ("NOTICE", "COPYRIGHT", "LICENSE")
                ):
                    continue
                if first == "PIL" and p.suffix == ".pyd" and not p.name.startswith("_imaging.cp"):
                    continue
            else:
                continue
            add("tools/pylibs/" + rel.as_posix(), p)
        if len(packages) != len(METADATA):
            raise ValueError(f"bad package list: {packages}")
        add(
            "THIRD_PARTY.txt",
            (
                "Reduced CPython "
                + sys.version.split()[0]
                + " x64: runtime/LICENSE.txt\nIncluded dependencies (see each tools/pylibs/*.dist-info for license terms):\n"
                + "\n".join(packages)
                + "\nOptional audio decoding (vgmstream), texture encoding and UI dependencies not included.\n"
                + "See THIRD_PARTY_NOTICES.md and LICENSES/ for license details.\n"
            ).encode(),
        )
        hashes = "".join(f"{h}  {k}\n" for k, h in sorted(written.items()))
        add("SHA256SUMS.txt", hashes.encode())
    with ZipFile(tmp) as z:
        assert not z.testzip()
    os.replace(tmp, target)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    target.with_suffix(".zip.sha256").write_text(digest + "  " + target.name + "\n", encoding="ascii")
    print(f"{target} {target.stat().st_size:,} bytes, files={len(written)}, SHA256={digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default=DEFAULT_NAME, help="release folder/archive stem")
    parser.add_argument("--dist", type=Path, default=ROOT / "dist", help="output directory")
    arguments = parser.parse_args()
    pack(arguments.name, arguments.dist)

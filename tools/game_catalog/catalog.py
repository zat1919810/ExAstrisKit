"""Ex Astris | local UnityFS archives and independent resource exports."""

import argparse
from contextlib import closing
from zipfile import BadZipFile
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
from zipfile import ZipFile

TOOLS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(TOOLS / "pylibs")]
import cache
import content
import manifest
from reports import report, write_csv
from asset_export import ASSET_KINDS

MODEL_COMMANDS = {
    "mesh": "export individual meshes to OBJ / FBX / GLB / glTF",
    "skeleton": "export a prefab Transform tree or Avatar skeleton to JSON",
    "skin": "export per-vertex weights, joint slots and inverse binds to JSON",
    "blendshape": "export native BlendShape channels, frames and vertex deltas to JSON",
    "prefab": "export a prefab hierarchy with component fields and references to JSON",
    "model": "assemble a prefab's meshes, skins, morphs, textures and optional animation into GLB / glTF",
}


def build(root, out, verify, with_skills):
    start = time.perf_counter()
    with tempfile.TemporaryDirectory(dir=out) as folder:
        temp = Path(folder) / "catalog.sqlite"
        db = sqlite3.connect(temp)
        db.execute("PRAGMA temp_store=MEMORY")
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with ZipFile(root / "apk/base.apk") as apk:
                manifest.inventory(db, root, apk, verify)
                manifest.scenes(db, apk)
                content.gameplay(db, apk)
                if with_skills:
                    content.skills(db, out.parent, apk)
            db.commit()
            if (
                db.execute("PRAGMA quick_check").fetchone() != ("ok",)
                or db.execute("PRAGMA foreign_key_check").fetchone()
            ):
                raise ValueError("database integrity check failed")
        finally:
            db.close()
        os.replace(temp, out / temp.name)
    print(f"Index ready in {time.perf_counter()-start:.2f}s: {out / temp.name}")


def plan(db, target, scene=False):
    if scene:
        key = db.execute("SELECT scene FROM scenes WHERE scene=? COLLATE NOCASE", (target,)).fetchone()
        seeds = manifest.scene_seeds(db, key[0]) if key else []
    else:
        seeds = list(
            db.execute(
                """SELECT bundle,path FROM assets WHERE path=?
                  UNION SELECT name,name FROM bundles WHERE name=?""",
                (target, target),
            )
        )
    if not seeds:
        raise ValueError("expected an exact asset path, bundle name or --scene key; use find first")
    return manifest.closure(db, seeds)


def bundle_rows(db, chosen=None):
    if chosen is None:
        return db.execute("""SELECT b.name,f.origin,f.md5 FROM bundles b JOIN files f ON b.file=f.path
                          ORDER BY b.name""")
    return (
        db.execute(
            """SELECT b.name,f.origin,f.md5 FROM bundles b JOIN files f ON b.file=f.path
                        WHERE b.name=?""",
            (n,),
        ).fetchone()
        for n in chosen
    )


def export_plan(db, root, target, scene, dest=None, *, chosen=None):
    if chosen is None:
        chosen = plan(db, target, scene)
    result = []
    for bundle, (level, via) in chosen.items():
        origin, path, size, md5 = db.execute(
            """SELECT f.origin,f.path,f.bytes,f.md5 FROM bundles b
                   JOIN files f ON b.file=f.path WHERE b.name=?""",
            (bundle,),
        ).fetchone()
        local = manifest.cache_path(root, origin, bundle)
        result.append(
            (level, via, origin, path, size, md5, local.relative_to(root).as_posix(), local.is_file())
        )
    if scene:
        for row in db.execute(
            """SELECT f.origin,f.path,f.bytes,f.md5 FROM audio a
                         JOIN files f ON a.file=f.path WHERE a.scene=? COLLATE NOCASE ORDER BY f.path""",
            (target,),
        ):
            result.append((0, "wwiseBank", *row, None, None))
    if dest:
        write_csv(
            dest,
            ["depth", "via", "origin", "file", "source_bytes", "md5", "unity_cache", "cache_exists"],
            result,
        )
    return {
        "bundles": len(chosen),
        "audio_files": len(result) - len(chosen),
        "source_bytes": sum(row[4] for row in result),
        "cache_missing": sum(row[-1] is False for row in result),
    }


def read_db(path):
    if not path.is_file():
        raise ValueError(f"Missing {path.name} in {path.parent}; run build, then unpack and scan")
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    # Portable installs may have no writable operating-system temp directory.
    db.execute("PRAGMA temp_store=MEMORY")
    return db


def attach_cache(db, out):
    path = out / "objects.sqlite"
    if not path.is_file():
        raise ValueError("missing objects.sqlite; run scan first")
    db.execute("ATTACH DATABASE ? AS obj", (path.as_uri() + "?mode=ro",))


def unpack_bundles(db, source, work, chosen, jobs, verify, action="normal"):
    import unpack

    result = unpack.run(db, source, work, chosen, jobs, verify, action)
    print(json.dumps(result), flush=True)
    if result.get("error"):
        raise ValueError(f"Unpack incomplete: {work/'game_catalog/unpack_errors.csv'}")


def scan_bundles(db, work, chosen, force=False):
    with closing(sqlite3.connect(work / "game_catalog/objects.sqlite")) as objdb:
        objdb.execute("PRAGMA temp_store=MEMORY")
        result = cache.scan(objdb, work, bundle_rows(db, chosen), force)
        print(json.dumps(result), flush=True)
        if result.get("error"):
            raise ValueError("Scan incomplete: see failures table in objects.sqlite")


def registered_bundles(db, out):
    receipts = out / "receipts.sqlite"
    if not receipts.is_file():
        raise ValueError("no receipts yet; run prepare or unpack")
    db.execute("ATTACH DATABASE ? AS receipt", (receipts.as_uri() + "?mode=ro",))
    try:
        rows = db.execute("""SELECT b.name FROM bundles b JOIN files f ON b.file=f.path
            JOIN receipt.receipts r ON r.bundle=b.name AND r.origin=f.origin AND r.source_md5=f.md5""")
        chosen = {name for name, in rows}
        if not chosen:
            raise ValueError("no registered bundles for current index")
        return chosen
    finally:
        db.execute("DETACH DATABASE receipt")


def check_source(db, source):
    # Also reject a different installation before taking any fast receipt hits.
    with ZipFile(source / "apk/base.apk") as apk:
        a = manifest.decode(apk.read("assets/files_list.json"))
    b = manifest.decode((source / "data/files/Download/files_list.json").read_bytes())
    version = db.execute("SELECT value FROM metadata WHERE key='version'").fetchone()[0]
    if (
        a["versionId"] != version
        or b["versionId"] != version
        or a["fileDatas"] != b["fileDatas"]
        or a["platform"] != b["platform"]
    ):
        raise ValueError("APK, downloads or index version mismatch. Use a separate --work and build")
    physical = {p: (n, h) for p, n, h in db.execute("SELECT path,bytes,md5 FROM files")}
    if len(physical) != len(a["fileDatas"]) or any(
        physical.get(i["fileName"]) != (i["size"], i["md5"]) for i in a["fileDatas"]
    ):
        raise ValueError("manifest content differs from index; run build")


def prepare(source, work, target, scene, jobs, verify, images=False, lip=False, *, include_model_links=False):
    from exports import lip_map, lip_assets, textures
    from story import save_story

    out = work / "game_catalog"
    if not (out / "catalog.sqlite").exists():
        out.mkdir(exist_ok=True, parents=True)
        build(source, out, False, False)
    with closing(read_db(out / "catalog.sqlite")) as db:
        check_source(db, source)
        if lip:
            seeds = [(bundle, path) for path, bundle in lip_assets(db, target or "")]
            chosen = manifest.closure(db, seeds)
        else:
            chosen = plan(db, target, scene)
        print(f"Selected: {len(chosen)} bundles", flush=True)
        unpack_bundles(db, source, work, chosen, jobs, verify)
        scan_bundles(db, work, chosen)
        attach_cache(db, out)
        if include_model_links:
            from library import Library
            from model_export import model_link_seeds

            linked = manifest.closure(db, model_link_seeds(Library(db, work), target))
            extra = {name: reason for name, reason in linked.items() if name not in chosen}
            if extra:
                print(f"Linked model bundles: {len(extra)}", flush=True)
                unpack_bundles(db, source, work, extra, jobs, verify)
                scan_bundles(db, work, extra)
                chosen.update(extra)
        if lip:
            lip_map(db, work, target or "")
            return
        if scene:
            dest = save_story(db, work, target)
            export_plan(db, work, target, True, dest / "plan.csv")
        else:
            export_plan(db, work, target, False, out / "last_plan.csv", chosen=chosen)
        if images:
            textures(db, work, chosen, allow_empty=True)


def doctor(source, work):
    import importlib
    import shutil

    problems = []
    print(f"Python {sys.version.split()[0]} | source: {source} | work: {work}")
    if os.name == "nt" and len(str(work)) > 75:
        print("Warning: long output path; consider a short --work directory.")
    for mod in ("lz4.block", "UnityPy", "PIL.Image", "texture2ddecoder", "astc_encoder"):
        try:
            package = importlib.import_module(mod)
            print("OK", mod, getattr(package, "__version__", ""))
        except Exception as e:
            problems.append(f"{mod}: {e}")
    for rel in ("apk/base.apk", "data/files/Download/files_list.json"):
        if not (source / rel).is_file():
            problems.append(f"missing {source/rel}")
    if not problems and not (work / "game_catalog/catalog.sqlite").exists():
        with ZipFile(source / "apk/base.apk") as apk:
            primary = manifest.decode(apk.read("assets/files_list.json"))
        other = manifest.decode((source / "data/files/Download/files_list.json").read_bytes())
        if any(primary[key] != other[key] for key in ("versionId", "platform", "fileDatas")):
            problems.append("APK / Download mismatch")
        else:
            print("Game version:", primary["versionId"])
    base = work
    while not base.exists() and base.parent != base:
        base = base.parent
    print("Free GiB:", round(shutil.disk_usage(base).free / 2**30, 2))
    out = work / "game_catalog"
    with tempfile.TemporaryDirectory(dir=base):
        pass
    for name in ["catalog", "objects", "receipts", "components"]:
        path = out / (name + ".sqlite")
        if path.is_file():
            with closing(read_db(path)) as db:
                if (
                    db.execute("PRAGMA quick_check").fetchone() != ("ok",)
                    or db.execute("PRAGMA foreign_key_check").fetchone()
                ):
                    problems.append(f"invalid {path}")
                else:
                    print("OK", path.name)
                if name == "catalog" and not problems:
                    check_source(db, source)
                if name == "objects":
                    n = db.execute("SELECT count(*) FROM failures").fetchone()[0]
                    if n:
                        problems.append(f"{n} scan failures")
    if problems:
        raise ValueError("; ".join(problems))
    print("Ready. Missing indices are created by prepare.")


def find(db, out, args):
    if args.limit <= 0:
        raise ValueError("positive limit required")
    queries = {
        "assets": "SELECT path,bundle FROM assets WHERE instr(lower(path),lower(?))",
        "bundles": "SELECT name FROM bundles WHERE instr(lower(name),lower(?))",
        "files": "SELECT path,origin FROM files WHERE instr(lower(path),lower(?))",
        "scenes": "SELECT scene,bank FROM scenes WHERE instr(lower(scene),lower(?))",
        "objects": """SELECT o.name,o.kind,o.path_id,s.bundle FROM obj.objects o
                 JOIN obj.scanned s ON o.source=s.id JOIN files f ON f.path='ab/'||s.bundle
                 WHERE s.md5=f.md5 AND s.reader=? AND instr(lower(o.name),lower(?))""",
        "components": """SELECT class,namespace,name,path_id,bundle FROM mono.classified
                 WHERE instr(lower(class),lower(?))""",
    }
    params = [args.text, args.limit]
    if args.domain == "objects":
        attach_cache(db, out)
        params.insert(0, cache.reader_version())
    elif args.domain == "components":
        path = out / "components.sqlite"
        if not path.is_file():
            raise ValueError("run components after scan --all")
        db.execute("ATTACH DATABASE ? AS mono", (path.as_uri() + "?mode=ro",))
        if (
            db.execute("SELECT value FROM metadata WHERE key='version'").fetchone()
            != db.execute("SELECT value FROM mono.metadata WHERE key='version'").fetchone()
        ):
            raise ValueError("component index version changed; run components")
    for row in db.execute(queries[args.domain] + " ORDER BY 1 LIMIT ?", params):
        print(*row, sep="\t")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=TOOLS.parent / "exastris_extract")
    parser.add_argument(
        "--work", type=Path, help="separate writable output/cache folder (default: --root)"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser(
        "build", help="read manifests and gameplay tables; replace index only on success"
    )
    b.add_argument("--verify", action="store_true", help="also verify the MD5 of every physical file")
    b.add_argument(
        "--skills", action="store_true", help="include skill tracks via the existing UnityFS cache"
    )
    sub.add_parser("doctor", help="check sources, runtime, indices and disk space")
    sub.add_parser("components", help="classify MonoBehaviour headers after scan --all")
    from audio_export import LANGUAGES

    audio = sub.add_parser("audio", help="index Wwise soundbanks or decode selected media directly to WAV")
    selection = audio.add_mutually_exclusive_group(required=True)
    selection.add_argument("--bank", help="exact bank name, relative BNK path, or bank ID")
    selection.add_argument("--event", help="exact Wwise event name or ID")
    selection.add_argument("--media", help="exact media name, relative WEM path or media ID")
    selection.add_argument("--all", action="store_true", help="select the complete APK audio inventory")
    audio.add_argument("--language", choices=LANGUAGES)
    audio.add_argument("--index-only", action="store_true", help="write links and source locations without WAV")
    audio.add_argument("--decoder", type=Path, help="override the path to vgmstream-cli.exe")
    audio.add_argument("--jobs", type=int, default=2, help="WAV decoder processes (1–8)")
    level = sub.add_parser("scene", help="export a map chunk, sublevels and linked scene resources")
    level.add_argument("target", help="exact Assets/Res/Maps/.../Chunks prefab path or its bundle")
    level.add_argument("--include", action="append", default=[], help="add an exact sublevel or resource asset path")
    level.add_argument("--prepare", action="store_true", help="unpack and scan the scene and its dependencies first")
    lip = sub.add_parser("lips", help="prepare mouth animation bindings matching a path substring")
    lip.add_argument("--name", default="")
    lip.add_argument("--jobs", type=int, default=2)
    for model_cmd, description in MODEL_COMMANDS.items():
        p = sub.add_parser(model_cmd, help=description)
        p.add_argument("target", nargs=None if model_cmd in ("skeleton", "prefab", "model") else "?",
                       help="exact asset path or bundle")
        p.add_argument("--prepare", action="store_true", help="prepare the exact target from local sources first")
        if model_cmd not in ("skeleton", "prefab", "model"):
            p.add_argument("--name", default="", help="mesh name substring within target or current scans")
            p.add_argument("--id", type=int, help="mesh PathID; combine with a bundle for exact identity")
        if model_cmd == "mesh":
            p.add_argument("--format", choices=["obj", "fbx", "glb", "gltf", "all"], default="glb")
        if model_cmd == "model":
            p.add_argument("--format", choices=["glb", "gltf"], default="glb")
            selection = p.add_mutually_exclusive_group()
            selection.add_argument("--id", type=int, help="select one standalone Mesh by PathID in an exact bundle")
            selection.add_argument("--animation", action="append", default=[], metavar="CLIP",
                                   help="embed AnimationClips from an exact asset path or bundle; add #PathID "
                                        "to pick one clip, or repeat for more assets")
            p.add_argument("--no-textures", action="store_true", help="keep material slots without embedding images")
    for resource_cmd, kinds in ASSET_KINDS.items():
        kind = " / ".join(kinds)
        p = sub.add_parser(resource_cmd, help=f"export {kind} data and references")
        p.add_argument("target", nargs="?", help="exact asset path or bundle")
        p.add_argument("--prepare", action="store_true", help="prepare the target and optional rig first")
        p.add_argument("--name", default="", help=f"{kind} name substring within target or current scans")
        p.add_argument("--id", type=int, help=f"{kind} PathID; combine with exact bundle for its identity")
        if resource_cmd in ("animator", "behaviour", "shader"):
            p.add_argument("--all", action="store_true", help="select all matches in the current object index")
        if resource_cmd == "shader":
            p.add_argument("--builtin", action="store_true", help="read built-in shaders from the APK player data")
        if resource_cmd == "material":
            from shader_export import SHADER_PROFILES

            p.add_argument("--shader-profile", choices=SHADER_PROFILES,
                           help="export the referenced Shader and Vulkan programs for this graphics profile")
        if resource_cmd == "animation":
            p.add_argument("--rig", help="exact Avatar or prefab asset path for resolving Transform path hashes")
    for cmd in ("scan", "plan", "unpack", "prepare", "textures"):
        p = sub.add_parser(
            cmd,
            help={
                "plan": "list dependencies and source size without extracting",
                "scan": "index objects of previously unpacked bundles",
                "unpack": "convert selected original files to UnityFS (resumable)",
                "prepare": "one step: index, select, unpack, scan and export scene data",
                "textures": "export indexed textures to PNG or raw stream bytes",
            }[cmd],
        )
        p.add_argument("target", nargs="?" if cmd != "plan" else None)
        p.add_argument("--scene", action="store_true", help="target is an exact cutscene preload key")
        if cmd in ("scan", "unpack"):
            p.add_argument("--all", action="store_true")
        if cmd == "unpack":
            p.add_argument(
                "--cached",
                action="store_true",
                help="only previously registered outputs for this index",
            )
        if cmd == "prepare":
            p.add_argument("--png", action="store_true", help="also export all matching textures")
        if cmd == "textures":
            p.add_argument("--name", default="", help="texture name substring within current scans")
            p.add_argument(
                "--raw", action="store_true", help="source bytes including mip chain instead of PNG"
            )
        if cmd in ("prepare", "unpack"):
            p.add_argument("--jobs", type=int, default=2, help="worker processes (1-8)")
            p.add_argument(
                "--verify",
                action="store_true",
                help="hash outputs instead of trusting the receipt stat",
            )
        if cmd == "unpack":
            group = p.add_mutually_exclusive_group()
            group.add_argument(
                "--repair", action="store_true", help="replace mismatched managed outputs only"
            )
            group.add_argument(
                "--check", action="store_true", help="compare existing files only, never write a bundle"
            )
        if cmd == "scan":
            p.add_argument("--force", action="store_true")
    f = sub.add_parser("find", help="literal case-insensitive substring")
    f.add_argument("text")
    f.add_argument(
        "--in",
        dest="domain",
        choices=["assets", "bundles", "scenes", "objects", "files", "components"],
        default="assets",
    )
    f.add_argument("--limit", type=int, default=15)
    sub.add_parser("report", help="catalog and full scan reports")
    sub.add_parser("timelines", help="legacy static director binding inventory")
    e = sub.add_parser("story", help="extract clip timing, curves, bindings and event links")
    which = e.add_mutually_exclusive_group(required=True)
    which.add_argument("--scene", metavar="NAME")
    which.add_argument("--all", action="store_true")
    unity = sub.add_parser("unity", help="prepare an editable Unity Animator or Timeline import")
    target = unity.add_mutually_exclusive_group(required=True)
    target.add_argument("--controller", help="exact AnimatorController asset path or bundle")
    target.add_argument("--scene", help="exact director scene key")
    unity.add_argument("--rig", help="exact prefab path for the controller's Animator root")
    unity.add_argument("--prepare", action="store_true", help="unpack and scan source dependencies first")
    args = parser.parse_args(argv)
    source = args.root.resolve()
    work = (args.work or source).resolve()
    out = work / "game_catalog"
    cmd = args.command
    if work.is_relative_to((source / "data/files/Download").resolve()) or work.is_relative_to(
        (source / "apk").resolve()
    ):
        parser.error("choose --work outside Download and apk")
    if not out.resolve().is_relative_to(work):
        parser.error("game_catalog directory points outside work")
    if cmd == "doctor":
        return doctor(source, work)
    if cmd == "audio":
        from audio_export import export_audio

        return export_audio(source, work, args)
    if cmd == "scene":
        from scene_export import export_scene, scene_plan, scene_selection

        if args.prepare and not (out / "catalog.sqlite").is_file():
            out.mkdir(exist_ok=True, parents=True)
            build(source, out, False, False)
        with closing(read_db(out / "catalog.sqlite")) as db:
            chunk, selected = scene_selection(db, args.target, args.include)
            if args.prepare:
                check_source(db, source)
                chosen = scene_plan(db, selected)
                print(f"Selected: {len(chosen)} bundles", flush=True)
                unpack_bundles(db, source, work, chosen, 2, False)
                scan_bundles(db, work, chosen)
            attach_cache(db, out)
            return export_scene(db, work, chunk, selected)
    if cmd == "build":
        out.mkdir(parents=True, exist_ok=True)
        return build(source, out, args.verify, args.skills)
    if cmd == "prepare":
        if not args.target:
            parser.error("prepare needs an asset path, bundle name, or --scene NAME")
        return prepare(source, work, args.target, args.scene, args.jobs, args.verify, args.png)
    if cmd == "lips":
        return prepare(source, work, args.name, False, args.jobs, False, lip=True)
    if cmd == "unity":
        if args.controller and not args.rig:
            parser.error("--rig is required with --controller")
        if args.rig and not args.controller:
            parser.error("--rig is only used with --controller")
        if args.prepare:
            if args.controller:
                prepare(source, work, args.controller, False, 2, False)
                if args.rig.casefold() != args.controller.casefold():
                    prepare(source, work, args.rig, False, 2, False)
            else:
                prepare(source, work, args.scene, True, 2, False)
    if cmd in ASSET_KINDS and getattr(args, "all", False) and args.target:
        parser.error("choose a target or --all")
    if cmd == "shader" and args.builtin:
        if args.target or args.all or args.prepare:
            parser.error("--builtin can be combined with --name or --id")
        from asset_export import export_assets

        return export_assets(None, work, args, source)
    if (cmd in MODEL_COMMANDS or cmd in ASSET_KINDS) and args.prepare:
        if not args.target:
            parser.error("--prepare needs an exact asset path or bundle name")
        exact_mesh = getattr(args, "id", None) is not None and args.target.casefold().endswith(".ab")
        prepare(source, work, args.target, False, 2, False,
                include_model_links=cmd in ("mesh", "skin", "blendshape", "skeleton", "model") and not exact_mesh)
        if cmd == "animation" and args.rig and args.rig != args.target:
            prepare(source, work, args.rig, False, 2, False)
        if cmd == "material" and args.shader_profile:
            prepare(source, work, SHADER_PROFILES[args.shader_profile], False, 2, False)
        if cmd == "model" and args.animation:
            from character_animation import animation_selector

            clip_targets = dict.fromkeys(animation_selector(a)[0] for a in args.animation)
            for target in clip_targets:
                if target.casefold() != args.target.casefold():
                    prepare(source, work, target, False, 2, False)
    with closing(read_db(out / "catalog.sqlite")) as db:
        if cmd in ("scan", "unpack"):
            cached = getattr(args, "cached", False)
            if sum((bool(args.target), args.all, cached)) != 1 or args.scene and not args.target:
                parser.error("choose a target [--scene], --all, or --cached (unpack only)")
            chosen = (
                registered_bundles(db, out)
                if cached
                else None if args.all else plan(db, args.target, args.scene)
            )
            if cmd == "unpack":
                action = "repair" if args.repair else "check" if args.check else "normal"
                if action != "check":
                    check_source(db, source)
                return unpack_bundles(db, source, work, chosen, args.jobs, args.verify, action)
            return scan_bundles(db, work, chosen, args.force)
        if cmd == "find":
            return find(db, out, args)
        if cmd == "plan":
            print(json.dumps(export_plan(db, work, args.target, args.scene, out / "last_plan.csv")))
            print(out / "last_plan.csv")
            return
        if cmd == "report":
            if (out / "objects.sqlite").exists():
                attach_cache(db, out)
            return report(db, work, out)
        attach_cache(db, out)
        if cmd in MODEL_COMMANDS:
            from model_export import export_models

            return export_models(db, work, args)
        if cmd in ASSET_KINDS:
            from asset_export import export_assets

            return export_assets(db, work, args)
        if cmd == "unity":
            from unity_export import export_unity

            def prepare_preview(targets):
                bundles = {}
                for target in targets:
                    bundles.update(plan(db, target))
                print(f"Preview prefabs: {len(targets)} assets in {len(bundles)} bundles", flush=True)
                unpack_bundles(db, source, work, bundles, 2, False)
                scan_bundles(db, work, bundles)

            return export_unity(db, work, args, prepare_preview if args.prepare else None)
        if cmd == "story":
            from story import save_story

            return save_story(db, work, args.scene)
        if cmd == "components":
            from components import classify

            return classify(db, work)
        if cmd == "textures":
            from exports import textures

            if args.scene and not args.target:
                parser.error("--scene requires a scene key")
            chosen = plan(db, args.target, args.scene) if args.target else None
            return textures(db, work, chosen, args.name, args.raw)
        if cmd == "timelines":
            from timelines import timelines

            return timelines(db, work, out)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, ImportError, KeyError, BadZipFile, sqlite3.Error) as exc:
        sys.exit(f"ERROR: {exc}")

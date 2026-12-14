"""Small human-readable reports and non-destructive replacements for old inventories."""

from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import manifest


def write_csv(path, headers, records):
    with path.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.writer(fp)
        writer.writerow(headers)
        writer.writerows(records)


def save_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def query_csv(db, path, query):
    cur = db.execute(query)
    write_csv(path, [col[0] for col in cur.description], cur)


def inventory_delta(root, out, name, current):
    """Compare multisets per physical path, preserving duplicate names."""
    save_json(out / f"{name}_v2.json", current)
    old = root / (name + ".json")
    if not old.exists():
        return None
    original = json.loads(old.read_bytes())

    def entries(table):
        return Counter(
            (k.replace("\\", "/"), tuple(v) if isinstance(v, list) else v)
            for k, arr in table.items()
            for v in arr
        )

    before, after = entries(original), entries(current)
    return {
        "old": before.total(),
        "new": after.total(),
        "common": (before & after).total(),
        "old_unknown": sum(n for (_, v), n in before.items() if v == "?"),
        "old_only": (before - after).total(),
        "new_only": (after - before).total(),
    }


def object_reports(db, root, out, summary):
    import cache

    reader = cache.reader_version()
    n = db.execute(
        """SELECT count(*) FROM obj.scanned s JOIN bundles b ON b.name=s.bundle
                      JOIN files f ON f.path=b.file WHERE s.md5=f.md5 AND s.reader=?""",
        (reader,),
    ).fetchone()[0]
    summary["current_cached_bundles"] = n
    if n != summary["bundles"]:
        raise ValueError(f'only {n}/{summary["bundles"]} current bundles: run scan --all before report')
    db.execute("""CREATE TEMP VIEW current_cache AS SELECT s.*,f.origin FROM obj.scanned s
                JOIN bundles b ON b.name=s.bundle JOIN files f ON b.file=f.path WHERE f.md5=s.md5""")
    # CAB identity, if original header indices are available, is checked independently of filenames.
    folder = Path(__file__).resolve().parents[1] / "ida"
    indices = [folder / f for f in ("bundle_index.json", "apk_bundle_index.json")]
    if root == folder.parents[1] / "exastris_extract" and all(p.is_file() for p in indices):
        expected = {
            entry["path"].replace("\\", "/").removeprefix("assets/ab/"): name.lower()
            for p in indices
            for entry in json.loads(p.read_bytes())
            for _, _, flags, name in entry["dirs"]
            if flags & 4
        }
        actual = dict(db.execute("SELECT bundle,cab FROM current_cache"))
        summary["cab_discrepancies"] = sum(
            expected.get(k) != actual.get(k) for k in expected.keys() | actual.keys()
        )
    query_csv(
        db,
        out / "object_types.csv",
        """SELECT kind,count(*) AS objects,count(name) AS named,
              count(DISTINCT name) AS unique_names,count(DISTINCT source) AS bundles
              FROM obj.objects JOIN current_cache ON id=source GROUP BY kind ORDER BY objects DESC""",
    )
    query_csv(
        db,
        out / "external_unmatched.csv",
        """SELECT s.bundle,e.file_id,e.cab FROM obj.external e
              JOIN current_cache s ON s.id=e.source WHERE NOT EXISTS
              (SELECT 1 FROM obj.scanned a JOIN bundles b ON a.bundle=b.name WHERE a.cab=e.cab)
              ORDER BY e.cab,s.bundle""",
    )
    for key, sql in [
        ("objects", "SELECT sum(object_count) FROM current_cache"),
        (
            "warnings",
            "SELECT coalesce(sum(number),0) FROM obj.warnings JOIN current_cache ON id=source",
        ),
        (
            "texture_objects",
            "SELECT count(*) FROM obj.objects JOIN current_cache ON id=source WHERE kind='Texture2D'",
        ),
        (
            "empty_fonts",
            "SELECT count(*) FROM obj.textures JOIN current_cache ON id=source WHERE storage='empty_font'",
        ),
        (
            "inline",
            "SELECT count(*) FROM obj.textures JOIN current_cache ON id=source WHERE storage='inline'",
        ),
    ]:
        summary[key] = db.execute(sql).fetchone()[0]
    entries = db.execute(
        """SELECT s.bundle,s.origin,o.path_id,o.name,t.width,t.height,t.format,t.mips,
                            t.storage,t.offset,t.size FROM obj.textures t JOIN obj.objects o USING(source,path_id)
                            JOIN current_cache s ON s.id=o.source ORDER BY s.bundle,o.path_id"""
    ).fetchall()
    if len(entries) != summary["texture_objects"] or summary["warnings"]:
        raise ValueError(
            "incomplete metadata: inspect obj.warnings before publishing replacement lists"
        )
    write_csv(
        out / "textures.csv",
        [
            "bundle",
            "origin",
            "path_id",
            "name",
            "width",
            "height",
            "format",
            "mips",
            "storage",
            "offset",
            "size",
        ],
        entries,
    )
    textures, meshes = defaultdict(list), defaultdict(list)
    for bundle, origin, _, name, w, h, fmt, mips, storage, *_ in entries:
        if storage != "empty_font":
            textures[str(manifest.cache_path(root, origin, bundle).relative_to(root))].append(
                [name, w, h, fmt, mips]
            )
    for bundle, origin, name in db.execute("""SELECT s.bundle,s.origin,o.name FROM obj.objects o
               JOIN current_cache s ON s.id=o.source WHERE kind='Mesh' ORDER BY s.bundle,o.path_id"""):
        meshes[str(manifest.cache_path(root, origin, bundle).relative_to(root))].append(name)
    summary["textures_full"] = inventory_delta(root, out, "textures_full", textures)
    summary["mesh_full_inventory"] = inventory_delta(root, out, "mesh_full_inventory", meshes)


def report(db, root, out):
    summary = dict(db.execute("SELECT * FROM metadata"))
    for table in [
        "files",
        "bundles",
        "assets",
        "deps",
        "maps",
        "nodes",
        "scenes",
        "preloads",
        "audio",
        "cinematics",
        "interactions",
    ]:
        summary[table] = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    if "unitypy" in summary:
        for table in ["skills", "skill_groups", "tracks", "effects", "skill_preloads"]:
            summary[table] = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        query_csv(
            db,
            out / "skills.csv",
            """SELECT s.id,s.path,s.camera,s.default_group,
                  (SELECT count(*) FROM skill_groups WHERE skill=s.id) AS groups_total,
                  (SELECT count(*) FROM tracks WHERE skill=s.id) AS tracks_total,
                  (SELECT count(*) FROM effects WHERE skill=s.id) AS effect_slots,
                  (SELECT count(*) FROM skill_preloads WHERE skill=s.id) AS preloaded,
                  EXISTS(SELECT 1 FROM skill_groups WHERE skill=s.id AND group_id=s.default_group)
                  AS default_present FROM skills s ORDER BY s.id""",
        )
        query_csv(
            db,
            out / "skill_effects.csv",
            """SELECT class,count(*) AS slots,count(DISTINCT skill)
                  AS skills FROM effects GROUP BY class ORDER BY slots DESC""",
        )
    query_csv(
        db,
        out / "maps.csv",
        """SELECT m.*,count(n.seq) AS nodes,coalesce(sum(n.active),0) AS active
              FROM maps m LEFT JOIN nodes n USING(root) GROUP BY m.root ORDER BY m.root""",
    )
    query_csv(
        db,
        out / "nodes.csv",
        """SELECT m.poi,n.*,m.prefab FROM nodes n JOIN maps m USING(root)
              ORDER BY n.root,n.seq""",
    )
    query_csv(db, out / "anchors.csv", "SELECT * FROM anchors ORDER BY title")
    query_csv(
        db,
        out / "preloads.csv",
        """SELECT p.scene,p.slot,p.asset,a.bundle FROM preloads p
              JOIN assets a ON a.path=p.asset ORDER BY p.scene,p.slot""",
    )
    query_csv(db, out / "audio.csv", "SELECT * FROM audio ORDER BY scene,file")
    query_csv(db, out / "special_bundles.csv", "SELECT name,file FROM bundles WHERE ordinal IS NULL")
    rows = []
    for scene, asset, bank, bundle in db.execute("""SELECT s.scene,s.asset,s.bank,a.bundle FROM scenes s
                   JOIN assets a ON a.path=s.asset ORDER BY s.scene"""):
        seeds = manifest.scene_seeds(db, scene)
        rows.append(
            (
                scene,
                asset,
                bank,
                len(seeds) - 1,
                len(manifest.closure(db, [(bundle, asset)])),
                len(manifest.closure(db, seeds)),
                any("hero_01_" in p.lower() for _, p in seeds[1:]),
            )
        )
    write_csv(
        out / "scenes.csv",
        [
            "scene",
            "asset",
            "bank",
            "preloaded_prefabs",
            "static_bundles",
            "with_preload_bundles",
            "preloads_hero_01",
        ],
        rows,
    )
    if any(name == "obj" for _, name, _ in db.execute("PRAGMA database_list")):
        object_reports(db, root, out, summary)
    save_json(out / "summary.json", summary)
    print(out / "summary.json")

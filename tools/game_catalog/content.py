"""Read the two GamePlay layouts, cinematic anchors and skill track metadata."""

import json
from manifest import cache_path, decode, items


def unpack_nodes(root):
    # Type IDs are local to each file. Older files use arrays, not dictionaries.
    types = {}

    def name(obj):
        tag = obj["$type"]
        if isinstance(tag, str):
            index, tag = tag.split("|", 1)
            types[int(index)] = tag.split(",", 1)[0]
            return types[int(index)]
        return types[tag]

    def vector(value, expected, length):
        if name(value) != "UnityEngine." + expected or len(value["$coords"]) != length:
            raise ValueError(f"expected {expected}")
        return value["$coords"]

    for index, pair in enumerate(items(root["nodeData"])):
        value = pair.get("$v", pair)
        if value["nodeId"] != pair.get("$k", value["nodeId"]):
            raise ValueError("nodeId differs from dictionary key")
        kind = name(value)
        if "defaultPosition" in value:
            pos = vector(value["defaultPosition"], "Vector3", 3)
            rot = vector(value["defaultRotation"], "Quaternion", 4)
            mode = "quaternion"
        else:
            pos = vector(value["position"], "Vector3", 3)
            rot = vector(value["eulerAngle"], "Vector3", 3) + [None]
            mode = "euler"
        yield (
            root["rootId"],
            index,
            value["nodeId"],
            kind,
            value.get("roleId"),
            value["isActiveDefault"],
            *pos,
            mode,
            *rot,
        )


def gameplay(db, apk):
    db.executescript("""
        CREATE TABLE maps(root INTEGER PRIMARY KEY,poi INTEGER,file TEXT REFERENCES files,
                          prefab TEXT,bundle TEXT REFERENCES bundles);
        CREATE TABLE nodes(root INTEGER REFERENCES maps,seq INTEGER,node INTEGER,kind TEXT,
                           role INTEGER,active INTEGER,x REAL,y REAL,z REAL,rotation TEXT,
                           rx REAL,ry REAL,rz REAL,rw REAL,PRIMARY KEY(root,seq));
        CREATE INDEX by_node ON nodes(node);
        CREATE TABLE cinematics(file TEXT PRIMARY KEY REFERENCES files,title TEXT,frames INTEGER,
                                actors INTEGER,center INTEGER);
        CREATE VIEW anchors AS SELECT c.*,n.root,n.seq,n.kind,n.x,n.y,n.z,m.prefab
            FROM cinematics c LEFT JOIN nodes n ON n.node=c.center AND c.center!=0
            LEFT JOIN maps m ON n.root=m.root;
        CREATE TABLE interactions(file TEXT PRIMARY KEY REFERENCES files,entries INTEGER);
    """)
    for folder in ["GamePlay", "CinematicDialogue", "DialogueTree"]:
        for (file,) in db.execute(
            "SELECT path FROM files WHERE path LIKE ? ORDER BY path", (folder + "/%.json",)
        ):
            try:
                obj = decode(apk.read("assets/" + file))
                if folder == "GamePlay":
                    prefab = obj.get("gamePlayPrefabPath")
                    db.execute(
                        """INSERT INTO maps VALUES(?,?,?,?,
                                  (SELECT bundle FROM assets WHERE path=?))""",
                        (obj["rootId"], obj.get("POIId"), file, prefab, prefab),
                    )
                    db.executemany(
                        "INSERT INTO nodes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", unpack_nodes(obj)
                    )
                elif folder == "CinematicDialogue":
                    db.execute(
                        "INSERT INTO cinematics VALUES(?,?,?,?,?)",
                        (
                            file,
                            obj["CinematicDialogueName"],
                            obj["totalFrame"],
                            len(obj["actors"]),
                            obj["CinematicDialogueCenterWPID"],
                        ),
                    )
                else:
                    db.execute("INSERT INTO interactions VALUES(?,?)", (file, len(items(obj))))
            except Exception as exc:
                raise ValueError(f"{file}: {exc}") from exc


def skills(db, root, apk):
    # Optional: only this step needs UnityPy and a single existing UnityFS cache.
    import UnityPy

    db.executescript("""
        CREATE TABLE skills(id INTEGER PRIMARY KEY,path TEXT REFERENCES assets,default_group INTEGER,
                            camera INTEGER,ignore_round_check INTEGER);
        CREATE TABLE skill_groups(skill INTEGER REFERENCES skills,g INTEGER,group_id INTEGER,
                                  enabled INTEGER,frames INTEGER,PRIMARY KEY(skill,g));
        CREATE TABLE tracks(skill INTEGER,g INTEGER,t INTEGER,track_id INTEGER,enabled INTEGER,
                            start_frame INTEGER,end_frame INTEGER,loop INTEGER,
                            PRIMARY KEY(skill,g,t),FOREIGN KEY(skill,g) REFERENCES skill_groups);
        CREATE TABLE effects(skill INTEGER,g INTEGER,t INTEGER,seq INTEGER,ref INTEGER,class TEXT,
                             PRIMARY KEY(skill,g,t,seq),FOREIGN KEY(skill,g,t) REFERENCES tracks);
        CREATE TABLE skill_preloads(skill INTEGER REFERENCES skills,target INTEGER REFERENCES skills,
                                    PRIMARY KEY(skill,target));
    """)
    bundle, origin = db.execute("""SELECT b.name,f.origin FROM bundles b JOIN files f ON b.file=f.path
                                 WHERE b.name='assets/data/skill.ab' """).fetchone()
    path = cache_path(root, origin, bundle)
    env = UnityPy.load(path.read_bytes())
    expected = {
        a.lower()
        for (a,) in db.execute(
            "SELECT path FROM assets WHERE bundle=? AND path LIKE '%.json'", (bundle,)
        )
    }
    if not expected or {n.lower() for n in env.container} != expected:
        raise ValueError(f"Unity container paths do not match skill manifest: {path}")
    for name, ptr in sorted(env.container.items()):
        obj = json.loads(ptr.read().m_Script.lstrip("\ufeff"))
        skill = obj["id"]
        if not name.lower().endswith(f"/{skill}.json"):
            raise ValueError(f"skill ID mismatch: {name}")
        db.execute(
            "INSERT INTO skills VALUES(?,?,?,?,?)",
            (skill, name, obj["defaultTrackGroupID"], obj["isTriggerCamera"], obj["ignoreRoundCheck"]),
        )
        for g, group in enumerate(obj["trackGroupList"]):
            db.execute(
                "INSERT INTO skill_groups VALUES(?,?,?,?,?)",
                (skill, g, group["id"], group["isEnable"], group["totalFrame"]),
            )
            for t, track in enumerate(group["trackDataList"]):
                db.execute(
                    "INSERT INTO tracks VALUES(?,?,?,?,?,?,?,?)",
                    (
                        skill,
                        g,
                        t,
                        track["id"],
                        track["isEnable"],
                        track["startFrame"],
                        track["endFrame"],
                        track["isLoop"],
                    ),
                )
                for seq, item in enumerate(track["skillEffectList"]):
                    ref = item["id"]
                    effect = obj["references"][f"{ref:08X}"]["type"]["class"]
                    db.execute(
                        "INSERT INTO effects VALUES(?,?,?,?,?,?)", (skill, g, t, seq, ref, effect)
                    )
    for row in items(decode(apk.read("assets/sundry/skill_preload_data.json"))):
        db.executemany(
            "INSERT INTO skill_preloads VALUES(?,?)", ((row["$k"], other) for other in items(row["$v"]))
        )
    db.execute("INSERT INTO metadata VALUES(?,?)", ("unitypy", UnityPy.__version__))

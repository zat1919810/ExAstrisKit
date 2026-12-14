"""Manifest-backed inventory. Only reads public file tables and local game data."""

from collections import defaultdict, deque
from functools import lru_cache
import hashlib
import json
import re

_STRING = r'"(?:[^"\\]|\\.)*"'
_NUMBER = r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?"
_TOKENS = re.compile(
    rf'(?P<head>\{{\s*"\$type"\s*:\s*(?:{_STRING}|\d+)\s*,\s*)'
    rf"(?P<coords>{_NUMBER}(?:\s*,\s*{_NUMBER}){{2,3}})\s*\}}"
    rf"|{_STRING}|\$iref:(?P<ref>\d+)"
)


def _normalize(match):
    if match["ref"] is not None:
        return '{"$iref":' + match["ref"] + "}"
    if match["coords"] is not None:
        return match["head"] + '"$coords":[' + match["coords"] + "]}"
    return match[0]


def decode(data):
    text = data.decode("utf-8-sig")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return json.loads(_TOKENS.sub(_normalize, text))


def items(obj, prefix="r"):
    values = obj[f"${prefix}content"]
    declared = obj[f"${prefix}length"]
    if not isinstance(values, list) or type(declared) is not int or declared < 0:
        raise ValueError("invalid serialized array")
    if len(values) != declared:
        # Gameplay 13020 contains a duplicate node ID with distinct coordinates.
        if (
            prefix == "r"
            and values
            and all(isinstance(v, dict) and "$k" in v for v in values)
            and len({v["$k"] for v in values}) == declared
        ):
            return values
        raise ValueError("wrong serialized array length")
    return values


_BAD_PATH = re.compile(r'[\x00-\x1f<>:"|?*\\]')
_DEVICE = re.compile(
    r"^(?:CON|PRN|NUL|AUX|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9\xb9\xb2\xb3]) *(?:[.]|$)", re.I
)


@lru_cache(maxsize=65536)
def check_path(name):
    if _BAD_PATH.search(name) or any(
        not part or part.endswith((" ", ".")) or _DEVICE.match(part) for part in name.split("/")
    ):
        raise ValueError(f"not a relative manifest path: {name!r}")
    return name


def cache_path(root, origin, bundle):
    if origin not in ("apk", "download"):
        raise ValueError(f"unknown origin: {origin}")
    base = "decrypted" if origin == "download" else "decrypted_apk/assets/ab"
    return root / base / check_path(bundle)


def inventory(db, root, apk, verify):
    download = root / "data/files/Download"
    base = decode(apk.read("assets/files_list.json"))
    update = decode((download / "files_list.json").read_bytes())
    for key in ("versionId", "platform", "fileDatas"):
        if base[key] != update[key]:
            raise ValueError(f"APK / download manifest mismatch: {key}")
    db.executescript("""
        CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE files(path TEXT PRIMARY KEY COLLATE NOCASE,origin TEXT,bytes INTEGER,md5 TEXT);
        CREATE TABLE bundles(name TEXT PRIMARY KEY COLLATE NOCASE,file TEXT UNIQUE REFERENCES files,
                             ordinal INTEGER UNIQUE);
        CREATE TABLE assets(path TEXT PRIMARY KEY COLLATE NOCASE,bundle TEXT REFERENCES bundles);
        CREATE INDEX by_bundle ON assets(bundle);
        CREATE TABLE deps(src TEXT REFERENCES bundles,dst TEXT REFERENCES bundles,PRIMARY KEY(src,dst));
        CREATE INDEX by_dependency ON deps(dst);
    """)
    db.executemany(
        "INSERT INTO metadata VALUES(?,?)",
        [("version", base["versionId"]), ("verification", "md5" if verify else "size")],
    )
    local = {p.relative_to(download).as_posix(): p for p in download.rglob("*") if p.is_file()}
    zipped = {i.filename[7:]: i for i in apk.infolist() if i.filename.startswith("assets/")}
    rows = []
    for entry in base["fileDatas"]:
        name = check_path(entry["fileName"])
        if (name in local) == (name in zipped):
            raise ValueError(f"missing or ambiguous origin: {name}")
        source = "download" if name in local else "apk"
        size = local[name].stat().st_size if name in local else zipped[name].file_size
        if size != entry["size"]:
            raise ValueError(f"size mismatch: {name}")
        if verify:
            with local[name].open("rb") if name in local else apk.open(zipped[name]) as stream:
                if hashlib.file_digest(stream, "md5").hexdigest() != entry["md5"].lower():
                    raise ValueError(f"MD5 mismatch: {name}")
        rows.append((name, source, size, entry["md5"]))
    db.executemany("INSERT INTO files VALUES(?,?,?,?)", rows)
    ab = decode(apk.read("assets/ab/ab.json"))
    names = items(ab["assetPathArray"])
    ids = {name: i for i, name in enumerate(names)}
    physical = {name[3:] for name, *_ in rows if name.startswith("ab/") and name.endswith(".ab")}
    if len(ids) != len(names) or not ids.keys() <= physical:
        raise ValueError("duplicate or missing bundle in assetPathArray")
    db.executemany(
        "INSERT INTO bundles VALUES(?,?,?)", ((n, "ab/" + n, ids.get(n)) for n in sorted(physical))
    )

    def resolve(i):
        if type(i) is not int or not 0 <= i < len(names):
            raise ValueError(f"invalid bundle index: {i}")
        return names[i]

    db.executemany(
        "INSERT INTO assets VALUES(?,?)",
        ((x["$k"], resolve(x["$v"])) for x in items(ab["assetPathInAbPathDict"])),
    )
    db.executemany(
        "INSERT INTO deps VALUES(?,?)",
        ((x["$k"], resolve(i)) for x in items(ab["abDependenciesDict"]) for i in items(x["$v"], "p")),
    )


def closure(db, seeds):
    """Multi-source BFS: keep one shortest explanation per bundle."""
    found = {name: (0, reason) for name, reason in seeds}
    queue = deque(found)
    while queue:
        name = queue.popleft()
        for (child,) in db.execute("SELECT dst FROM deps WHERE src=? ORDER BY dst", (name,)):
            if child not in found:
                found[child] = (found[name][0] + 1, name)
                queue.append(child)
    return found


def scene_seeds(db, scene):
    sql = """SELECT a.bundle,p.asset FROM (
        SELECT asset,-1 AS slot FROM scenes WHERE scene=?
        UNION ALL SELECT asset,slot FROM preloads WHERE scene=? COLLATE NOCASE
        ) p JOIN assets a ON a.path=p.asset ORDER BY p.slot"""
    return list(db.execute(sql, (scene, scene)))


def scenes(db, apk):
    db.executescript("""
        CREATE TABLE scenes(scene TEXT PRIMARY KEY COLLATE NOCASE,asset TEXT REFERENCES assets,
                            bank TEXT,designer_cg INTEGER,force_play INTEGER);
        CREATE TABLE preloads(scene TEXT REFERENCES scenes,slot INTEGER,asset TEXT REFERENCES assets,
                              PRIMARY KEY(scene,slot));
        CREATE TABLE audio(scene TEXT REFERENCES scenes,file TEXT REFERENCES files,PRIMARY KEY(scene,file));
    """)
    banks = defaultdict(list)
    for (path,) in db.execute("SELECT path FROM files WHERE path LIKE 'Audio/%.bnk'"):
        banks[path.rsplit("/", 1)[-1][:-4].lower()].append(path)
    for row in items(decode(apk.read("assets/sundry/cutscene_preload.json"))):
        scene, v = row["$k"], row["$v"]
        asset = f"Assets/Res/Prefabs/CutScene/{scene}.prefab"
        bank = v["wwiseBank"]
        db.execute(
            "INSERT INTO scenes VALUES(?,?,?,?,?)",
            (scene, asset, bank, v["designerCG"], v["forcePlay"]),
        )
        for index, path in enumerate(items(v["prefabList"])):
            db.execute("INSERT INTO preloads VALUES(?,?,?)", (scene, index, path))
        if bank:
            if not banks.get(bank.lower()):
                raise ValueError(f"missing sound bank: {bank}")
            db.executemany("INSERT INTO audio VALUES(?,?)", ((scene, n) for n in banks[bank.lower()]))

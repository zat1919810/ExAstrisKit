"""MonoBehaviour classification. Read the component headers, not all custom fields."""

from contextlib import closing
import gc
import os
import sqlite3
import struct
import tempfile
from pathlib import Path
from time import perf_counter
from library import Library
from reports import query_csv


def classify(db, work):
    start = perf_counter()
    lib = Library(db, work)
    if len(lib.index) != db.execute("SELECT count(*) FROM bundles").fetchone()[0]:
        raise ValueError("components requires scan --all")
    out = work / "game_catalog"
    selected = [
        x[0]
        for x in db.execute(
            """SELECT s.bundle FROM obj.scanned s JOIN files f
        ON f.path='ab/'||s.bundle AND f.md5=s.md5 WHERE EXISTS
        (SELECT 1 FROM obj.objects o WHERE o.source=s.id AND o.kind IN ('MonoScript','MonoBehaviour')) ORDER BY s.bundle"""
        )
    ]
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        dest = Path(tmp) / "components.sqlite"
        with closing(sqlite3.connect(dest)) as result:
            result.executescript("""
              PRAGMA temp_store=MEMORY;
              CREATE TABLE scripts(bundle TEXT,path_id INTEGER,assembly TEXT,namespace TEXT,class TEXT,
                    PRIMARY KEY(bundle,path_id)) WITHOUT ROWID;
              CREATE TABLE components(bundle TEXT,path_id INTEGER,object_id INTEGER,script_bundle TEXT,script_id INTEGER,
                    enabled INTEGER,name TEXT,payload_bytes INTEGER,PRIMARY KEY(bundle,path_id)) WITHOUT ROWID;
              CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT);
            """)
            result.executemany(
                "INSERT INTO metadata VALUES(?,?)", db.execute("SELECT key,value FROM metadata")
            )
            for i, name in enumerate(selected, 1):
                sf = lib.load(name)
                if sf.header.endian != "<":
                    raise ValueError(f"unsupported endian in {name}")
                scripts = []
                components = []
                for o in sf.objects.values():
                    if o.type.name == "MonoScript":
                        a = o.read()
                        scripts.append(
                            (name, o.path_id, a.m_AssemblyName, a.m_Namespace, a.m_ClassName)
                        )
                    elif o.type.name == "MonoBehaviour":
                        raw = o.get_raw_data()
                        go_file, go, enabled, f, p, n = struct.unpack_from("<iqIiqI", raw)
                        pos = 32 + ((n + 3) & ~3)
                        if go_file or pos > len(raw):
                            raise ValueError(f"invalid header {name}:{o.path_id}")
                        script = lib.address(sf, (f, p)) or (None, None)
                        components.append(
                            (
                                name,
                                o.path_id,
                                go or None,
                                *script,
                                enabled & 255,
                                raw[32 : 32 + n].decode("utf-8"),
                                len(raw) - pos,
                            )
                        )
                result.executemany("INSERT INTO scripts VALUES(?,?,?,?,?)", scripts)
                result.executemany("INSERT INTO components VALUES(?,?,?,?,?,?,?,?)", components)
                if not i % 60 or lib.index[name][3] > 8 << 20:
                    gc.collect()
                if i % 1000 == 0:
                    print(f"components: {i}/{len(selected)}", flush=True)
            result.executescript("""
              CREATE INDEX script_ref ON components(script_bundle,script_id);
              CREATE INDEX class_name ON scripts(class COLLATE NOCASE);
              CREATE VIEW classified AS SELECT c.*,s.assembly,s.namespace,s.class,
                  CASE WHEN c.script_id IS NULL THEN 'null_script' WHEN s.path_id IS NULL THEN 'missing_script'
                       ELSE 'resolved' END AS status FROM components c LEFT JOIN scripts s
                  ON c.script_bundle=s.bundle AND c.script_id=s.path_id;
            """)
            counts = dict(result.execute("SELECT status,count(*) FROM classified GROUP BY status"))
            expected = db.execute(
                """SELECT count(*) FROM obj.objects o JOIN obj.scanned s ON s.id=o.source
                JOIN files f ON f.path='ab/'||s.bundle AND f.md5=s.md5 WHERE o.kind='MonoBehaviour' """
            ).fetchone()[0]
            if sum(counts.values()) != expected or result.execute("PRAGMA quick_check").fetchone() != (
                "ok",
            ):
                raise ValueError("component table incomplete")
            query_csv(
                result,
                Path(tmp) / "component_classes.csv",
                """SELECT status,assembly,namespace,class,
                  count(*) AS instances,count(DISTINCT bundle) AS bundles,sum(payload_bytes) AS payload_bytes,
                  min(payload_bytes) AS min_payload,max(payload_bytes) AS max_payload
                  FROM classified GROUP BY status,assembly,namespace,class ORDER BY instances DESC,class""",
            )
            query_csv(
                result,
                Path(tmp) / "component_unresolved.csv",
                "SELECT * FROM classified WHERE status!='resolved'",
            )
            result.commit()
        for path in Path(tmp).iterdir():
            os.replace(path, out / path.name)
    print(dict(counts, seconds=round(perf_counter() - start, 3)))

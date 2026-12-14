"""Resumable, content-checked conversion with explicit ownership of outputs."""

from collections import Counter
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from contextlib import closing
from hashlib import md5, sha256, file_digest
import os
import sys
from pathlib import Path
import sqlite3
import tempfile
from time import perf_counter
from zipfile import ZipFile

from bundle_codec import MAX_SOURCE, FORMAT, rewrite
from manifest import cache_path, check_path
from reports import write_csv


class Sources:
    def __init__(self, root):
        self.root = root
        self.apk = None

    def close(self):
        if self.apk:
            self.apk.close()

    def read(self, name, origin, size, digest):
        path = "ab/" + check_path(name)
        if not 0 < size <= MAX_SOURCE:
            raise ValueError("unsupported physical size")
        if origin == "apk":
            if not self.apk:
                self.apk = ZipFile(self.root / "apk/base.apk")
            stream = self.apk.open("assets/" + path)
        elif origin == "download":
            stream = (self.root / "data/files/Download" / path).open("rb")
        else:
            raise ValueError("invalid source")
        with stream:
            raw = stream.read(size + 1)
        if len(raw) != size or md5(raw).hexdigest() != digest.lower():
            raise ValueError("source size/MD5 mismatch: rebuild index or restore original")
        return raw


def fingerprint(path):
    with path.open("rb") as fp:
        return file_digest(fp, "sha256").hexdigest()


def signature(path):
    if path.is_symlink():
        raise ValueError("refusing symbolic-link output")
    try:
        st = path.stat()
        return (st.st_size, st.st_mtime_ns)
    except FileNotFoundError:
        return None


def publish(path, data, before):
    """Stage next to destination. A new file must never clobber a racing writer."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=".ab-", suffix=".part", delete=False
    ) as fp:
        tmp = Path(fp.name)
    try:
        tmp.write_bytes(data)
        if before is None:
            # Windows rename fails on conflict. On Unix use link for no-replace.
            if os.name == "nt":
                tmp.rename(path)
            else:
                os.link(tmp, path)
        else:
            if signature(path) != before:
                raise ValueError("output changed during repair")
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def convert(sources, job):
    name, origin, size, digest, path, receipt, action, verify = job
    try:
        before = signature(path)
        same = receipt and receipt[:2] == (digest, FORMAT)
        if before and same and before == receipt[2:4] and not verify:
            return "hit", receipt
        if before and same and before[0] == receipt[2] and fingerprint(path) == receipt[4]:
            if signature(path) != before:
                raise ValueError("output changed during verification")
            return "verified", (digest, FORMAT, *before, receipt[4])
        if action == "check":
            if not before:
                raise ValueError("output missing")
            if same:
                raise ValueError("output SHA-256 mismatch")
        if before and same and action != "repair":
            raise ValueError("output changed; use unpack --repair to replace a managed file")
        # Compare unmanaged / legacy copies against freshly reconstructed bytes.
        data = rewrite(sources.read(name, origin, size, digest))
        expected = sha256(data).hexdigest()
        if before and before[0] == len(data) and fingerprint(path) == expected:
            if signature(path) != before:
                raise ValueError("output changed during comparison")
            return "matched", (digest, FORMAT, *before, expected)
        if before and (action != "repair" or not receipt):
            raise ValueError("conflicting output; use a fresh --work directory (no overwrite)")
        publish(path, data, before)
        after = signature(path)
        if not after or after[0] != len(data) or verify and fingerprint(path) != expected:
            raise ValueError("written file failed verification")
        return "repaired" if before else "written", (digest, FORMAT, *after, expected)
    except Exception as exc:
        return "error", f"{type(exc).__name__}: {exc}"[:500]


# Each worker holds its own lazy APK handle. Only short metadata crosses process
# boundaries. Only the parent touches SQLite, and pending work is bounded.
def init_worker(root):
    global worker_sources
    worker_sources = Sources(root)


def worker(job):
    return convert(worker_sources, job)


def results(root, jobs, workers):
    if workers == 1:
        with closing(Sources(root)) as src:
            for job in jobs:
                yield job, convert(src, job)
        return
    with ProcessPoolExecutor(max_workers=workers, initializer=init_worker, initargs=(root,)) as pool:
        pending = {}
        jobs = iter(jobs)
        while True:
            while len(pending) < workers * 3:
                job = next(jobs, None)
                if job is None:
                    break
                pending[pool.submit(worker, job)] = job
            if not pending:
                break
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                yield pending.pop(future), future.result()


def run(db, root, work, selected, workers=1, verify=False, action="normal"):
    import lz4.block

    if not 1 <= workers <= 8 or action not in ("normal", "repair", "check"):
        raise ValueError("use 1 to 8 workers and one valid action")
    out = work / "game_catalog"
    t = perf_counter()
    stats = Counter()
    errors = []
    with closing(sqlite3.connect(out / "receipts.sqlite")) as state:
        state.execute("""CREATE TABLE IF NOT EXISTS receipts(
            bundle TEXT,origin TEXT,source_md5 TEXT,codec TEXT,size INTEGER,mtime INTEGER,sha256 TEXT,
            PRIMARY KEY(bundle,origin)) WITHOUT ROWID""")
        old = {(n, o): tuple(row) for n, o, *row in state.execute("SELECT * FROM receipts")}
        rows = db.execute("""SELECT b.name,f.origin,f.bytes,f.md5 FROM bundles b
                   JOIN files f ON b.file=f.path ORDER BY b.name""")
        jobs = []
        checked = set()
        base = work.resolve()
        for name, origin, size, digest in rows:
            if selected is not None and name not in selected:
                continue
            path = cache_path(work, origin, name)
            if path.parent not in checked:
                if not path.parent.resolve().is_relative_to(base):
                    raise ValueError(f"cache outside --work: {path}")
                checked.add(path.parent)
            receipt = old.get((name, origin))
            # Keep cache hits off the process queue on repeat runs.
            if action == "normal" and not verify and receipt and receipt[:2] == (digest, FORMAT):
                try:
                    if signature(path) == receipt[2:4]:
                        stats["hit"] += 1
                        continue
                except (OSError, ValueError):
                    pass
            jobs.append(
                (name, origin, size, digest, path, receipt, action, verify or action != "normal")
            )
        if selected is not None and len(jobs) + stats["hit"] != len(selected):
            raise ValueError("selected bundles missing from index")
        for i, (job, (status, result)) in enumerate(
            results(root, jobs, min(len(jobs), workers) or 1), 1
        ):
            stats[status] += 1
            if status == "error":
                errors.append((job[0], job[1], result))
            else:
                if status in ("written", "repaired"):
                    stats["written_bytes"] += result[2]
                if result != job[5]:
                    state.execute(
                        "INSERT OR REPLACE INTO receipts VALUES(?,?,?,?,?,?,?)", (*job[:2], *result)
                    )
            if i % 100 == 0:
                state.commit()
            if i % 1000 == 0:
                print(
                    f"{i}/{len(jobs)} processed, errors={len(errors)}, {perf_counter()-t:.1f}s",
                    flush=True,
                )
        state.commit()
    write_csv(out / "unpack_errors.csv", ["bundle", "origin", "error"], sorted(errors))
    if errors:
        print("First error:", *errors[0], file=sys.stderr)
    return dict(stats, seconds=round(perf_counter() - t, 3))

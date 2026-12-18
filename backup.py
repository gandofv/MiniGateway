"""Encrypted SQLite snapshots. Restores only to a fresh directory."""

import os, sqlite3, time, sys, tempfile, logging
from pathlib import Path
from contextlib import closing
from cryptography.fernet import Fernet

folder = Path(os.getenv("DATA_DIR", "data"))
out = Path(os.getenv("BACKUP_DIR", "backups"))


def cipher():
    return Fernet(
        (Path(os.getenv("CONFIG_DIR", "private")) / "backup.key").read_bytes()
    )


def check(db):
    if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise RuntimeError("Invalid SQLite backup")
    db.execute("SELECT 1 FROM ledger LIMIT 1")


def snapshot():
    out.mkdir(exist_ok=True, mode=0o700)
    with closing(
        sqlite3.connect(
            (folder / "gateway.db").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as src, closing(sqlite3.connect(":memory:")) as dst:
        src.backup(dst, pages=128)
        check(dst)
        dst.execute("DELETE FROM sessions")
        dst.commit()
        dst.execute("PRAGMA journal_mode=DELETE")
        blob = cipher().encrypt(dst.serialize())
    name = out / ("mg-" + str(time.time_ns()) + ".enc")
    with tempfile.NamedTemporaryFile(dir=out, delete=False) as f:
        f.write(blob)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, name)
    for old in sorted(out.glob("mg-*.enc"))[:-168]:
        old.unlink()
    return name


def restore(file, target):
    payload = cipher().decrypt(Path(file).read_bytes())
    dest = Path(target)
    dest.mkdir(mode=0o700, exist_ok=False)
    with (dest / "gateway.db").open("xb") as f:
        f.write(payload)
    with closing(sqlite3.connect(dest / "gateway.db")) as db:
        check(db)
        db.execute("DELETE FROM sessions")
        db.commit()


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["loop"]:
        while True:
            try:
                print("backup", snapshot(), flush=True)
            except Exception:
                logging.exception("Backup failed")
                time.sleep(60)
                continue
            time.sleep(3600)
    elif len(sys.argv) == 4 and sys.argv[1] == "restore":
        restore(*sys.argv[2:])
    elif len(sys.argv) == 1:
        print(snapshot())
    else:
        raise SystemExit("backup.py [loop | restore FILE NEW_DIRECTORY]")

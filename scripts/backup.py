"""Consistent backup of a Voice Studio data directory.

Copies every SQLite database with SQLite's online backup API (safe while the
server is running, unlike copying the files) plus all media, references,
sounds, images and exports into one timestamped .tar.gz. Keeps the newest N.

    python scripts/backup.py                       # local: .data -> backups/
    docker compose exec -T studio python scripts/backup.py   # container: /data -> /backups

Restore: stop the server, extract the archive's contents into an empty data
directory (STUDIO_DATA_DIR), start the server.
"""

import argparse
import os
import shutil
import sqlite3
import tarfile
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def backup(data: Path, out: Path, keep: int) -> Path:
    if not data.is_dir():
        raise SystemExit(f"No data directory at {data}.")
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = out / f"voice-studio-{stamp}.tar.gz"
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "data"
        for src in data.rglob("*"):
            rel = src.relative_to(data)
            if src.is_dir() or rel.parts[0] == "backups":
                continue
            if src.name.endswith(("-wal", "-shm", ".tmp")) or src.name == "worker.lock":
                continue
            dst = stage / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.suffix == ".sqlite3":
                with sqlite3.connect(src) as live, sqlite3.connect(dst) as copy:
                    live.backup(copy)
            else:
                shutil.copy2(src, dst)
        partial = target.with_name(target.name + ".part")
        with tarfile.open(partial, "w:gz") as tar:
            tar.add(stage, arcname=".")
        os.replace(partial, target)
    archives = sorted(out.glob("voice-studio-*.tar.gz"))
    for old in archives[:-keep] if keep > 0 else []:
        old.unlink()
    return target


def main():
    in_container = Path("/data").is_dir() and Path("/backups").is_dir()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path(
        os.getenv("STUDIO_DATA_DIR") or (ROOT / ".data")))
    parser.add_argument("--out", type=Path, default=Path("/backups") if in_container else ROOT / "backups")
    parser.add_argument("--keep", type=int, default=14, help="archives to keep (default 14)")
    args = parser.parse_args()
    path = backup(args.data, args.out, args.keep)
    print(f"{path} ({path.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()

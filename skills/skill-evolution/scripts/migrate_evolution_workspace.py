#!/usr/bin/env python3
"""Copy legacy workspace/flywheel records to workspace/evolution without deleting or rewriting source data."""
import argparse
import hashlib
import json
import shutil
from pathlib import Path

from common import has_symlink_component


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def inventory(root):
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("Migration refuses symlinks: " + str(path))
        if path.is_file():
            result[path.relative_to(root).as_posix()] = {
                "sha256": digest(path), "size": path.stat().st_size
            }
        elif not path.is_dir():
            raise ValueError("Migration source contains a non-regular entry: " + str(path))
    return result


def plan_migration(source, destination):
    raw_source = Path(source).expanduser()
    raw_destination = Path(destination).expanduser().absolute()
    if has_symlink_component(raw_source) or has_symlink_component(raw_destination):
        raise ValueError("Source or destination path contains a symlink")
    src = raw_source.resolve(strict=True)
    dst = raw_destination
    if not src.is_dir():
        raise ValueError("Migration source must be a directory")
    if dst.exists():
        raise ValueError("Migration destination already exists; refusing to merge or overwrite")
    if src == dst or src in dst.parents or dst in src.parents:
        raise ValueError("Migration source and destination must not overlap")
    files = inventory(src)
    return {
        "source": str(src), "destination": str(dst),
        "file_count": len(files), "total_bytes": sum(x["size"] for x in files.values()),
        "files": files,
    }


def migrate(source, destination, *, apply=False):
    plan = plan_migration(source, destination)
    if not apply:
        return {"status": "dry_run", **plan}
    src, dst = Path(plan["source"]), Path(plan["destination"])
    dst.parent.mkdir(parents=True, exist_ok=True)
    if has_symlink_component(dst):
        raise ValueError("Destination path or an ancestor is a symlink")
    try:
        shutil.copytree(src, dst)
        copied = inventory(dst)
        if copied != plan["files"]:
            raise ValueError("Copied workspace inventory or SHA-256 verification failed")
    except Exception:
        if dst.exists() and not dst.is_symlink():
            shutil.rmtree(dst, ignore_errors=True)
        raise
    return {"status": "copied_verified", **plan}


def main(argv=None):
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=str(root / "workspace" / "flywheel"))
    parser.add_argument("--destination", default=str(root / "workspace" / "evolution"))
    parser.add_argument("--apply", action="store_true", help="Perform the copy; without this flag only print a dry-run plan")
    args = parser.parse_args(argv)
    try:
        result = migrate(args.source, args.destination, apply=args.apply)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""List released Skill versions that have no matching verification observation."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WORKSPACE = ROOT / "workspace" / "evolution"


def load_releases(workspace):
    releases = []
    directory = Path(workspace) / "releases"
    if not directory.is_dir():
        return releases
    for path in sorted(directory.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("Invalid release record: " + path.name) from exc
        if isinstance(record, dict):
            releases.append(record)
    return releases


def load_observations(workspace):
    observations = []
    directory = Path(workspace) / "observations"
    if not directory.is_dir():
        return observations
    for path in sorted(directory.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(record, dict):
                observations.append(record)
    return observations


def pending_releases(releases, observations):
    """Return released records with no observation carrying the matching release id."""
    verified = {
        (record.get("skill_id"), record.get("verifies_release"))
        for record in observations
        if record.get("verifies_release")
    }
    pending = []
    for release in releases:
        if release.get("status") != "released":
            continue
        release_id = release.get("release_id")
        skill_id = release.get("skill_id")
        if not release_id or not skill_id:
            continue
        if (skill_id, release_id) in verified:
            continue
        pending.append(
            {
                "release_id": release_id,
                "skill_id": skill_id,
                "released_at": release.get("released_at"),
            }
        )
    return sorted(pending, key=lambda item: item.get("released_at") or "")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", default="pending", choices=["pending"], help="Query to run (default: pending)")
    parser.add_argument("--workspace", default=str(DEFAULT_WORKSPACE))
    parser.add_argument("--json", action="store_true", help="Print the pending list as JSON")
    args = parser.parse_args(argv)
    workspace = Path(args.workspace).expanduser()
    if not workspace.is_dir():
        parser.error("workspace directory does not exist: " + str(workspace))
    releases = load_releases(workspace)
    observations = load_observations(workspace)
    pending = pending_releases(releases, observations)
    if args.json:
        print(json.dumps(pending, ensure_ascii=False, indent=2))
    else:
        print(f"Pending release verification: {len(pending)}")
        for item in pending:
            print(f"- {item['release_id']} | {item['skill_id']} | released_at={item['released_at']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

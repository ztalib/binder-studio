"""Import the bundled, hash-checked MBP evidence into a new read-only workspace."""

import argparse
import hashlib
import json
import sqlite3
import tarfile
from pathlib import Path, PurePosixPath
from .environment import resources, workspace_path


def import_demo(workspace, bundle=None):
    workspace = Path(workspace).resolve()
    if workspace.exists() and any(workspace.iterdir()):
        raise ValueError(
            "Choose a new empty workspace. Existing campaigns are never overwritten."
        )
    bundle = (
        Path(bundle) if bundle else resources() / "examples/mbp/demo/mbp-demo.tar.gz"
    )
    data = {}
    with tarfile.open(bundle, "r:gz") as archive:
        total = 0
        for member in archive.getmembers():
            name = PurePosixPath(member.name)
            if (
                not member.isfile()
                or name.is_absolute()
                or ".." in name.parts
                or "\\" in member.name
            ):
                raise ValueError("Demo contains an unsafe archive member.")
            if member.name in data:
                raise ValueError("Demo contains duplicate members.")
            total += member.size
            if total > 100_000_000:
                raise ValueError("Demo exceeds the supported size.")
            data[member.name] = archive.extractfile(member).read()
    manifest = json.loads(data.pop("manifest.json"))
    if manifest.get("format_version") != 1 or set(data) != set(manifest["files"]):
        raise ValueError("Demo manifest differs from its contents.")
    for name, expected in manifest["files"].items():
        if hashlib.sha256(data[name]).hexdigest() != expected:
            raise ValueError(f"Demo integrity check failed: {name}")
    campaign = json.loads(data["campaign.json"])
    assets = json.loads(data["assets.json"])
    key = manifest["campaign_id"]
    if (
        campaign["id"] != key
        or not all(c in "0123456789abcdef" for c in key)
        or len(key) != 32
    ):
        raise ValueError("Invalid demo campaign identity.")
    for sha, content in assets.items():
        if hashlib.sha256(content.encode()).hexdigest() != sha:
            raise ValueError("Source asset differs from its fingerprint.")
    # All checks precede writes. Create the guard before any executable state appears.
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "DEMO.json").write_text(json.dumps(manifest, indent=2) + "\n")
    from .campaign import Campaigns

    store = Campaigns(workspace / "campaigns.sqlite")
    with sqlite3.connect(store.path) as db:
        db.execute("INSERT INTO campaigns VALUES (?,?)", (key, json.dumps(campaign)))
        for sha, content in assets.items():
            db.execute("INSERT INTO assets VALUES (?,?)", (sha, content))
        store._new_label(db, campaign, name="MBP saved demo · six design rounds")
    folder = workspace / "agents"
    folder.mkdir()
    (folder / (key + ".json")).write_bytes(data["agents.json"])
    for name, content in data.items():
        if name.startswith("live/"):
            path = workspace / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    return manifest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workspace", type=Path, required=True)
    args = p.parse_args()
    m = import_demo(args.workspace)
    print(
        f"Imported {m['scientific_rounds']} real design rounds into {workspace_path(args.workspace)}"
    )
    print("Read-only: no new predictions, model calls or automatic continuation.")


if __name__ == "__main__":
    main()

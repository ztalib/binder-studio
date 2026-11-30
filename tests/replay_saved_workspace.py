"""Execute the real manual notebook from a clean clone with external requests forbidden."""

import argparse
import os
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile


def main():
    import nbformat
    from nbclient import NotebookClient

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--campaign", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if subprocess.check_output(
        ["git", "status", "--porcelain"], cwd=root, text=True
    ).strip():
        raise ValueError("Commit the version before clean-checkout replay.")
    checkout = Path(tempfile.mkdtemp(prefix="binder-studio-replay-")) / "checkout"
    subprocess.run(
        ["git", "clone", "--quiet", "--no-local", str(root), str(checkout)], check=True
    )
    workspace = checkout / ".studio"
    workspace.mkdir()
    with (
        sqlite3.connect(args.workspace / "campaigns.sqlite") as source,
        sqlite3.connect(workspace / "campaigns.sqlite") as target,
    ):
        source.backup(target)
    for name in ["live", "agents"]:
        if (args.workspace / name).exists():
            shutil.copytree(args.workspace / name, workspace / name)
    hashes = {
        str(p.relative_to(workspace)): hashlib.sha256(p.read_bytes()).hexdigest()
        for name in ["live", "agents"]
        for p in (workspace / name).rglob("*")
        if p.is_file()
    }
    notebook = nbformat.read(checkout / "notebooks/manual.ipynb", as_version=4)
    notebook.cells.insert(
        0,
        nbformat.v4.new_code_cell(
            "import sys, requests\nfrom pathlib import Path\nsys.path.insert(0,str(Path.cwd()))\nimport binder_studio\nassert Path(binder_studio.__file__).is_relative_to(Path.cwd())\ndef forbidden(*args,**kwargs): raise AssertionError('Offline replay attempted HTTP')\nrequests.sessions.Session.request=forbidden"
        ),
    )
    for cell in notebook.cells:
        if cell.cell_type == "code" and "campaign_id = store.ids()[0]" in cell.source:
            cell.source = cell.source.replace(
                "store.ids()[0] if store.ids() else None", repr(args.campaign)
            )
    NotebookClient(notebook, timeout=60, kernel_name=os.environ.get("STUDIO_TEST_KERNEL", "python3")).execute(
        cwd=str(checkout)
    )
    output = "\n".join(
        o.get("text", "") for c in notebook.cells for o in c.get("outputs", [])
    )
    states = [
        json.loads(p.read_text()) for p in (workspace / "live").glob("*/state.json")
    ]
    states = [s for s in states if s["campaign_id"] == args.campaign]
    for state in states:
        assert state["id"] in output, state["id"]
    for name, sha in hashes.items():
        assert hashlib.sha256((workspace / name).read_bytes()).hexdigest() == sha, name
    args.output.mkdir(parents=True, exist_ok=True)
    nbformat.write(notebook, args.output / "manual-replay.ipynb")
    receipt = dict(
        commit=subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=checkout, text=True
        ).strip(),
        checkout=str(checkout),
        campaign_id=args.campaign,
        scientific_runs=[
            dict(
                id=s["id"],
                status=s["status"],
                reason=s["reason"],
                remote_requests=s["remote_requests"],
                reserved_usd=s["reserved_usd"],
            )
            for s in states
        ],
        artifact_sha256=hashes,
        provider_requests=0,
    )
    (args.output / "notebook-replay.json").write_text(json.dumps(receipt, indent=2))
    print(
        f"Clean-checkout notebook: {len(states)} scientific runs and {len(hashes)} files preserved; zero HTTP requests."
    )


if __name__ == "__main__":
    main()

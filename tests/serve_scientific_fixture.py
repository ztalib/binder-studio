"""Serve explicit synthetic full-stage evidence for the actual browser/notebook check."""

import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from binder_studio.campaign import Campaigns
from binder_studio.live import LiveRuns
import test_scientific_execution

def prepare(workspace):
    workspace = Path(workspace)
    workspace.mkdir(parents=True, exist_ok=True)
    store = Campaigns(workspace / "campaigns.sqlite")
    case = json.loads((ROOT / "examples/synthetic.json").read_text())
    case["objective"] = (
        "Synthetic full-stage interface test — no real design or prediction."
    )
    campaign = store.create(case, dict(rounds=1, requests=4, seconds=60))
    fixture = test_scientific_execution.ScienceExecutionTests()
    fixture.setUp()
    try:
        state = fixture.finish()
        live = LiveRuns(workspace)
        shutil.copytree(fixture.live.folder(state["id"]), live.folder(state["id"]))
        state["campaign_id"] = campaign["id"]
        live.write(state)
    finally:
        fixture.doCleanups()
    return campaign["id"], state["id"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--port", default="0")
    args = parser.parse_args()
    prepare(args.workspace)
    from binder_studio.web import main

    sys.argv = ["binder_studio.web", "--workspace", args.workspace, "--port", args.port]
    main()

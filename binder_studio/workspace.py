"""Open the shared workspace or initialize a fresh campaign from a public case."""

import argparse
import time
from pathlib import Path
from .environment import load_environment, resources, workspace_path, require_writable
from .campaign import Campaigns
from .live import LiveRuns
from .agents import Agents
from .evidence import load_case


def open_workspace(workspace=None):
    load_environment()
    path = workspace_path(workspace)
    store = Campaigns(path / "campaigns.sqlite")
    live = LiveRuns(path)
    return store, live, Agents(path, store, live)


def create_campaign(workspace, case="mbp", name=None):
    path = workspace_path(workspace)
    require_writable(path)
    store, live, agents = open_workspace(path)
    source = Path(case)
    if not source.is_file():
        if Path(case).name != case:
            raise ValueError("Provide a case.json file or a bundled case name.")
        source = resources() / "examples" / case / "case.json"
    definition, assets = load_case(source)
    state = store.create(
        definition,
        dict(rounds=len(definition["rounds"]), requests=100, seconds=600),
        assets,
        name=name,
    )
    # Import the declared local reference steps; never call a scientific provider.
    for _ in definition["rounds"]:
        state = store.command(state["id"], state["version"], "one")
        for _ in range(2):
            if store.get(state["id"])["status"] != "running":
                break
            store.step(state["id"])
        state = store.get(state["id"])
    return state


def create_target_campaign(
    workspace, objective, *, name=None, accession=None, chain=""
):
    """Create a brief-only draft and optionally import its public target; no model calls."""
    from .target_import import import_target

    store, _, _ = open_workspace(workspace)
    state = store.create(
        dict(objective=objective, rounds=[], metadata={"workflow": "new_target"}),
        dict(rounds=2, requests=3, seconds=300),
        name=name,
    )
    return (
        import_target(store, state["id"], state["version"], accession, chain)
        if accession
        else state
    )


def run_pending(agents, run_id, *, max_seconds=600, poll_seconds=5):
    """Advance an already approved run without a web server; never authorizes work."""
    from .decisions import advance

    require_writable(agents.root.parent)
    if not 1 <= max_seconds <= 3600 or not 0 < poll_seconds <= 10:
        raise ValueError("Use a bounded observation window and polling interval.")
    end = time.monotonic() + max_seconds
    while time.monotonic() < end:
        state = advance(agents, run_id)
        if state["status"] != "running":
            return state
        time.sleep(min(poll_seconds, max(0, end - time.monotonic())))
    return agents.live.get(run_id)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workspace", required=True, type=Path)
    p.add_argument("--case", default="mbp")
    p.add_argument("--name", default=None)
    args = p.parse_args()
    state = create_campaign(args.workspace, args.case, args.name)
    print(state["display"]["label"])
    print("Campaign ID:", state["id"])
    print(
        "Reference imported locally. No model call or scientific prediction submitted."
    )


if __name__ == "__main__":
    main()

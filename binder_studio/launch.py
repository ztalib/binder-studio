"""Launch a writable workspace or import/reopen the saved demonstration."""

import argparse
from pathlib import Path
import sys

from .demo import import_demo
from .environment import is_demo
from . import web


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("new", "demo"))
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    workspace = (
        (
            args.workspace
            or Path(".studio-demo" if args.mode == "demo" else ".studio-live")
        )
        .expanduser()
        .resolve()
    )
    if args.mode == "demo":
        if is_demo(workspace):
            if not (workspace / "campaigns.sqlite").is_file():
                parser.error(
                    "Demo workspace is incomplete. Choose a new --workspace path."
                )
            print(f"Opening saved demo: {workspace}", flush=True)
        else:
            try:
                import_demo(workspace)
            except ValueError as exc:
                parser.error(str(exc))
            print(f"Imported saved demo: {workspace}", flush=True)
    else:
        if is_demo(workspace):
            parser.error(
                "This is a saved demo. Choose another --workspace for your own work."
            )
        print(f"Opening your workspace (created on first use): {workspace}", flush=True)
    print(
        "Stop with Control+C. Refresh your browser after switching workspaces.",
        flush=True,
    )
    sys.argv = [
        "binder_studio.web",
        "--workspace",
        str(workspace),
        "--port",
        str(args.port),
    ]
    web.main()


if __name__ == "__main__":
    main()

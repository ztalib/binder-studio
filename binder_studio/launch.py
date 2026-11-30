"""Start a workspace or saved demo, or stop the server on a selected port."""

import argparse
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

from .demo import import_demo
from .environment import is_demo
from . import web


def listener_pids(port):
    """Discover listeners without trusting a stale PID file."""
    result = subprocess.run(
        ["lsof", "-nP", "-t", f"-iTCP:{port}", "-sTCP:LISTEN"],
        capture_output=True,
        text=True,
    )
    if result.returncode not in (0, 1) or result.stderr.strip():
        raise ValueError(
            "Could not inspect listening processes: " + result.stderr.strip()
        )
    return {int(line) for line in result.stdout.splitlines() if line.strip()}


def studio_process(pid):
    result = subprocess.run(
        ["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True
    )
    executable, separator, arguments = result.stdout.strip().partition(" -m ")
    # ps does not quote executable paths containing spaces. Split on the module
    # flag instead, and require that it immediately follows a Python executable.
    return bool(
        separator
        and re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", Path(executable).name.lower())
        and arguments.split(maxsplit=1)[0]
        in ("binder_studio.launch", "binder_studio.web")
    )


def stop_server(port):
    pids = listener_pids(port)
    if not pids:
        print(f"No server is listening on port {port}. Nothing to stop.")
        return
    if len(pids) != 1:
        raise ValueError(f"Multiple listeners on port {port}; no process was stopped.")
    pid = pids.pop()
    if not studio_process(pid):
        raise ValueError(
            f"Port {port} belongs to another program (PID {pid}); refusing to stop it."
        )
    # Recheck the listening socket immediately before sending the signal.
    if listener_pids(port) != {pid}:
        raise ValueError("The listener changed; run stop again to inspect it afresh.")
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass  # The server already exited.
    deadline = time.monotonic() + 5
    while pid in listener_pids(port):
        if time.monotonic() >= deadline:
            raise ValueError(
                f"PID {pid} did not stop within 5 seconds; no force-kill sent."
            )
        time.sleep(0.1)
    print(
        f"Stopped Binder Studio on port {port} (PID {pid}). Saved results are retained."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("new", "demo", "stop"))
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Choose a port between 1 and 65535.")
    if args.mode == "stop":
        if args.workspace:
            parser.error("stop selects a server by --port, not --workspace.")
        try:
            stop_server(args.port)
        except FileNotFoundError:
            parser.error("Stopping needs lsof and ps installed (standard on macOS).")
        except (ValueError, PermissionError) as exc:
            parser.error(str(exc))
        return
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
        f"Stop with Control+C or ./run.sh stop --port {args.port}. "
        "Refresh your browser after switching workspaces.",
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

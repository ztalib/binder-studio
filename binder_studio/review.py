"""Record one coding turn and its checks for the Build review screen."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from uuid import uuid4


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def save(path, record):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
        json.dump(record, handle, indent=2)
    os.replace(handle.name, path)


def begin(folder, goal, acceptance):
    folder.mkdir(parents=True, exist_ok=True)
    head = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD"], capture_output=True, text=True
    )
    base = (
        head.stdout.strip()
        if head.returncode == 0
        else git("hash-object", "-w", "-t", "tree", os.devnull)
    )
    key = uuid4().hex[:12]
    record = dict(
        id=key,
        goal=goal,
        acceptance=acceptance,
        base=base,
        opened=time.time(),
        attempts=[],
    )
    save(folder / (key + ".json"), record)
    return key


def check(folder, key, interfaces):
    path = folder / (key + ".json")
    if not path.is_file() or path.parent.resolve() != folder.resolve():
        raise ValueError("Unknown build turn.")
    with open(path.with_suffix(".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        record = json.loads(path.read_text())
        head = git("rev-parse", "HEAD")
        if git("status", "--porcelain"):
            raise ValueError(
                "Commit the work for this turn so its checks identify an exact version."
            )
        base = record["base"]
        for prior in record["attempts"]:
            if prior["status"] == "checking":
                prior["status"] = "interrupted"
                for step in prior["checks"]:
                    if step["status"] == "running":
                        step["status"] = "interrupted"
        attempt = dict(
            head=head,
            started=time.time(),
            status="checking",
            checks=[],
            files=git("diff", "--name-status", base, head),
            diff=git(
                "diff",
                "--no-ext-diff",
                "--no-color",
                base,
                head,
                "--",
                "binder_studio",
                "tests",
            )[:32000],
        )
        record["attempts"].append(attempt)
        jobs = [
            ("Change formatting", ["git", "diff", "--check", base, head]),
            (
                "Offline campaign and recovery tests",
                [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
            ),
        ]
        interface_changes = git(
            "diff",
            "--name-only",
            base,
            head,
            "--",
            "binder_studio/web.py",
            "binder_studio/*.js",
            "binder_studio/*.html",
            "binder_studio/*.css",
            "notebooks",
        )
        if interfaces or interface_changes:
            jobs.append(
                (
                    "Browser and notebook walkthrough",
                    [sys.executable, "tests/check_interfaces.py"],
                )
            )
        for title, args in jobs:
            item = dict(name=title, status="running", started=time.time())
            attempt["checks"].append(item)
            save(path, record)
            try:
                run = subprocess.run(args, text=True, capture_output=True, timeout=90)
                passed = run.returncode == 0
                output = run.stdout + run.stderr
            except subprocess.TimeoutExpired:
                passed, output = False, "Check exceeded its 90-second limit."
            item.update(
                status="passed" if passed else "failed",
                output=output[-12000:],
                ended=time.time(),
            )
            if not passed:
                attempt["status"] = "failed"
                break
        if attempt["status"] == "checking":
            attempt["status"] = "passed"
        if git("rev-parse", "HEAD") != head or git("status", "--porcelain"):
            attempt["status"] = "worktree changed"
        attempt["ended"] = time.time()
        save(path, record)
        return attempt["status"] == "passed"


def review_rows(folder):
    rows = []
    for path in folder.glob("*.json"):
        record = json.loads(path.read_text())
        record["walkthroughs"] = [
            json.loads(p.read_text())
            for p in sorted((folder / "walkthroughs" / record["id"]).glob("*.json"))
        ]
        rows.append(record)
    return sorted(rows, key=lambda r: r["opened"], reverse=True)


def sign_off(folder, turn, head, note):
    if (
        not isinstance(turn, str)
        or len(turn) != 12
        or any(c not in "0123456789abcdef" for c in turn)
    ):
        raise ValueError("Unknown build turn.")
    path = folder / (turn + ".json")
    if not path.is_file() or head not in [
        a["head"] for a in json.loads(path.read_text())["attempts"]
    ]:
        raise ValueError("Select a checked code version.")
    if not isinstance(note, str) or not 1 <= len(note.strip()) <= 2000:
        raise ValueError("Enter a brief walkthrough note.")
    dest = folder / "walkthroughs" / turn
    dest.mkdir(parents=True, exist_ok=True)
    save(
        dest / (uuid4().hex + ".json"),
        dict(head=head, time=time.time(), note=note.strip()),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("begin")
    start.add_argument("goal")
    start.add_argument("acceptance")
    finish = commands.add_parser("check")
    finish.add_argument("turn")
    finish.add_argument("--interfaces", action="store_true")
    args = parser.parse_args()
    folder = Path(".studio/reviews")
    if args.command == "begin":
        print(begin(folder, args.goal, args.acceptance))
    else:
        passed = check(folder, args.turn, args.interfaces)
        print(
            "Checks passed." if passed else "Inspect the check results in Build review."
        )
        sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()

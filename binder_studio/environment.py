"""Shared paths, explicit dotenv loading and saved-demo execution guard."""

import os
import re
import shlex
import json
from pathlib import Path


def resources():
    packaged = Path(__file__).with_name("_resources")
    return packaged if packaged.is_dir() else Path(__file__).resolve().parent.parent


def load_environment(path=".env"):
    """Read literal KEY=value lines; shell evaluation/interpolation is never performed."""
    path = Path(path)
    if not path.is_file():
        return
    for number, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:]
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            raise ValueError(
                f"Invalid environment setting on line {number}; use KEY=value."
            )
        values = shlex.split(value, comments=True)
        if len(values) > 1:
            raise ValueError(f"Quote values containing spaces on line {number}.")
        os.environ.setdefault(key, values[0] if values else "")


def workspace_path(value=None):
    return (
        Path(value or os.environ.get("STUDIO_WORKSPACE") or ".studio")
        .expanduser()
        .resolve()
    )


def default_profile(workspace):
    explicit = os.environ.get("STUDIO_AGENT_CONFIG")
    if explicit:
        return Path(explicit).expanduser().resolve()
    # Copy user-editable defaults once; never write into an installed package.
    folder = Path(workspace) / "config"
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("agent.json", "folding.json", "science-cases.json"):
        target = folder / name
        if target.exists():
            continue
        source = resources() / "config" / name
        value = json.loads(source.read_text())
        if name == "science-cases.json":
            value = [str((source.parent / item).resolve()) for item in value]
        try:
            with target.open("x") as handle:
                json.dump(value, handle, indent=2)
        except FileExistsError:
            pass  # A second interface initialized this workspace first.
    return folder / "agent.json"


def is_demo(workspace):
    return (Path(workspace) / "DEMO.json").is_file()


def require_writable(workspace):
    if is_demo(workspace):
        raise ValueError(
            "Saved MBP demo is read-only. Create a separate live workspace to run new work."
        )

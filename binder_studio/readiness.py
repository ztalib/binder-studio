"""Read-only local prerequisites; never submit requests or expose key values."""

import importlib.util
import os
from . import providers


def installation_checks():
    checks = []
    for module, label in [
        ("requests", "Provider connections"),
        ("gemmi", "Structure reader"),
        ("numpy", "Numerical tools"),
        ("Bio", "Target analysis"),
        ("scipy", "Scientific measurements"),
        ("torch", "PyTorch"),
    ]:
        checks.append(
            dict(name=label, ready=importlib.util.find_spec(module) is not None)
        )
    try:
        providers.mpnn_location()
        mpnn = True
    except ValueError:
        mpnn = False
    checks.append(dict(name="ProteinMPNN sequence designer", ready=mpnn))
    return checks


def status():
    local = installation_checks()
    connections = [
        dict(name=name, ready=bool(os.environ.get(key, "").strip()))
        for name, key in [
            ("AI adviser", "OPENAI_API_KEY"),
            ("Backbone generation", "NVIDIA_API_KEY"),
            ("Structure prediction", "BOLTZ_API_KEY"),
        ]
    ]
    return dict(
        local=local,
        connections=connections,
        installation_ready=all(c["ready"] for c in local),
        ready=all(c["ready"] for c in local + connections),
        setup_command="./run.sh setup",
        note="Keys are configured locally; access and provider balances have not been tested.",
    )


def require_ready():
    result = status()
    missing = [
        c["name"] for c in result["local"] + result["connections"] if not c["ready"]
    ]
    if missing:
        raise ValueError(
            "Not ready to run: "
            + ", ".join(missing)
            + ". Open installation and connections, run ./run.sh setup for missing tools, then recheck. Your plan is saved; no run allowance was granted."
        )

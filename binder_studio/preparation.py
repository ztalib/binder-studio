"""Prepare a target-only coordinate input and an explicit draft design plan."""

import hashlib
import math

from .evidence import digest, read_pdb


def prepare_target(source, spec, interface):
    required = {
        "chain",
        "first_residue",
        "last_residue",
        "hotspots",
        "backbones",
        "sequences_per_backbone",
        "binder_min_length",
        "binder_max_length",
        "seed",
        "max_cost_usd",
    }
    if not isinstance(spec, dict) or set(spec) not in (
        required,
        required | {"sampling_temperature"},
    ):
        raise ValueError("Supply the complete design preparation settings.")
    temperature = spec.get("sampling_temperature", 0.1)
    if (
        type(temperature) not in (int, float)
        or not math.isfinite(temperature)
        or not 0.01 <= temperature <= 1
    ):
        raise ValueError("Sequence sampling temperature must be between 0.01 and 1.0.")
    if spec["chain"] != interface["target_chain"]:
        raise ValueError("The design chain must match the evaluated target role.")
    for key in required - {"chain", "hotspots", "max_cost_usd"}:
        if type(spec[key]) is not int:
            raise ValueError(f"{key} must be a whole number.")
    if spec["first_residue"] > spec["last_residue"]:
        raise ValueError("The construct end must follow its start.")
    if not (
        1 <= spec["backbones"] <= 100 and 1 <= spec["sequences_per_backbone"] <= 100
    ):
        raise ValueError("Choose 1–100 backbones and sequences per backbone.")
    if not 20 <= spec["binder_min_length"] <= spec["binder_max_length"] <= 300:
        raise ValueError("Binder length must be between 20 and 300 residues.")
    if not 0 <= spec["seed"] < 2**31:
        raise ValueError("Seed must fit a nonnegative 31-bit integer.")
    cost = spec["max_cost_usd"]
    if type(cost) not in (float, int) or not math.isfinite(cost) or cost < 0:
        raise ValueError("Proposed budget must be a finite, nonnegative dollar amount.")
    allowed = {r["residue"] for r in interface["patch"]}
    hotspots = spec["hotspots"]
    if (
        not isinstance(hotspots, list)
        or not hotspots
        or any(not isinstance(r, str) for r in hotspots)
        or len(set(hotspots)) != len(hotspots)
        or not set(hotspots) <= allowed
    ):
        raise ValueError(
            "Select unique target residue IDs from the evaluated contact patch."
        )
    read_pdb(source)
    lines = [
        line
        for line in source.splitlines()
        if line.startswith("ATOM  ")
        and line[21] == spec["chain"]
        and spec["first_residue"] <= int(line[22:26]) <= spec["last_residue"]
        and line[16] in (" ", "A")
        and float(line[54:60]) > 0
    ]
    if not lines:
        raise ValueError("The chosen construct has no coordinates.")
    pdb = "\n".join(lines + ["TER", "END", ""])
    _, residues, _, _, _ = read_pdb(pdb)
    modeled = {r for c, r in residues}
    if not set(hotspots) <= modeled:
        raise ValueError("Every hotspot must be present in the selected construct.")
    # Preserve coordinates as deposited. No missing atoms or residues are invented.
    report = dict(
        settings=spec,
        target_sha256=hashlib.sha256(pdb.encode()).hexdigest(),
        target_residues=len(modeled),
        sequence_slots=spec["backbones"] * spec["sequences_per_backbone"],
        interface_fingerprint=interface["fingerprint"],
        status="Prepared draft",
        provider_submissions=0,
        method="Select positive-occupancy ATOM records in the declared chain and inclusive author-number range; retain blank/A alternate locations and original atom/residue IDs.",
        prerequisites=[
            "Confirm the construct, mapped conditioning hotspots and grading policy.",
            "Connect and validate generation and prediction adapters with cumulative request, time and cost accounting.",
        ],
        budget_status="No live spending budget set."
        if cost == 0
        else "Proposed budget recorded; live execution remains unavailable.",
    )
    report["id"] = digest(report)[:16]
    return pdb, report

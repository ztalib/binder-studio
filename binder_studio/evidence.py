"""Validate and evaluate portable, local evidence using declared chain roles."""

import hashlib
import json
import math
from pathlib import Path

EVALUATOR_VERSION = "reference-evidence-1"
OPERATIONS = {
    "coordinate_inventory",
    "interface_contacts",
    "published_observation",
    "target_surface",
}


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def load_case(path):
    """Load a case and verify each bundled asset before importing its bytes."""
    path = Path(path)
    case = json.loads(path.read_text())
    assets = {}
    for entry in case.get("assets", []):
        source = (path.parent / entry["path"]).resolve()
        if not source.is_relative_to(path.parent.resolve()):
            raise ValueError("Case assets must live inside the case folder.")
        data = source.read_text()
        key = hashlib.sha256(data.encode()).hexdigest()
        if key != entry["sha256"]:
            raise ValueError("Case asset checksum mismatch.")
        assets[key] = data
    return case, assets


def validate_evidence(case, assets):
    definitions = case.get("evidence", {})
    if not isinstance(definitions, dict):
        raise ValueError("Evidence definitions must be keyed by record ID.")
    for key, spec in definitions.items():
        if not isinstance(key, str) or not isinstance(spec, dict):
            raise ValueError("Invalid evidence definition.")
        common = {"title", "operation", "source"}
        operation = spec.get("operation")
        extra = (
            {"summary", "measurements"}
            if operation == "published_observation"
            else {"asset", "target_chain", "reference_chain"}
        )
        if operation == "target_surface":
            extra = {"asset", "source_asset", "target_chain"}
        if operation == "interface_contacts":
            extra.add("cutoff_angstrom")
        if operation not in OPERATIONS or set(spec) != common | extra:
            raise ValueError("Unsupported evidence operation or settings.")
        if not all(isinstance(spec[k], str) and spec[k] for k in common):
            raise ValueError("Evidence requires a title, operation and source.")
        if not spec["source"].startswith("https://"):
            raise ValueError("Evidence sources must use HTTPS.")
        if operation != "published_observation":
            if spec["asset"] not in assets or (
                operation == "target_surface" and spec["source_asset"] not in assets
            ):
                raise ValueError("Evidence asset is missing.")
            chains = (
                (spec["target_chain"],)
                if operation == "target_surface"
                else (spec["target_chain"], spec["reference_chain"])
            )
            if any(not isinstance(c, str) or len(c) != 1 for c in chains) or (
                len(chains) == 2 and chains[0] == chains[1]
            ):
                raise ValueError("Supply distinct single-character PDB chain roles.")
        if operation == "interface_contacts":
            cutoff = spec["cutoff_angstrom"]
            if type(cutoff) not in (int, float) or not 0 < cutoff <= 10:
                raise ValueError("Contact cutoff must be between 0 and 10 angstrom.")
        if operation == "published_observation":
            if not isinstance(spec["summary"], str) or not isinstance(
                spec["measurements"], list
            ):
                raise ValueError(
                    "Published observations need a summary and measurement list."
                )
    for plan in case["rounds"]:
        if definitions and any(record not in definitions for record in plan["records"]):
            raise ValueError("Every round record needs an evidence definition.")
    for key, data in assets.items():
        if hashlib.sha256(data.encode()).hexdigest() != key:
            raise ValueError("Asset content does not match its fingerprint.")


def read_pdb(text):
    """Read one coordinate model, retaining author residue IDs and insertion codes."""
    atoms = []
    residues = {}
    deposited = {}
    missing = []
    heterogens = set()
    model_seen = False
    for line in text.splitlines():
        if line.startswith("MODEL "):
            if model_seen:
                raise ValueError(
                    "Prepare one explicit coordinate model for this evaluator."
                )
            model_seen = True
        if line.startswith("SEQRES"):
            deposited[line[11]] = int(line[13:17])
        if line.startswith("REMARK 465") and len(line) >= 27 and line[19:20].strip():
            try:
                number = int(line[21:26])
            except ValueError:
                continue
            missing.append(
                dict(
                    chain=line[19],
                    residue=str(number) + line[26:27].strip(),
                    name=line[15:18],
                )
            )
        if line.startswith("HETATM"):
            heterogens.add(line[17:20].strip())
        if not line.startswith("ATOM  ") or line[16] not in (" ", "A"):
            continue
        if float(line[54:60]) <= 0:
            continue
        element = line[76:78].strip() or line[12:16].strip()[0]
        if element in ("H", "D"):
            continue
        chain, residue = line[21], str(int(line[22:26])) + line[26].strip()
        name = line[17:20]
        xyz = tuple(float(line[i : i + 8]) for i in (30, 38, 46))
        if not all(math.isfinite(x) for x in xyz):
            raise ValueError("Coordinates must be finite.")
        atoms.append((chain, residue, name, xyz))
        residues[(chain, residue)] = name
    if not atoms:
        raise ValueError("No resolved protein atoms.")
    return atoms, residues, deposited, missing, sorted(heterogens)


def evaluate(spec, assets):
    operation = spec["operation"]
    result = dict(
        title=spec["title"],
        source=spec["source"],
        operation=operation,
        fingerprint=digest({"definition": spec, "evaluator": EVALUATOR_VERSION}),
    )
    if operation == "target_surface":
        from .target_import import surface_evidence

        target, measured = surface_evidence(
            assets[spec["source_asset"]], spec["target_chain"]
        )
        if hashlib.sha256(target.encode()).hexdigest() != spec["asset"]:
            raise ValueError(
                "Prepared target differs from the preserved source mapping."
            )
        return dict(
            result,
            **measured,
            kind="Calculated geometry, not binding evidence",
            source_sha256=spec["source_asset"],
            target_sha256=spec["asset"],
        )
    if operation == "published_observation":
        return dict(
            result,
            kind="Published assay evidence",
            summary=spec["summary"],
            measurements=spec["measurements"],
        )
    atoms, residues, deposited, missing, heterogens = read_pdb(assets[spec["asset"]])
    target, reference = spec["target_chain"], spec["reference_chain"]
    for chain in (target, reference):
        if not any(c == chain for c, _ in residues):
            raise ValueError("A declared chain has no resolved coordinates.")
    if operation == "coordinate_inventory":
        alpha_carbons = {}
        for line in assets[spec["asset"]].splitlines():
            if (
                line.startswith("ATOM  ")
                and line[12:16].strip() == "CA"
                and line[16] in (" ", "A")
                and float(line[54:60]) > 0
            ):
                alpha_carbons[(line[21], str(int(line[22:26])) + line[26].strip())] = [
                    float(line[i : i + 8]) for i in (30, 38, 46)
                ]
        chains = []
        for role, chain in (("target", target), ("reference", reference)):
            selected = [
                dict(residue=r, name=name, xyz=alpha_carbons.get((c, r)))
                for (c, r), name in residues.items()
                if c == chain
            ]
            chains.append(
                dict(
                    role=role,
                    chain=chain,
                    resolved=len(selected),
                    deposited=deposited.get(chain),
                    residues=selected,
                    missing=[r for r in missing if r["chain"] == chain],
                )
            )
        return dict(
            result,
            kind="Deposited structure observation",
            chains=chains,
            heterogens=heterogens,
            summary="Author residue numbering retained. Missing coordinates remain explicit.",
            method="One model; ATOM heavy atoms; positive occupancy; blank or A alternate location.",
        )
    cutoff = spec["cutoff_angstrom"]
    target_atoms = [a for a in atoms if a[0] == target]
    reference_atoms = [a for a in atoms if a[0] == reference]
    # A spatial grid keeps the local contact calculation small and predictable.
    grid = {}
    for atom in reference_atoms:
        box = tuple(math.floor(x / cutoff) for x in atom[3])
        grid.setdefault(box, []).append(atom)
    pairs = {}
    for _, residue, _, xyz in target_atoms:
        center = tuple(math.floor(x / cutoff) for x in xyz)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for _, other, _, coord in grid.get(
                        (center[0] + dx, center[1] + dy, center[2] + dz), []
                    ):
                        distance = math.dist(xyz, coord)
                        if distance <= cutoff:
                            key = residue, other
                            pairs[key] = min(distance, pairs.get(key, math.inf))
    contacts = [
        dict(target_residue=a, reference_residue=b, distance_angstrom=round(d, 3))
        for (a, b), d in pairs.items()
    ]
    patch = [
        dict(chain=target, residue=r, name=name)
        for (c, r), name in residues.items()
        if c == target and any(a == r for a, b in pairs)
    ]
    return dict(
        result,
        kind="Calculated from deposited coordinates",
        contacts=contacts,
        patch=patch,
        target_chain=target,
        reference_chain=reference,
        cutoff_angstrom=cutoff,
        summary=f"{len(patch)} target residues contact the reference across {len(contacts)} residue pairs.",
        method="Minimum heavy-atom distance per residue pair, including equality at the cutoff. Water excluded.",
    )


def advice(state):
    """Explain which declared evidence to inspect next, without proposing new compute."""
    definitions = state["case"].get("evidence")
    if not definitions:
        return None
    completed = len(state["completed"])
    next_plan = (
        state["case"]["rounds"][completed]
        if completed < len(state["case"]["rounds"])
        else None
    )
    missing = (
        [r for r in next_plan["records"] if r not in state["seen"]] if next_plan else []
    )
    return dict(
        kind="Rule-based evidence review",
        basis=list(state["seen"]),
        recommendation=(
            next_plan["reason"]
            if next_plan
            else "Review the resolved target patch and control limitations before preparing a design batch."
        ),
        next_records=missing,
        outstanding=state["case"].get("metadata", {}).get("outstanding", []),
    )

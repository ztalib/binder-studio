"""Exact multicomponent complex validation and source-numbered placement evidence.

Preserves the original inspect_complex checks while returning every declared
sample. Geometry extends Studio's existing C-alpha/nearest-heavy-atom operations.
No protein identity, chain letter or selection threshold is an engine default.
"""

import copy
import hashlib
import math

from .folding import _chain_positions, validate_protocol as validate_fold_protocol


def positions(structure, chain):
    """Protein components may be short peptides; the combined fit needs ≥3 atoms."""
    import gemmi

    if len(structure) != 1:
        raise ValueError("Expected one model.")
    matches = [c for c in structure[0] if c.name == chain]
    if len(matches) != 1:
        raise ValueError("Missing or duplicate component chain.")
    residues = list(matches[0])
    if not residues or len({str(r.seqid) for r in residues}) != len(residues):
        raise ValueError("Missing or duplicate component residues.")
    result, sequence = [], []
    for residue in residues:
        atoms = [a for a in residue if a.name == "CA"]
        if len(atoms) != 1 or not all(math.isfinite(x) for x in atoms[0].pos):
            raise ValueError("Missing, ambiguous or invalid component C-alpha.")
        result.append(atoms[0].pos)
        sequence.append(gemmi.find_tabulated_residue(residue.name).one_letter_code.upper())
    return "".join(sequence), result


def validate_protocol(protocol):
    if not isinstance(protocol, dict) or set(protocol) != {"model", "samples", "model_options", "target_msa", "binder_msa"}:
        raise ValueError("Declare the complex model, samples, options and both MSA choices.")
    # The same service has the same numeric option bounds in fold and complex jobs.
    validate_fold_protocol({k: protocol[k] for k in ("model", "samples", "model_options")} | {"chain_id": "validation"})
    if protocol["target_msa"] not in ("automatic", "empty") or protocol["binder_msa"] != "empty":
        raise ValueError("Choose automatic/empty target MSA and empty binder MSA.")
    return copy.deepcopy(protocol)


def prediction_body(targets, binder, *, binder_chain, protocol):
    protocol = validate_protocol(protocol)
    if not targets or binder_chain in targets:
        raise ValueError("Declare separate target components and binder chain.")
    entities = []
    for chain, sequence in [*targets.items(), (binder_chain, binder)]:
        if not isinstance(chain, str) or not chain.isalnum() or not sequence or set(sequence) - set("ACDEFGHIKLMNPQRSTVWY"):
            raise ValueError("Each protein needs an explicit chain and canonical sequence.")
        entity = dict(type="protein", chain_ids=[chain], value=sequence)
        if chain == binder_chain or protocol["target_msa"] == "empty":
            entity["msa"] = dict(type="empty")
        entities.append(entity)
    return dict(model=protocol["model"], input=dict(entities=entities,
                num_samples=protocol["samples"], model_options=protocol["model_options"]))


def component_sequences(coordinates):
    import gemmi

    structure = gemmi.read_structure_string(coordinates)
    if len(structure) != 1 or len({c.name for c in structure[0]}) != len(structure[0]):
        raise ValueError("Expected one model with unique target component IDs.")
    return {c.name: positions(structure, c.name)[0] for c in structure[0]}


def assess_complexes(designed_coordinates, target_coordinates, binder_sequence, samples, *,
                     designed_binder, predicted_binder, target_map, hotspots, contact_angstrom,
                     expected_samples):
    import gemmi
    import numpy as np

    if (type(expected_samples) is not int or not 1 <= expected_samples <= 100
            or contact_angstrom is not None and (type(contact_angstrom) not in (float, int) or not math.isfinite(contact_angstrom) or contact_angstrom <= 0)):
        raise ValueError("Declare the sample count and finite contact distance.")
    target = gemmi.read_structure_string(target_coordinates)
    design = gemmi.read_structure_string(designed_coordinates)
    target_sequences = component_sequences(target_coordinates)
    if (set(target_map) != set(target_sequences) or len(set(target_map.values())) != len(target_map)
            or predicted_binder in target_map.values()):
        raise ValueError("Every target component needs a distinct predicted-chain mapping.")
    _, designed_positions = _chain_positions(design, designed_binder)
    if len(designed_positions) != len(binder_sequence):
        raise ValueError("Binder sequence and designed backbone lengths differ.")
    source_ids = {c.name: [str(r.seqid) for r in c] for c in target[0]}
    patch = [(h["chain"], h["residue"]) for h in hotspots]
    if (not patch or len(set(patch)) != len(patch)
            or any(c not in source_ids or residue not in source_ids[c] for c, residue in patch)):
        raise ValueError("Every chosen hotspot must map to an exact source component/residue ID.")
    indexed = {}
    for sample in samples:
        i = sample["sample"]
        if type(i) is not int or not 1 <= i <= expected_samples or i in indexed:
            raise ValueError("Unexpected or duplicate complex sample identity.")
        indexed[i] = sample
    rows = []
    for index in range(1, expected_samples + 1):
        row = dict(sample=index, execution="not_run", reason="Required complex sample is missing.")
        sample = indexed.get(index)
        if sample:
            row["execution"] = "error"
            try:
                model = gemmi.read_structure_string(sample["cif"])
                expected = {target_map[c]: s for c, s in target_sequences.items()} | {predicted_binder: binder_sequence}
                if component_sequences(sample["cif"]) != expected:
                    raise ValueError("Complex chains or sequences differ from the frozen request.")
                metrics = sample["metrics"]
                for field in ("ptm", "iptm", "complex_plddt"):
                    v = metrics.get(field)
                    if type(v) not in (float, int) or not math.isfinite(v) or not 0 <= v <= 1:
                        raise ValueError("Missing or invalid complex confidence: " + field)
                _, binder_positions = _chain_positions(model, predicted_binder)
                shape = gemmi.superpose_positions(designed_positions, binder_positions)
                fixed, moving, mapping = [], [], []
                for source_chain, predicted_chain in target_map.items():
                    fixed += positions(target, source_chain)[1]
                    moving += positions(model, predicted_chain)[1]
                    mapping += [dict(source_chain=source_chain, source_residue=str(a.seqid),
                                     predicted_chain=predicted_chain, predicted_residue=str(b.seqid))
                                for a, b in zip(target[0][source_chain], model[0][predicted_chain], strict=True)]
                xyz = np.array([[p.x, p.y, p.z] for p in fixed])
                if len(fixed) < 3 or np.linalg.matrix_rank(xyz - xyz[0]) < 2:
                    raise ValueError("Insufficient target geometry for a rigid fit.")
                fit = gemmi.superpose_positions(fixed, moving)
                aligned = [gemmi.Position(*fit.transform.apply(p)) for p in binder_positions]
                pose = float(np.sqrt(np.mean([p.dist(q) ** 2 for p, q in zip(designed_positions, aligned, strict=True)])))
                binder_atoms = np.array([[a.pos.x, a.pos.y, a.pos.z] for r in model[0][predicted_binder] for a in r if a.element.name not in ("H", "D")])
                if not binder_atoms.size or not np.isfinite(binder_atoms).all():
                    raise ValueError("Missing/invalid binder heavy atoms.")
                distances = []
                for source_chain, residue in patch:
                    pred_chain = target_map[source_chain]
                    r = model[0][pred_chain][source_ids[source_chain].index(residue)]
                    xyz = np.array([[a.pos.x, a.pos.y, a.pos.z] for a in r if a.element.name not in ("H", "D")])
                    if not xyz.size or not np.isfinite(xyz).all():
                        raise ValueError("Missing/invalid hotspot heavy atoms.")
                    distance = float(np.linalg.norm(xyz[:, None, :] - binder_atoms[None, :, :], axis=2).min())
                    distances.append(dict(chain=source_chain, residue=residue, distance_angstrom=distance,
                                          contact=distance <= contact_angstrom if contact_angstrom is not None else None))
                if not all(math.isfinite(v) for v in (shape.rmsd, fit.rmsd, pose)):
                    raise ValueError("Non-finite complex fit.")
                row.update(execution="complete", reason="Exact components and all selected hotspots measured.",
                           confidence=copy.deepcopy(metrics), coordinate_sha256=hashlib.sha256(sample["cif"].encode()).hexdigest(),
                           binder_backbone_rmsd_angstrom=shape.rmsd, target_alignment_rmsd_angstrom=fit.rmsd,
                           target_aligned_pose_rmsd_angstrom=pose, hotspot_distances=distances,
                           hotspot_hits=sum(r["contact"] for r in distances) if contact_angstrom is not None else None, residue_mapping=mapping)
            except (KeyError, IndexError, TypeError, ValueError, RuntimeError) as exc:
                row["reason"] = str(exc)
        rows.append(row)
    complete = all(r["execution"] == "complete" for r in rows)
    return dict(algorithm="mapped-complex-placement-v1", execution="complete" if complete else "error",
                expected_samples=expected_samples, completed_samples=sum(r["execution"] == "complete" for r in rows),
                samples=rows, target_map=target_map, designed_binder=designed_binder, predicted_binder=predicted_binder,
                target_sha256=hashlib.sha256(target_coordinates.encode()).hexdigest(),
                designed_sha256=hashlib.sha256(designed_coordinates.encode()).hexdigest(),
                binder_sequence_sha256=hashlib.sha256(binder_sequence.encode()).hexdigest(),
                contact_angstrom=contact_angstrom, reason="All samples measured." if complete else "Complete or repair complex evidence before selection.")

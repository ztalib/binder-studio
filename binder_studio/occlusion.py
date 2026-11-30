"""Case-defined receptor obstruction, extracted from the manual notebook.

The numerical fit/measurement follows manual_occlusion and measure_step8. Biology,
chain roles, references and cutoffs are arguments, not engine defaults. See the
migration receipt for source hashes and saved-evidence equivalence.
"""

import copy
import hashlib
from io import StringIO
import math


def validate_recipe(recipe):
    required = {"fit_chains", "anchor_chains", "binder_chains", "receptor_chains",
                "anchor_radius_angstrom", "fit_rmsd_max_angstrom", "collision_angstrom"}
    if not isinstance(recipe, dict) or set(recipe) != required:
        raise ValueError("Declare all occlusion roles, fit region and quality/distance cutoffs.")
    mapping = recipe["fit_chains"]
    if not isinstance(mapping, dict) or not mapping or len(set(mapping.values())) != len(mapping):
        raise ValueError("Fit chains require a one-to-one reference-to-prediction map.")
    chains = list(mapping) + list(mapping.values())
    for key in ("anchor_chains", "binder_chains", "receptor_chains"):
        values = recipe[key]
        if not isinstance(values, list) or not values or len(set(values)) != len(values):
            raise ValueError("Declare a nonempty, unique chain list for " + key)
        chains += values
    if any(not isinstance(c, str) or not c for c in chains):
        raise ValueError("Every chain role needs an explicit ID.")
    if set(mapping.values()) & set(recipe["binder_chains"]) or set(mapping) & set(recipe["receptor_chains"]):
        raise ValueError("Fit components must be distinct from binder/receptor components.")
    for key in ("anchor_radius_angstrom", "fit_rmsd_max_angstrom", "collision_angstrom"):
        v = recipe[key]
        if type(v) not in (int, float) or not math.isfinite(v) or v <= 0:
            raise ValueError("Occlusion distances must be finite positive values.")
    return copy.deepcopy(recipe)


def residues(model, chain):
    from Bio.PDB import is_aa

    result = [r for r in model[chain] if is_aa(r)]
    # Preserve Bio.PDB's selected conformer, as used by the original notebook.
    if not result or any("CA" not in r for r in result):
        raise ValueError("Empty chain or missing C-alpha: " + chain)
    return result


def read_model(text, sequences):
    from Bio.PDB import MMCIFParser, PDBParser
    from Bio.SeqUtils import seq1

    parser = MMCIFParser(QUIET=True) if text.lstrip().startswith("data_") else PDBParser(QUIET=True)
    structure = parser.get_structure("input", StringIO(text))
    if len(structure) != 1:
        raise ValueError("Occlusion needs one coordinate model.")
    model = next(iter(structure))
    if set(c.id for c in model) != set(sequences):
        raise ValueError("Coordinate components differ from the declared sequences.")
    for chain, sequence in sequences.items():
        if "".join(seq1(r.resname) for r in residues(model, chain)) != sequence:
            raise ValueError("Coordinate sequence differs from request: " + chain)
    return model


def measure(predicted, reference, recipe):
    """Preserve the original sequence alignment, anchor selection and Bio.PDB fit."""
    import numpy as np
    from Bio.Align import PairwiseAligner
    from Bio.PDB import Superimposer
    from Bio.SeqUtils import seq1
    from scipy.spatial.distance import cdist

    reference = reference.copy()
    anchor = np.array([a.coord for c in recipe["anchor_chains"] for a in reference[c].get_atoms()
                       if a.element not in ("H", "D")])
    if not anchor.size or not np.isfinite(anchor).all():
        raise ValueError("Missing or invalid reference fit-region atoms.")
    aligner = PairwiseAligner(mode="global", match_score=2, mismatch_score=-1,
                             open_gap_score=-10, extend_gap_score=-0.5)
    fixed, moving, matches = [], [], []
    for ref_chain, pred_chain in recipe["fit_chains"].items():
        ref_residues, pred_residues = residues(reference, ref_chain), residues(predicted, pred_chain)
        alignment = aligner.align("".join(seq1(r.resname) for r in ref_residues),
                                  "".join(seq1(r.resname) for r in pred_residues))[0]
        for i, j in alignment.indices.T:
            if i < 0 or j < 0:
                continue
            ref_res, pred_res = ref_residues[i], pred_residues[j]
            if np.linalg.norm(anchor - ref_res["CA"].coord, axis=1).min() <= recipe["anchor_radius_angstrom"]:
                fixed.append(pred_res["CA"])
                moving.append(ref_res["CA"])
                matches.append(dict(reference_chain=ref_chain, predicted_chain=pred_chain,
                                    reference_residue=str(ref_res.id), predicted_residue=str(pred_res.id),
                                    reference_aa=ref_res.resname, predicted_aa=pred_res.resname))
    if (len(fixed) < 3 or not np.isfinite([a.coord for a in fixed + moving]).all()
            or np.linalg.matrix_rank(np.array([a.coord for a in fixed]) - fixed[0].coord) < 2):
        raise ValueError("Insufficient target coordinates for a rigid fit.")
    fit = Superimposer()
    fit.set_atoms(fixed, moving)
    fit.apply(list(reference.get_atoms()))
    binder = [r["CA"].coord for c in recipe["binder_chains"] for r in residues(predicted, c)]
    receptor = [r["CA"].coord for c in recipe["receptor_chains"] for r in residues(reference, c)]
    if not np.isfinite(binder).all() or not np.isfinite(receptor).all() or not np.isfinite(fit.rms):
        raise ValueError("Non-finite coordinates or fit.")
    distances = cdist(binder, receptor)
    return dict(fitted_atoms=len(fixed), fit_rmsd_angstrom=float(fit.rms),
                minimum_distance_angstrom=float(distances.min()),
                collision_pairs=int((distances <= recipe["collision_angstrom"]).sum()),
                correspondence=matches)


def decide_comparisons(rows, recipe):
    """A missing/invalid comparison overrides an otherwise valid miss."""
    recipe = validate_recipe(recipe)
    if not rows:
        raise ValueError("Declare a nonempty comparison panel.")
    result = copy.deepcopy(rows)
    for row in result:
        row.update(decision="hold", alignment_accepted=False)
        if row.get("execution") != "complete":
            continue
        matches = row.get("correspondence", [])
        if {m["reference_chain"] for m in matches} != set(recipe["fit_chains"]):
            row["reason"] = "Fit must include every declared target component."
        elif any(m["predicted_chain"] != recipe["fit_chains"][m["reference_chain"]]
                 or m["reference_aa"] != m["predicted_aa"] for m in matches):
            row["reason"] = "Fitted residue identities or chain mapping differ."
        elif not math.isfinite(row["fit_rmsd_angstrom"]) or row["fit_rmsd_angstrom"] > recipe["fit_rmsd_max_angstrom"]:
            row["reason"] = "Target alignment exceeds the declared quality limit."
        elif not math.isfinite(row["minimum_distance_angstrom"]) or row["minimum_distance_angstrom"] < 0:
            row["reason"] = "Invalid binder–receptor distance."
        else:
            collides = row["minimum_distance_angstrom"] <= recipe["collision_angstrom"]
            row.update(alignment_accepted=True, decision="eligible" if collides else "reject",
                       reason="Predicted C-alpha overlap." if collides else "No predicted C-alpha overlap.")
    decisions = [r["decision"] for r in result]
    decision = "hold" if "hold" in decisions else "reject" if "reject" in decisions else "eligible"
    return dict(algorithm="reference-fit-calpha-occlusion-v1", recipe=recipe,
                execution="complete" if all(r.get("execution") == "complete" for r in result) else "error",
                decision=decision, comparisons=result, expected_comparisons=len(result),
                valid_comparisons=sum(r["alignment_accepted"] for r in result),
                passing_comparisons=decisions.count("eligible"),
                reason={"hold": "Complete or repair the declared pose/reference panel.",
                        "reject": "At least one usable pose does not obstruct the reference receptor.",
                        "eligible": "Every declared pose/reference comparison predicts overlap; inhibition is unmeasured."}[decision])


def assess_occlusion(samples, references, *, expected_samples, sequences, recipe):
    """Account for the complete sample × reference panel, including missing inputs.

    samples maps declared sample IDs to coordinate text. Each reference has id,
    coordinates, sequences and sha256. No source files or remote calls are read.
    """
    from Bio.PDB.PDBExceptions import PDBException
    import numpy as np

    recipe = validate_recipe(recipe)
    if not expected_samples or len(set(expected_samples)) != len(expected_samples) or set(samples) - set(expected_samples):
        raise ValueError("Declare unique sample identities; no unexpected samples are allowed.")
    if not references or len({r["id"] for r in references}) != len(references):
        raise ValueError("Declare unique receptor references.")
    rows = []
    for sample in expected_samples:
        for ref in references:
            row = dict(sample=sample, reference=ref["id"], execution="error", reason="")
            try:
                text = samples.get(sample)
                if not text:
                    raise ValueError("Required complex sample is missing.")
                if hashlib.sha256(ref["coordinates"].encode()).hexdigest() != ref["sha256"]:
                    raise ValueError("Reference fingerprint differs from the declared input.")
                row.update(coordinate_sha256=hashlib.sha256(text.encode()).hexdigest(), reference_sha256=ref["sha256"])
                row.update(measure(read_model(text, sequences), read_model(ref["coordinates"], ref["sequences"]), recipe))
                row["execution"] = "complete"
            except (KeyError, TypeError, ValueError, PDBException, np.linalg.LinAlgError) as exc:
                row["reason"] = str(exc)
            rows.append(row)
    return decide_comparisons(rows, recipe)

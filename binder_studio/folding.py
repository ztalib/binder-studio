"""Binder-only fold measurements, extracted from the manual notebook calculation.

Protocol and interpretation: docs/interpreting-results.md. No submission,
filesystem writes, case defaults or biological pass/fail threshold live here.
"""

import hashlib
import math
import copy

METHOD = "all-residue C-alpha RMSD after rigid alignment; no trimming"
ALGORITHM = "binder-alone-ca-rmsd-v1"


def validate_protocol(protocol):
    """Freeze an explicitly chosen protocol, without inheriting model defaults."""
    if protocol is None:
        return None
    required = {"model", "samples", "chain_id", "model_options"}
    if not isinstance(protocol, dict) or set(protocol) != required:
        raise ValueError("Folding requires a model, sample count, chain ID and model options.")
    if not isinstance(protocol["model"], str) or not protocol["model"].strip():
        raise ValueError("Declare the folding model.")
    if type(protocol["samples"]) is not int or not 1 <= protocol["samples"] <= 10:
        raise ValueError("Declare between 1 and 10 folding samples per candidate.")
    if not isinstance(protocol["chain_id"], str) or not protocol["chain_id"].isalnum():
        raise ValueError("Declare a valid folding chain ID.")
    options = protocol["model_options"]
    if not isinstance(options, dict) or set(options) != {"recycling_steps", "sampling_steps", "step_scale"}:
        raise ValueError("Declare all three folding model options.")
    if any(type(options[k]) is not int or not 1 <= options[k] <= 1000 for k in ("recycling_steps", "sampling_steps")):
        raise ValueError("Invalid folding step counts.")
    if type(options["step_scale"]) not in (int, float) or not math.isfinite(options["step_scale"]) or not 0 < options["step_scale"] <= 10:
        raise ValueError("Invalid folding step scale.")
    return copy.deepcopy(protocol)


def prediction_body(sequence, protocol):
    protocol = validate_protocol(protocol)
    if protocol is None or not sequence or set(sequence) - set("ACDEFGHIKLMNPQRSTVWY"):
        raise ValueError("Declare the fold protocol and exact binder sequence.")
    return dict(model=protocol["model"], input=dict(
        entities=[dict(type="protein", chain_ids=[protocol["chain_id"]], value=sequence, msa={"type": "empty"})],
        num_samples=protocol["samples"], model_options=protocol["model_options"],
    ))


def summary(assessment):
    """Keep all measurements in adviser/table projections; coordinates stay inspectable."""
    if not assessment:
        return dict(status="not_run", reason="Binder-alone folding was not run.")
    result = copy.deepcopy(assessment)
    for sample in result.get("samples", []):
        sample.pop("aligned_coordinates", None)
    return result


def _chain_positions(structure, chain_id):
    import gemmi

    if len(structure) != 1:
        raise ValueError("Expected exactly one coordinate model.")
    chains = [chain for chain in structure[0] if chain.name == chain_id]
    if len(chains) != 1:
        raise ValueError("Expected exactly one declared binder chain.")
    sequence, positions, identities = [], [], set()
    for residue in chains[0]:
        identity = str(residue.seqid)
        if identity in identities:
            raise ValueError("Duplicate binder residue identity.")
        identities.add(identity)
        ca = [atom for atom in residue if atom.name == "CA"]
        if len(ca) != 1:
            raise ValueError("Each binder residue needs exactly one C-alpha atom.")
        pos = ca[0].pos
        if not all(math.isfinite(x) for x in (pos.x, pos.y, pos.z)):
            raise ValueError("Binder coordinates must be finite.")
        positions.append(gemmi.Position(pos.x, pos.y, pos.z))
        sequence.append(gemmi.find_tabulated_residue(residue.name).one_letter_code.upper())
    if len(positions) < 3:
        raise ValueError("At least three binder residues are required for alignment.")
    return "".join(sequence), positions


def assess_folds(designed_coordinates, sequence, samples, *, reference_chain,
                 predicted_chain, expected_samples):
    """Measure every declared sample against the original designed backbone.

    Samples are {sample: 1-based int, cif: text, metrics: provider confidences}.
    Missing/invalid samples retain their identity and put the complete summary on
    hold. No favorable-sample selection; a partial maximum is never a final rank.
    The designed backbone need not contain the subsequently designed sequence.
    """
    import gemmi

    if type(expected_samples) is not int or not 1 <= expected_samples <= 100:
        raise ValueError("Declare between 1 and 100 expected fold samples.")
    if not sequence or set(sequence) - set("ACDEFGHIKLMNPQRSTVWY"):
        raise ValueError("Declare the exact canonical binder sequence.")
    _, designed = _chain_positions(
        gemmi.read_structure_string(designed_coordinates), reference_chain
    )
    if len(designed) != len(sequence):
        raise ValueError("Sequence and designed backbone lengths differ; no trimming allowed.")
    indexed = {}
    for sample in samples:
        index = sample.get("sample")
        if type(index) is not int or not 1 <= index <= expected_samples or index in indexed:
            raise ValueError("Duplicate or unexpected fold sample identity.")
        indexed[index] = sample
    rows = []
    for index in range(1, expected_samples + 1):
        sample = indexed.get(index)
        if sample is None:
            rows.append(dict(sample=index, status="missing", reason="Expected fold sample is absent."))
            continue
        row = dict(sample=index, status="invalid")
        try:
            text = sample["cif"]
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Fold coordinates must be nonempty text.")
            row["coordinate_sha256"] = hashlib.sha256(text.encode()).hexdigest()
            model = gemmi.read_structure_string(text)
            if len(model) != 1 or [chain.name for chain in model[0]] != [predicted_chain]:
                raise ValueError("Predicted monomer must contain only the declared binder chain.")
            predicted_sequence, positions = _chain_positions(model, predicted_chain)
            if predicted_sequence != sequence:
                raise ValueError("Predicted binder sequence differs from the request.")
            if len(positions) != len(designed):
                raise ValueError("Predicted and designed lengths differ; no trimming allowed.")
            plddt, ptm = (float(sample["metrics"][key]) for key in ("complex_plddt", "ptm"))
            if not all(math.isfinite(x) and 0 <= x <= 1 for x in (plddt, ptm)):
                raise ValueError("Fold confidence must be finite and between zero and one.")
            fit = gemmi.superpose_positions(designed, positions)
            if not math.isfinite(fit.rmsd):
                raise ValueError("Invalid fold alignment.")
            aligned = [fit.transform.apply(p) for p in positions]
            row.update(status="complete", ca_rmsd_angstrom=fit.rmsd,
                       complex_plddt=plddt, ptm=ptm,
                       aligned_coordinates=[[p.x, p.y, p.z] for p in aligned])
        except (KeyError, TypeError, ValueError, RuntimeError) as exc:
            row["reason"] = str(exc)
        rows.append(row)
    complete = all(row["status"] == "complete" for row in rows)
    return dict(
        algorithm=ALGORITHM, method=METHOD,
        reference_chain=reference_chain, predicted_chain=predicted_chain,
        reference_sha256=hashlib.sha256(designed_coordinates.encode()).hexdigest(),
        sequence_sha256=hashlib.sha256(sequence.encode()).hexdigest(),
        expected_samples=expected_samples,
        completed_samples=sum(row["status"] == "complete" for row in rows),
        status="complete" if complete else "hold", samples=rows,
        worst_rmsd_angstrom=max(row["ca_rmsd_angstrom"] for row in rows) if complete else None,
        reason="All fold samples measured; no fold pass/fail threshold applied." if complete
        else "Complete or repair the missing/invalid fold evidence before using the summary.",
    )

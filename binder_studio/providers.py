"""Small adapters for real backbone generation, local sequence design and prediction."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

NVIDIA_URL = "https://health.api.nvidia.com/v1/biology/ipd/rfdiffusion/generate"
BOLTZ_URL = "https://api.boltz.bio/compute/v1/predictions/structure-and-binding"


class ProviderError(RuntimeError):
    """Retain safe response metadata so a failed acknowledgement is recoverable."""

    def __init__(self, provider, response):
        self.status_code = response.status_code
        self.request_id = response.headers.get("NVCF-REQID")
        self.receipt = dict(
            provider=provider,
            status_code=self.status_code,
            request_id=self.request_id,
            body=response.text[:500],
        )
        super().__init__(
            f"{provider or 'download'} HTTP {self.status_code}: {response.text[:500]}"
        )


def json_request(method, url, *, provider=None, body=None, timeout=60, poll_seconds=30):
    import requests

    key_name = {"nvidia": "NVIDIA_API_KEY", "boltz": "BOLTZ_API_KEY"}.get(provider)
    headers = {}
    if key_name:
        key = os.environ.get(key_name, "").strip()
        if not key:
            raise ValueError(f"Configure {key_name} in the server environment.")
        if provider == "boltz":
            headers["x-api-key"] = key
        else:
            headers["Authorization"] = "Bearer " + key
    if provider == "nvidia":
        if not 1 <= poll_seconds <= 300 or timeout <= poll_seconds:
            raise ValueError(
                "NVIDIA polling must be 1–300 seconds and shorter than the client timeout."
            )
        headers["nvcf-poll-seconds"] = str(poll_seconds)
    response = requests.request(
        method, url, json=body, headers=headers, timeout=timeout, allow_redirects=False
    )
    if response.status_code not in (200, 201, 202):
        raise ProviderError(provider, response)
    return response


def sequence(chain):
    import gemmi

    return "".join(
        gemmi.find_tabulated_residue(r.name).one_letter_code.upper()
        for r in chain
        if r.find_atom("CA", "*")
    )


def target_sequence(pdb):
    import gemmi

    structure = gemmi.read_pdb_string(pdb)
    if len(structure[0]) != 1:
        raise ValueError("Live pilot supports one prepared target chain.")
    return sequence(structure[0][0])


def generation_body(pdb, settings, seed):
    return dict(
        input_pdb=pdb,
        contigs=f"{settings['chain']}{settings['first_residue']}-{settings['last_residue']}/0 {settings['binder_min_length']}-{settings['binder_max_length']}",
        hotspot_res=[settings["chain"] + r for r in settings["hotspots"]],
        diffusion_steps=50,
        random_seed=seed,
    )


def prepare_generated(output_pdb, target_pdb, folder):
    """Identify the preserved target by sequence and map the generated binder explicitly."""
    import gemmi

    generated = gemmi.read_pdb_string(output_pdb)
    original = gemmi.read_pdb_string(target_pdb)
    target = original[0][0]
    chains = list(generated[0])
    matches = [c for c in chains if sequence(c) == sequence(target)]
    if len(chains) != 2 or len(matches) != 1:
        raise ValueError(
            "Generated output must contain one exact target and one new binder."
        )
    returned_target = matches[0]
    binder = next(c for c in chains if c.name != returned_target.name)
    for chain in chains:
        for residue in chain:
            for name in ("N", "CA", "C", "O"):
                if not residue.find_atom(name, "*"):
                    raise ValueError("Generated output has incomplete backbone atoms.")
    fit = gemmi.superpose_positions(
        [r.find_atom("CA", "*").pos for r in target],
        [r.find_atom("CA", "*").pos for r in returned_target],
    )
    if fit.rmsd > 0.5:
        raise ValueError(
            f"Generated target deformation {fit.rmsd:.3f} Å exceeds the 0.5 Å bound."
        )
    pose = gemmi.Structure()
    model = gemmi.Model("1")
    b = binder.clone()
    b.name = "A"
    t = returned_target.clone()
    t.name = "B"
    for r, ref in zip(t, target):
        r.seqid = ref.seqid
    model.add_chain(b)
    model.add_chain(t)
    pose.add_model(model)
    pose[0].transform_pos_and_adp(fit.transform)
    (folder / "designed-complex.pdb").write_text(pose.make_pdb_string())
    return dict(
        binder_length=len(b),
        target_rmsd_angstrom=fit.rmsd,
        binder_chain="A",
        target_chain="B",
    )


def mpnn_location():
    root = Path(os.environ.get("PROTEINMPNN_ROOT", Path(".studio/tools/ProteinMPNN")))
    for relative in (
        "protein_mpnn_run.py",
        "protein_mpnn_utils.py",
        "vanilla_model_weights/v_48_020.pt",
    ):
        if not (root / relative).is_file():
            raise ValueError(
                "ProteinMPNN is missing. Run ./run.sh setup from the checkout, then recheck installation. PROTEINMPNN_ROOT is only needed for a custom installation."
            )
    return root


def design_sequences(pdb, folder, count, seed, temperature=0.1, binder_chain="A"):
    root = mpnn_location()
    command = [
        sys.executable,
        str(root / "protein_mpnn_run.py"),
        "--pdb_path",
        str(pdb.resolve()),
        "--pdb_path_chains",
        binder_chain,
        "--num_seq_per_target",
        str(count),
        "--sampling_temp",
        str(temperature),
        "--model_name",
        "v_48_020",
        "--path_to_model_weights",
        str(root / "vanilla_model_weights"),
        "--seed",
        str(seed),
        "--omit_AAs",
        "CX",
        "--out_folder",
        str(folder.resolve()),
    ]
    identity = {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in [
            root / "protein_mpnn_run.py",
            root / "protein_mpnn_utils.py",
            root / "vanilla_model_weights/v_48_020.pt",
        ]
    }
    (folder / "tool-identity.json").write_text(json.dumps(identity, indent=2))
    # Bound local CPU use as well as elapsed execution time.
    env = dict(os.environ, OMP_NUM_THREADS="2", MKL_NUM_THREADS="2")
    result = subprocess.run(
        command, capture_output=True, text=True, timeout=300, env=env
    )
    (folder / "stdout.txt").write_text(result.stdout)
    (folder / "stderr.txt").write_text(result.stderr)
    if result.returncode:
        raise RuntimeError("ProteinMPNN failed. Inspect its saved stderr.")
    fasta = folder / "seqs" / (pdb.stem + ".fa")
    rows = []
    for block in fasta.read_text().split(">")[1:]:
        header, *lines = block.splitlines()
        seq = "".join(lines).strip()
        if "sample=" in header:
            rows.append(dict(sequence=seq, header=header))
    if len(rows) != count or any(
        not r["sequence"] or set(r["sequence"]) - set("ADEFGHIKLMNPQRSTVWY")
        for r in rows
    ):
        raise ValueError(
            "ProteinMPNN output count or amino-acid alphabet differs from the request."
        )
    return rows


def generation_body_assembly(pdb, settings, seed, spec):
    """RFdiffusion contigs describe every retained component, in declared order."""
    from .case_spec import verify_target

    verify_target(spec, pdb)
    contigs = []
    for component in spec["components"]:
        ids = component["source_residues"]
        if any(not r.isdigit() for r in ids) or [int(r) for r in ids] != list(
            range(int(ids[0]), int(ids[-1]) + 1)
        ):
            raise ValueError(
                "This RFdiffusion adapter needs contiguous integer component residues; prepare an explicit mapped construct first."
            )
        contigs.append(f"{component['chain']}{ids[0]}-{ids[-1]}")
    hotspots = settings.get("component_hotspots") or [
        dict(chain=settings["chain"], residue=r) for r in settings["hotspots"]
    ]
    valid = {(c["chain"], r) for c in spec["components"] for r in c["source_residues"]}
    if not hotspots or any((h["chain"], h["residue"]) not in valid for h in hotspots):
        raise ValueError("Generation hotspot does not map to the prepared components.")
    return dict(
        input_pdb=pdb,
        contigs="/".join(contigs)
        + f"/0 {settings['binder_min_length']}-{settings['binder_max_length']}",
        hotspot_res=[h["chain"] + h["residue"] for h in hotspots],
        diffusion_steps=50,
        random_seed=seed,
    )


def prepare_generated_assembly(output_pdb, target_pdb, folder, spec):
    """Extracted design_pose: split RFdiffusion's merged target by exact sequence order.

    A/B below are the provider's output convention, not biological target roles.
    Destination component names, sequence order and binder chain come from the case.
    """
    import gemmi
    import numpy as np
    from .case_spec import verify_target

    verify_target(spec, target_pdb)
    returned, target = (
        gemmi.read_pdb_string(output_pdb),
        gemmi.read_pdb_string(target_pdb),
    )
    if (
        len(returned) != 1
        or len(returned[0]) != 2
        or {c.name for c in returned[0]} != {"A", "B"}
    ):
        raise ValueError("Expected RFdiffusion binder A and merged target B.")
    binder, merged = returned[0]["A"], returned[0]["B"]
    expected = "".join(c["sequence"] for c in spec["components"])
    refs = [r for c in spec["components"] for r in target[0][c["chain"]]]
    residues = list(merged)
    if len(residues) != len(refs) or sequence(merged) != expected:
        raise ValueError(
            "Generated target sequence/order differs from the exact prepared assembly."
        )
    for chain in (binder, merged):
        if len(chain) < 3:
            raise ValueError("Too few generated residues.")
        for residue in chain:
            for name in ("N", "CA", "C", "O"):
                atom = residue.find_atom(name, "*")
                if (
                    not atom
                    or not np.isfinite([atom.pos.x, atom.pos.y, atom.pos.z]).all()
                ):
                    raise ValueError("Missing or invalid generated backbone atoms.")
    fit = gemmi.superpose_positions(
        [r.find_atom("CA", "*").pos for r in refs],
        [r.find_atom("CA", "*").pos for r in residues],
    )
    if not np.isfinite(fit.rmsd) or fit.rmsd > 0.5:
        raise ValueError(
            "Generated target deformation exceeds the original 0.5 Å quality limit."
        )
    pose, model, offset, mapping = gemmi.Structure(), gemmi.Model(1), 0, []
    for component in spec["components"]:
        chain = gemmi.Chain(component["chain"])
        for ref in target[0][component["chain"]]:
            residue = residues[offset].clone()
            residue.seqid = ref.seqid
            chain.add_residue(residue)
            mapping.append(
                dict(
                    source_chain="B",
                    source_residue=str(residues[offset].seqid),
                    target_chain=chain.name,
                    target_residue=str(ref.seqid),
                )
            )
            offset += 1
        model.add_chain(chain)
    chain = binder.clone()
    chain.name = spec["binder_chain"]
    model.add_chain(chain)
    pose.add_model(model)
    pose[0].transform_pos_and_adp(fit.transform)
    (folder / "designed-complex.pdb").write_text(pose.make_pdb_string())
    return dict(
        binder_length=len(binder),
        target_rmsd_angstrom=fit.rmsd,
        binder_chain=spec["binder_chain"],
        target_chains=[c["chain"] for c in spec["components"]],
        mapping=mapping,
    )


def prediction_body(target, binder):
    return dict(
        model="boltz-2.1",
        input=dict(
            entities=[
                dict(type="protein", chain_ids=["B"], value=target),
                dict(
                    type="protein", chain_ids=["A"], value=binder, msa={"type": "empty"}
                ),
            ],
            num_samples=1,
            binding=dict(type="protein_protein_binding", binder_chain_ids=["A"]),
        ),
    )


def contact_geometry(binder, predicted_target, source_target, hotspots, cutoff):
    """Nearest heavy-atom distance for each source-numbered target hotspot."""
    import numpy as np

    bxyz = np.array(
        [
            [a.pos.x, a.pos.y, a.pos.z]
            for r in binder
            for a in r
            if a.element.name not in ("H", "D")
        ]
    )
    if not len(bxyz):
        raise ValueError("Binder has no heavy-atom coordinates.")
    if len(predicted_target) != len(source_target):
        raise ValueError("Target residue mapping differs from saved input.")
    contacted, distances = [], {}
    for ref, residue in zip(source_target, predicted_target):
        xyz = np.array(
            [
                [a.pos.x, a.pos.y, a.pos.z]
                for a in residue
                if a.element.name not in ("H", "D")
            ]
        )
        if not len(xyz):
            continue
        distance = float(
            np.linalg.norm(xyz[:, None, :] - bxyz[None, :, :], axis=2).min()
        )
        identity = str(ref.seqid)
        if distance <= cutoff:
            contacted.append(identity)
        if identity in hotspots:
            distances[identity] = distance
    return dict(
        target_contact_residues=contacted,
        hotspot_hits=sorted(set(hotspots) & set(contacted)),
        hotspot_distances_angstrom=distances,
    )


def score_prediction(cif, designed_pdb, target_pdb, hotspots, policy, binder_sequence):
    import gemmi
    import numpy as np

    predicted = gemmi.read_structure(str(cif))
    designed = gemmi.read_structure(str(designed_pdb))
    target = gemmi.read_pdb_string(target_pdb)[0][0]
    # Designed coordinates use placeholder residues; identify prediction chains by declared IDs.
    pb = predicted[0]["A"]
    pt = predicted[0]["B"]
    if (
        sequence(pt) != sequence(target)
        or sequence(pb) != binder_sequence
        or len(pb) != len(designed[0]["A"])
    ):
        raise ValueError(
            "Prediction chain sequence or residue count differs from design."
        )
    ca = lambda c: [r.find_atom("CA", "*").pos for r in c]
    binder_fit = gemmi.superpose_positions(ca(designed[0]["A"]), ca(pb))
    fit = gemmi.superpose_positions(ca(target), ca(pt))
    predicted[0].transform_pos_and_adp(fit.transform)
    distances = [a.dist(b) for a, b in zip(ca(designed[0]["A"]), ca(pb))]
    pose_rmsd = float(np.sqrt(np.mean(np.square(distances))))
    contacts = contact_geometry(pb, pt, target, hotspots, policy["contact_angstrom"])
    return dict(
        binder_backbone_rmsd_angstrom=binder_fit.rmsd,
        target_aligned_pose_rmsd_angstrom=pose_rmsd,
        target_alignment_rmsd_angstrom=fit.rmsd,
        **contacts,
    )

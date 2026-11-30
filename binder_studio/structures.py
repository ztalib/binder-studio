"""Read saved predictions into a target-aligned, provenance-labelled C-alpha view."""

import hashlib


def candidate_view(runs, key, candidate_id, sample=1):
    import gemmi
    from .providers import sequence

    state = runs.get(key)
    candidate = next((c for c in state["candidates"] if c["id"] == candidate_id), None)
    if candidate is None or candidate["status"] != "predicted":
        raise ValueError("Select a completed prediction.")
    folder = runs.folder(key)
    spec = state.get("science_spec", {}).get("spec")
    if type(sample) is not int or not 1 <= sample <= (
        spec["complex"]["samples"] if spec else 1
    ):
        raise ValueError("Select a saved complex sample.")
    predicted_path = (
        folder / candidate_id / (f"sample-{sample}.cif" if spec else "predicted.cif")
    )
    designed_path = folder / candidate["backbone"] / "designed-complex.pdb"
    target_model = gemmi.read_structure(str(folder / "target.pdb"))[0]
    target_chains = (
        [target_model[c["chain"]] for c in spec["components"]]
        if spec
        else [target_model[0]]
    )
    predicted = gemmi.read_structure_string(predicted_path.read_text())
    binder_chain = spec["binder_chain"] if spec else "A"
    designed = gemmi.read_structure(str(designed_path))[0][binder_chain]
    pb = predicted[0][binder_chain]
    predicted_targets = (
        [predicted[0][c.name] for c in target_chains] if spec else [predicted[0]["B"]]
    )
    if (
        any(
            sequence(p) != sequence(t) for p, t in zip(predicted_targets, target_chains)
        )
        or sequence(pb) != candidate["sequence"]
    ):
        raise ValueError("Prediction sequence differs from its saved request.")
    if len(pb) != len(designed):
        raise ValueError("Prediction and comparison binder lengths differ.")
    ca = lambda chain: [r.find_atom("CA", "*").pos for r in chain]
    if any(
        not r.find_atom("CA", "*")
        for c in (*target_chains, *predicted_targets, pb, designed)
        for r in c
    ):
        raise ValueError("A C-alpha coordinate is missing.")
    fit = gemmi.superpose_positions(
        [p for c in target_chains for p in ca(c)],
        [p for c in predicted_targets for p in ca(c)],
    )
    predicted[0].transform_pos_and_adp(fit.transform)
    known = state.get("kind") == "reference_control"
    comparison = "Deposited reference binder" if known else "Designed backbone"
    hotspots = set(state["settings"]["hotspots"])
    contacts = set(candidate.get("measurements", {}).get("target_contact_residues", []))
    measurements, confidence = (
        candidate.get("measurements", {}),
        candidate.get("confidence", {}),
    )
    if spec:
        measured = next(
            s for s in candidate["complex"]["samples"] if s["sample"] == sample
        )
        if (
            measured["coordinate_sha256"]
            != hashlib.sha256(predicted_path.read_bytes()).hexdigest()
        ):
            raise ValueError("Saved coordinates differ from their assessment receipt.")
        measurements = dict(
            measured,
            hotspot_hits=[
                f"{s['chain']}:{s['residue']}"
                for s in measured["hotspot_distances"]
                if s["contact"]
            ],
        )
        confidence = measured["confidence"]
        hotspots = {
            f"{p['chain']}:{p['residue']}"
            for p in state["settings"].get("component_hotspots", [])
        } or {
            state["settings"]["chain"] + ":" + r for r in state["settings"]["hotspots"]
        }
        contacts = set(measurements["hotspot_hits"])

    def trace(chain, role, label, source=None):
        return dict(
            role=role,
            label=label,
            chain=chain.name,
            residues=[
                dict(
                    name=r.name,
                    residue=str(r.seqid),
                    source_residue=str(source[i].seqid)
                    if source is not None
                    else str(r.seqid),
                    xyz=[
                        r.find_atom("CA", "*").pos.x,
                        r.find_atom("CA", "*").pos.y,
                        r.find_atom("CA", "*").pos.z,
                    ],
                    hotspot=role == "target"
                    and ((source.name + ":" if spec else "") + str(source[i].seqid))
                    in hotspots,
                    contact=role == "target"
                    and ((source.name + ":" if spec else "") + str(source[i].seqid))
                    in contacts,
                )
                for i, r in enumerate(chain)
            ],
        )

    return dict(
        run_id=key,
        candidate_id=candidate_id,
        title=candidate.get("label", candidate_id),
        evidence_type=candidate.get("complex", {}).get(
            "evidence_type", state.get("evidence_type", "Actual Boltz prediction")
        ),
        comparison_label=comparison,
        alignment="Least-squares C-alpha alignment on the complete saved target construct",
        target_alignment_rmsd_angstrom=fit.rmsd,
        target_source_chain=state["settings"]["chain"],
        sample=sample,
        measurements=measurements,
        confidence=confidence,
        assessment=candidate.get("assessment"),
        traces=[
            *[
                trace(p, "target", "Predicted target · " + t.name, t)
                for p, t in zip(predicted_targets, target_chains)
            ],
            trace(pb, "binder", "Predicted binder"),
            trace(designed, "comparison", comparison),
        ],
        artifacts=dict(
            prediction=f"/api/scientific-file/{key}/{candidate_id}/{predicted_path.name}",
            comparison=f"/api/scientific-file/{key}/{candidate['backbone']}/designed-complex.pdb",
        ),
        coordinate_sha256=hashlib.sha256(predicted_path.read_bytes()).hexdigest(),
        interpretation="C-alpha traces, not atomistic surfaces. Magenta marks requested hotspots; rings mark saved heavy-atom contacts. Pose and confidence do not establish binding.",
    )

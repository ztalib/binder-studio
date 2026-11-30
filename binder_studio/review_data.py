"""Small factual round ledger shared by advice, UI and the manual notebook."""

from functools import lru_cache
import copy
import hashlib

STAGE_NAMES = {
    "backbones": "Backbones",
    "sequences": "Sequences",
    "folding": "Folding",
    "complex": "Binding prediction",
    "site": "Binding-site placement",
    "occlusion": "Occlusion",
    "selectivity": "Selectivity",
    "breadth": "Breadth",
    "af3": "AF3",
}


def stage_report(run, local_round):
    """Read-only presentation of saved decisions; missing legacy stages stay missing."""
    candidates = []
    for c in run["candidates"]:
        if c["round"] != local_round:
            continue
        saved = c.get("scientific_assessment")
        if saved:
            rows = copy.deepcopy(saved["stages"])
        else:
            rows = []
            for key in STAGE_NAMES:
                complete = (
                    key in ("backbones", "sequences")
                    or (
                        key == "folding"
                        and c.get("folding", {}).get("status") == "complete"
                    )
                    or (key in ("complex", "site") and c["status"] == "predicted")
                )
                rows.append(
                    dict(
                        stage=key,
                        role="optional" if key == "af3" else "legacy",
                        execution="complete" if complete else "not_run",
                        decision="eligible" if complete else "hold",
                        reason="Saved measurement; see the original round criteria."
                        if complete
                        else "Optional; separately enabled."
                        if key == "af3"
                        else "This stage was not recorded in this round.",
                        measurements={},
                    )
                )
        for row in rows:
            row["name"] = STAGE_NAMES[row["stage"]]
            row["label"] = (
                "Optional"
                if row["role"] == "optional"
                else "Not applicable"
                if row["role"] == "not_applicable"
                else "Rejected"
                if row["decision"] == "reject"
                else "Skipped"
                if row["execution"] == "skipped"
                else "Needs evidence"
                if row["execution"] == "error"
                or row["execution"] == "complete"
                and row["decision"] == "hold"
                else "Not run"
                if row["execution"] != "complete"
                else "Produced"
                if row["role"] == "produce"
                else "Meets rule"
                if row["role"] in ("gate", "input_gate")
                else "Measured"
            )
        candidates.append(
            dict(
                id=c["id"],
                backbone=c.get("backbone"),
                selection=copy.deepcopy(c.get("selection")),
                stages=rows,
                decision=saved["decision"] if saved else "legacy",
                reason=saved["reason"]
                if saved
                else c.get("assessment", "Waiting for results."),
                evidence_type=c.get(
                    "evidence_type",
                    run.get("evidence_type", "Saved prediction records"),
                ),
            )
        )
    counts = []
    for stage, name in STAGE_NAMES.items():
        rows = [s for c in candidates for s in c["stages"] if s["stage"] == stage]
        counts.append(
            dict(
                stage=stage,
                name=name,
                candidates=len(rows),
                measured=sum(s["execution"] == "complete" for s in rows),
                rejected=sum(s["decision"] == "reject" for s in rows),
                missing=sum(
                    (
                        s["execution"] not in ("complete", "skipped")
                        or s["execution"] == "complete"
                        and s["decision"] == "hold"
                    )
                    and s["role"] not in ("optional", "not_applicable")
                    for s in rows
                ),
                skipped=sum(s["execution"] == "skipped" for s in rows),
                not_applicable=sum(s["role"] == "not_applicable" for s in rows),
                optional=sum(s["role"] == "optional" for s in rows),
            )
        )
    return dict(
        run_id=run["id"],
        round=local_round,
        stages=counts,
        candidates=candidates,
        policy=copy.deepcopy(run.get("science_spec", {}).get("spec")),
        historical=not bool(run.get("science_spec")),
    )


def scientific_projection(value):
    """Keep all decisions/measurements while removing large coordinate identity arrays."""
    if isinstance(value, dict):
        return {
            k: scientific_projection(v)
            for k, v in value.items()
            if k
            not in (
                "aligned_coordinates",
                "residue_mapping",
                "token_order",
                "correspondence",
                "source_residues",
                "sequence",
                "prediction_id",
                "unassessed",
            )
        }
    if isinstance(value, list):
        return [scientific_projection(v) for v in value]
    return value


def round_summary(runs):
    rows = []
    for run in reversed(runs):
        if run.get("kind") == "reference_control":
            continue
        for local in range(1, run["round"] + 1):
            candidates = [c for c in run["candidates"] if c["round"] == local]
            jobs = [
                j
                for j in run["jobs"]
                if j.get("round") == local and j["kind"] == "generate"
            ]
            settings = run["settings"]
            rows.append(
                dict(
                    number=len(rows) + 1,
                    key=f"{run['id']}:{local}",
                    run_id=run["id"],
                    target=" + ".join(
                        f"{c['chain']}:{c['source_residues'][0]}–{c['source_residues'][-1]}"
                        for c in run["science_spec"]["spec"]["components"]
                    )
                    if run.get("science_spec")
                    else f"{settings['chain']}:{settings['first_residue']}–{settings['last_residue']}",
                    hotspots=settings["hotspots"],
                    seed=settings["seed"],
                    sampling_temperature=settings.get("sampling_temperature", 0.1),
                    backbone_attempts=len(jobs),
                    backbones_completed=sum(j["status"] == "completed" for j in jobs),
                    sequences_per_backbone=run["sequences_per_backbone"],
                    candidates=len(candidates),
                    predicted=sum(c["status"] == "predicted" for c in candidates),
                    folded=sum(
                        c.get("folding", {}).get("status") == "complete"
                        for c in candidates
                    ),
                    fold_samples=sum(
                        c.get("folding", {}).get("completed_samples", 0)
                        for c in candidates
                    ),
                    complex_samples=sum(
                        c.get("complex", {}).get(
                            "completed_samples", int(c["status"] == "predicted")
                        )
                        for c in candidates
                    ),
                    scientific=bool(run.get("science_spec")),
                    shortlisted=sum(
                        bool((c.get("selection") or {}).get("selected"))
                        for c in candidates
                    ),
                    rejected=sum(
                        c.get("scientific_assessment", {}).get("decision") == "reject"
                        for c in candidates
                    ),
                    held=sum(
                        c.get("scientific_assessment", {}).get("decision") == "hold"
                        for c in candidates
                    ),
                    passed=sum(
                        c.get("assessment") == "passes exploratory checks"
                        for c in candidates
                    ),
                    best_iptm=max(
                        (
                            v
                            for c in candidates
                            for v in (
                                [
                                    s["confidence"]["iptm"]
                                    for s in c["complex"]["samples"]
                                    if s.get("execution") == "complete"
                                ]
                                if "complex" in c
                                else [c.get("confidence", {}).get("iptm")]
                            )
                            if v is not None
                        ),
                        default=None,
                    ),
                    latest=False,
                )
            )
    if rows:
        rows[-1]["latest"] = True
    return rows


def model_evidence(value):
    """Omit receipt hashes from model prose, never from the stored evidence."""
    if isinstance(value, dict):
        return {
            k: model_evidence(v)
            for k, v in value.items()
            if not k.endswith("sha256") and k not in ("source_hashes", "fingerprint")
        }
    if isinstance(value, list):
        return [model_evidence(v) for v in value]
    return value


@lru_cache(maxsize=32)
def _coordinate_contacts(
    prediction_bytes, target_bytes, hotspots, binder_sequence, cutoff
):
    import gemmi
    from .providers import sequence, contact_geometry

    predicted = gemmi.make_structure_from_block(
        gemmi.cif.read_string(prediction_bytes.decode()).sole_block()
    )[0]
    target = gemmi.read_pdb_string(target_bytes.decode())[0][0]
    binder, predicted_target = predicted["A"], predicted["B"]
    if (
        sequence(predicted_target) != sequence(target)
        or sequence(binder) != binder_sequence
    ):
        raise ValueError("Prediction sequences differ from the saved inputs.")
    return dict(
        available=True,
        evidence_type="Calculated from saved prediction coordinates",
        prediction_sha256=hashlib.sha256(prediction_bytes).hexdigest(),
        target_sha256=hashlib.sha256(target_bytes).hexdigest(),
        **contact_geometry(binder, predicted_target, target, hotspots, cutoff),
    )


def candidate_inspections(live, runs):
    """Display-only coordinate measurements. Never rewrite a run or its grades."""
    result = {}
    for run in runs:
        if run.get("kind") == "reference_control":
            continue
        for candidate in run["candidates"]:
            if candidate["status"] != "predicted":
                continue
            key = run["id"] + ":" + candidate["id"]
            if run.get("science_spec"):
                result[key] = dict(
                    available=candidate.get("complex", {}).get("execution")
                    == "complete",
                    evidence_type="Calculated from every saved complex sample",
                    samples=copy.deepcopy(
                        next(
                            (
                                s["measurements"].get("samples", [])
                                for s in candidate.get("scientific_assessment", {}).get(
                                    "stages", []
                                )
                                if s["stage"] == "site"
                            ),
                            [],
                        )
                    ),
                )
                continue
            try:
                folder = live.folder(run["id"])
                result[key] = copy.deepcopy(
                    _coordinate_contacts(
                        (folder / candidate["id"] / "predicted.cif").read_bytes(),
                        (folder / "target.pdb").read_bytes(),
                        tuple(run["settings"]["hotspots"]),
                        candidate["sequence"],
                        run["policy"]["contact_angstrom"],
                    )
                )
            except (ImportError, OSError, ValueError, RuntimeError, KeyError) as exc:
                result[key] = dict(available=False, reason=str(exc))
    return result

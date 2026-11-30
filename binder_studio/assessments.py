"""One candidate-stage record for the UI, notebook, adviser and export.

Execution completeness, computational selection and scientific authority remain
separate. These records never rewrite a legacy candidate's saved assessment.
"""

import math
from .evidence import digest


def candidate_stages(spec, candidate):
    rows = []
    known = candidate.get("kind") == "known_reference"

    def add(stage, role, execution, decision, reason, values=None):
        rows.append(
            dict(
                stage=stage,
                role=role,
                execution=execution,
                decision=decision,
                reason=reason,
                measurements=values or {},
            )
        )

    add(
        "backbones",
        "reference" if known else "produce",
        "complete",
        "eligible",
        "Deposited reference coordinates retained; no backbone generation."
        if known
        else "Validated parent backbone retained.",
        dict(backbone=candidate["backbone"]),
    )
    add(
        "sequences",
        "reference" if known else "produce",
        "complete",
        "eligible",
        "Deposited reference sequence retained; no sequence design."
        if known
        else "Validated unique sequence retained.",
        dict(length=len(candidate["sequence"])),
    )
    fold = candidate.get("folding", {})
    worst = fold.get("worst_rmsd_angstrom")
    folded = (
        fold.get("status") == "complete"
        and type(worst) in (int, float)
        and math.isfinite(worst)
        and worst >= 0
    )
    screen = spec.get("fold_screen", {"role": "rank"})
    cutoff = screen.get("rmsd_max_angstrom")
    fold_rejected = (
        folded and screen["role"] == "gate" and fold["worst_rmsd_angstrom"] > cutoff
    )
    skipped = bool(candidate.get("downstream_skip_reason"))
    add(
        "folding",
        screen["role"],
        "complete" if folded else "not_run" if not fold else "error",
        "reject" if fold_rejected else "eligible" if folded else "hold",
        f"Worst binder-alone RMSD exceeds the case cutoff of {cutoff:g} Å."
        if fold_rejected
        else f"Every binder-alone sample meets the case cutoff of {cutoff:g} Å."
        if folded and screen["role"] == "gate"
        else "All samples measured; no folding pass/fail cutoff."
        if folded
        else "Complete the independent folding samples.",
        {
            k: fold[k]
            for k in ("completed_samples", "expected_samples", "worst_rmsd_angstrom")
            if k in fold
        }
        | ({"criteria": screen} if "fold_screen" in spec else {}),
    )
    complex_ = candidate.get("complex", {})
    complete = complex_.get("execution") == "complete"
    add(
        "complex",
        "input_gate",
        "skipped" if skipped else complex_.get("execution", "not_run"),
        "eligible" if complete else "hold",
        candidate["downstream_skip_reason"]
        if skipped
        else "Every complex sample has the exact requested components."
        if complete
        else "Complete or repair all complex samples.",
        {
            k: complex_[k]
            for k in ("completed_samples", "expected_samples")
            if k in complex_
        },
    )
    site = spec["site"]
    criteria = {
        k: site[k]
        for k in (
            "contact_angstrom",
            "minimum_hotspot_hits",
            "backbone_rmsd_max",
            "iptm_min",
            "aggregation",
        )
    }
    observed = []
    for sample in complex_.get("samples", []):
        if sample["execution"] == "complete":
            checks = []
            for value, cutoff, direction in [
                (
                    sample["binder_backbone_rmsd_angstrom"],
                    site["backbone_rmsd_max"],
                    "max",
                ),
                (sample["hotspot_hits"], site["minimum_hotspot_hits"], "min"),
                (sample["confidence"]["iptm"], site["iptm_min"], "min"),
            ]:
                if cutoff is not None:
                    checks.append(
                        None
                        if value is None
                        else value <= cutoff
                        if direction == "max"
                        else value >= cutoff
                    )
            observed.append(
                dict(
                    sample=sample["sample"],
                    meets_declared_criteria=None
                    if None in checks or not checks
                    else all(checks),
                    hotspot_hits=sample["hotspot_hits"],
                    hotspot_distances=sample["hotspot_distances"],
                    binder_backbone_rmsd_angstrom=sample[
                        "binder_backbone_rmsd_angstrom"
                    ],
                    iptm=sample["confidence"]["iptm"],
                )
            )
    meets = complete and all(s["meets_declared_criteria"] is True for s in observed)
    decision = (
        "hold"
        if not complete
        or site["role"] == "gate"
        and any(s["meets_declared_criteria"] is None for s in observed)
        else "eligible"
        if site["role"] == "diagnostic" or meets
        else "reject"
    )
    add(
        "site",
        site["role"],
        "skipped" if skipped else "complete" if complete else "not_run",
        decision,
        candidate["downstream_skip_reason"]
        if skipped
        else "Placement measurements only; no selection gate enabled."
        if complete and site["role"] == "diagnostic"
        else "Every sample meets the frozen site screen."
        if meets
        else "A required site-screen measurement is missing."
        if complete and decision == "hold"
        else "At least one sample misses the frozen site screen."
        if complete
        else "Complete complex samples to assess placement.",
        dict(policy_id=site["policy_id"], criteria=criteria, samples=observed),
    )
    if spec["occlusion"]["role"] == "not_applicable":
        add(
            "occlusion",
            "not_applicable",
            "not_run",
            "not_applicable",
            spec["occlusion"]["reason"],
        )
    else:
        occlusion = candidate.get("occlusion", {})
        add(
            "occlusion",
            "gate",
            occlusion.get("execution", "not_run"),
            occlusion.get("decision", "hold"),
            occlusion.get("reason", "Complete the required receptor comparisons."),
            {
                k: occlusion[k]
                for k in (
                    "expected_comparisons",
                    "valid_comparisons",
                    "passing_comparisons",
                )
                if k in occlusion
            },
        )
    panel = spec["panel"]
    for stage in ("selectivity", "breadth"):
        if panel["role"] == "not_applicable":
            add(stage, "not_applicable", "not_run", "not_applicable", panel["reason"])
        else:
            ranking = candidate.get("panel_ranking", {})
            measured = ranking.get("decision") == "ranked"
            add(
                stage,
                "rank",
                "complete" if measured else "not_run",
                "ranked" if measured else "hold",
                "Complete target-panel exploratory rank; not a measured binding result."
                if measured
                else ranking.get(
                    "reason", "Complete every declared candidate–target comparison."
                ),
                dict(
                    value=ranking.get(stage + "_angstrom"),
                    units="angstrom",
                    expected_targets=len(panel["targets"]),
                    completed_targets=len(candidate.get("screens", {})),
                ),
            )
    add(
        "af3",
        "optional",
        "not_run",
        "not_applicable",
        "Optional independent review; separately enabled.",
    )
    mandatory = [r for r in rows if r["role"] not in ("optional", "not_applicable")]
    if skipped:
        for row in mandatory:
            if row["stage"] in (
                "complex",
                "site",
                "occlusion",
                "selectivity",
                "breadth",
            ):
                row.update(
                    execution="skipped",
                    decision="hold",
                    reason=candidate["downstream_skip_reason"],
                )
    # A rejected candidate need not incur downstream screen costs; missing evidence
    # is not a new biological failure. Preserve each stage's separate status.
    rejected = any(r["decision"] == "reject" for r in mandatory)
    held = any(r["decision"] == "hold" for r in mandatory)
    authority = spec["selection"]["authority"]
    decision = (
        "reject" if rejected else "hold" if held or authority is None else "eligible"
    )
    reason = (
        next(r["reason"] for r in mandatory if r["decision"] == "reject")
        if rejected
        else next(r["reason"] for r in mandatory if r["decision"] == "hold")
        if held
        else "Selection policy requires an explicit scientific decision."
        if authority is None
        else "Complete computational evidence; selection is limited to the declared authority."
    )
    return dict(
        schema=1,
        policy_fingerprint=digest(spec),
        candidate_id=candidate["id"],
        stages=rows,
        decision=decision,
        reason=reason,
        authority=authority,
        experimental_binding="not measured",
        wetlab_ready=False,
    )


def summarize(candidates):
    """Same denominators on every surface, including unstarted/skipped candidates."""
    stages = {}
    for candidate in candidates:
        for row in candidate.get("scientific_assessment", {}).get("stages", []):
            count = stages.setdefault(
                row["stage"],
                dict(
                    candidates=0,
                    complete=0,
                    eligible=0,
                    rejected=0,
                    held=0,
                    ranked=0,
                    not_applicable=0,
                ),
            )
            count["candidates"] += 1
            count["complete"] += row["execution"] == "complete"
            key = {"reject": "rejected", "hold": "held"}.get(
                row["decision"], row["decision"]
            )
            count[key] += 1
    return stages

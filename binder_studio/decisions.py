"""Bounded evidence analysis → validated decision, shared by UI and notebook."""

from .environment import require_writable

import copy
import fcntl
import json
import time
from pathlib import Path

from .analysis import CHECKS, context_record, run_checks
from .evidence import digest
from .review import save


FOLLOWUP_CHOICES = (
    "Repeat with a new seed",
    "Change the hotspot patch",
    "Change sequence temperature",
    "Change binder length",
    "Increase backbones within the batch limit",
    "Increase sequences within the batch limit",
    "Prepare an optional AF3 panel",
    "Prepare a control experiment",
    "Review for a wet-lab package",
    "Keep the computational shortlist",
)


def schema():
    from .agents import SCHEMA

    value = copy.deepcopy(SCHEMA)
    p = value["properties"]
    p["action"]["enum"] = [
        "analyze",
        "run_design",
        "manual_af3",
        "prepare_wetlab",
        "blocked",
    ]
    p.update(
        sampling_temperature={"type": "number"},
        checks={"type": "array", "items": {"type": "string", "enum": list(CHECKS)}},
        members={"type": "array", "items": {"type": "string"}},
        seeds={"type": "array", "items": {"type": "integer"}},
        blocker={"type": "string"},
        decision_test={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "measurement": {"type": "string"},
                **{
                    k: {"type": "string", "enum": ["", *FOLLOWUP_CHOICES]}
                    for k in ("if_supported", "otherwise")
                },
            },
            "required": ["measurement", "if_supported", "otherwise"],
        },
    )
    for field in ("backbones", "sequences"):
        p[field].update(minimum=0, maximum=2)
    value["required"] = list(p)
    return value


def members(agent, key):
    return {
        r["id"] + ":" + c["id"]: (r, c)
        for r in agent.live.list(key)
        for c in r["candidates"]
        if c["status"] == "predicted"
    }


def availability(agent, key):
    """Cheap eligibility facts for alternative choices; no model or provider call."""
    runs = agent.live.list(key)
    completed = members(agent, key)
    qualifying = [
        (r, c)
        for r in runs
        if r.get("kind") != "reference_control"
        for c in r["candidates"]
        if c.get("assessment") == "passes exploratory checks"
    ]
    criteria = agent.store.get(key)["case"].get("metadata", {}).get("wetlab_criteria")
    wetlab = (
        "No new design has passed its selection checks."
        if not qualifying
        else "Define this case’s wet-lab selection criteria first."
        if not criteria
        else "Matched AF3 shortlist acceptance is still required."
        if criteria.get("af3_required", True)
        else ""
    )
    return {
        "run_design": "",
        "manual_af3": ""
        if completed
        else "Complete a candidate or control prediction first.",
        "prepare_wetlab": wetlab,
    }


def validate(agent, key, answer):
    if set(answer) != set(schema()["required"]):
        raise ValueError("Supply every decision field.")
    if not answer["summary"].strip() or len(answer["summary"].split()) > 45:
        raise ValueError("Use one action sentence, at most 45 words.")
    if len(answer["rationale"].split()) > 160:
        raise ValueError("Keep the rationale within 160 words.")
    if answer["action"] == "blocked":
        if not answer["blocker"].strip():
            raise ValueError("Name the precise dependency and how to resolve it.")
        return {}
    test = answer["decision_test"]
    if (
        not isinstance(test, dict)
        or set(test) != {"measurement", "if_supported", "otherwise"}
        or any(
            not isinstance(v, str) or not v.strip() or len(v.split()) > 45
            for v in test.values()
        )
    ):
        raise ValueError(
            "Specify the measurement, next action if supported, and otherwise; each in 1–45 words."
        )
    if any(test[k] not in FOLLOWUP_CHOICES for k in ("if_supported", "otherwise")):
        raise ValueError(
            "Choose supported follow-up directions; exact future panels require a fresh review."
        )
    if answer["action"] == "run_design":
        if answer["blocker"]:
            raise ValueError(
                "Resolve the stated blocker before offering an executable panel."
            )
        return {"settings": agent.settings(key, answer)}
    if answer["action"] not in ("manual_af3", "prepare_wetlab"):
        raise ValueError(
            "Finish with a design panel, AF3 panel, wet-lab package or blocker."
        )
    available = members(agent, key)
    if (
        not answer["members"]
        or len(set(answer["members"])) != len(answer["members"])
        or not set(answer["members"]) <= set(available)
    ):
        raise ValueError(
            "Choose unique completed candidate/control IDs from panel_members."
        )
    selected = [available[m] for m in answer["members"]]
    panel = dict(
        kind=answer["action"],
        members=[],
        rationale=answer["rationale"],
        provider_submissions=0,
        status="Prepared only",
    )
    pair_inputs = {}
    for identity, (r, c) in zip(answer["members"], selected):
        from .providers import target_sequence

        target = target_sequence(
            (agent.live.folder(r["id"]) / "target.pdb").read_text()
        )
        pair_key = digest(dict(target=target, binder=c["sequence"]))
        if pair_key in pair_inputs:
            pair_inputs[pair_key]["source_member_ids"].append(identity)
            continue
        member = dict(
            id=identity,
            source_member_ids=[identity],
            input_fingerprint=pair_key,
            label=c.get("label", (r.get("protocol") or {}).get("title", c["id"])),
            kind=r.get("kind", "design"),
            target_sequence=target,
            binder_sequence=c["sequence"],
            measurements=c.get("measurements"),
            assessment=c.get("assessment"),
        )
        panel["members"].append(member)
        pair_inputs[pair_key] = member
    if answer["action"] == "manual_af3":
        seeds = answer["seeds"]
        if (
            not 1 <= len(seeds) <= 3
            or len(set(seeds)) != len(seeds)
            or any(type(s) is not int or not 0 <= s < 2**31 for s in seeds)
        ):
            raise ValueError("AF3 needs one to three unique explicit seeds.")
        if len(panel["members"]) * len(seeds) > 12:
            raise ValueError("The manual AF3 panel supports at most 12 predictions.")
        panel.update(
            seeds=seeds,
            predictions=len(panel["members"]) * len(seeds),
            diffusion_samples=1,
            target_msa="automatic",
            binder_msa="empty",
            templates=[],
            session="One shared warm session; fresh pricing and joint launch authorization required.",
        )
    else:
        criteria = (
            agent.store.get(key)["case"].get("metadata", {}).get("wetlab_criteria")
        )
        if not criteria:
            raise ValueError(
                "Wet-lab selection criteria have not been configured for this case."
            )
        if any(
            r.get("kind") == "reference_control"
            or c.get("assessment") != "passes exploratory checks"
            for r, c in selected
        ):
            raise ValueError(
                "Wet-lab candidates must be new designs that pass their frozen checks."
            )
        if (
            len(panel["members"]) < criteria["minimum_candidates"]
            or len({r["id"] + c["backbone"] for r, c in selected})
            < criteria["minimum_backbones"]
        ):
            raise ValueError(
                "The shortlist is smaller than the case's candidate/backbone requirements."
            )
        if criteria.get("af3_required", True):
            raise ValueError(
                "Matched multi-seed AF3 shortlist acceptance is not yet available; review that evidence before wet-lab preparation."
            )
        panel.update(
            criteria=criteria,
            interpretation="Prepared for experimental testing; binding is not established.",
        )
    panel["fingerprint"] = digest(panel)
    return {"panel": panel}


def scientific_tables(value):
    """Label repeated record fields once; retain every scalar and sample."""
    if isinstance(value, dict):
        return {k: scientific_tables(v) for k, v in value.items()}
    if isinstance(value, list):
        if len(value) > 1 and all(isinstance(v, dict) for v in value):
            columns = list(dict.fromkeys(k for row in value for k in row))
            return dict(
                columns=columns,
                rows=[[scientific_tables(v.get(k)) for k in columns] for v in value],
            )
        return [scientific_tables(v) for v in value]
    return value


def scientific_review_projection(context):
    """One controlling measurement record per candidate; full receipts stay saved."""
    if not any(r.get("science_spec") for r in context["runs"]):
        return context
    original_stages = {
        (r["id"], c["id"]): copy.deepcopy(c.get("scientific_assessment"))
        for r in context["runs"]
        for c in r["candidates"]
    }

    def discussion_numbers(value):
        if type(value) is float:
            return round(value, 4)
        if isinstance(value, dict):
            return {k: discussion_numbers(v) for k, v in value.items()}
        if isinstance(value, list):
            return [discussion_numbers(v) for v in value]
        return value

    for run in context["runs"]:
        spec = (run.get("science_spec") or {}).get("spec")
        for c in run["candidates"]:
            if not spec:
                # Historical/control summaries need their scores, not a full
                # residue contact inventory or repeated alignment correspondence.
                if isinstance(c.get("measurements"), dict):
                    c["measurements"] = {
                        k: v
                        for k, v in c["measurements"].items()
                        if k
                        in (
                            "dockq",
                            "reference_pose_similarity_dockq",
                            "binder_backbone_rmsd_angstrom",
                            "target_aligned_pose_rmsd_angstrom",
                            "target_alignment_rmsd_angstrom",
                            "hotspot_hits",
                            "hotspot_distances_angstrom",
                            "contact_count",
                        )
                    }
                if isinstance(c.get("confidence"), dict):
                    c["confidence"] = {
                        k: v
                        for k, v in c["confidence"].items()
                        if k in ("iptm", "ptm", "complex_plddt")
                    }
                continue
            for field in list(c):
                if field not in (
                    "id",
                    "backbone",
                    "round",
                    "status",
                    "folding",
                    "complex",
                    "scientific_assessment",
                    "occlusion",
                    "screens",
                    "panel_ranking",
                    "selection",
                    "reference_comparisons",
                    "evidence_type",
                ):
                    c.pop(field)
            fold = c.get("folding")
            if fold:
                c["folding"] = {
                    k: v
                    for k, v in fold.items()
                    if k
                    in (
                        "status",
                        "reason",
                        "expected_samples",
                        "completed_samples",
                        "worst_rmsd_angstrom",
                        "evidence_type",
                        "model_version",
                        "samples",
                    )
                }
                c["folding"]["samples"] = [
                    {
                        k: v
                        for k, v in row.items()
                        if k
                        in (
                            "sample",
                            "status",
                            "reason",
                            "ca_rmsd_angstrom",
                            "ptm",
                            "complex_plddt",
                        )
                    }
                    for row in fold.get("samples", [])
                ]
            complex_ = c.get("complex")
            if complex_:
                c["complex"] = {
                    k: v
                    for k, v in complex_.items()
                    if k
                    in (
                        "execution",
                        "evidence_type",
                        "expected_samples",
                        "completed_samples",
                        "model_version",
                        "samples",
                    )
                }
                c["complex"]["samples"] = [
                    {
                        k: v
                        for k, v in row.items()
                        if k
                        in (
                            "sample",
                            "execution",
                            "confidence",
                            "binder_backbone_rmsd_angstrom",
                            "target_alignment_rmsd_angstrom",
                            "target_aligned_pose_rmsd_angstrom",
                            "hotspot_distances",
                            "hotspot_hits",
                        )
                        or k == "reason"
                        and row["execution"] != "complete"
                    }
                    for row in complex_.get("samples", [])
                ]
                for row in c["complex"]["samples"]:
                    if "confidence" in row:
                        row["confidence"] = {
                            k: v
                            for k, v in row["confidence"].items()
                            if k in ("iptm", "ptm", "complex_plddt")
                        }
                    distances = row.get("hotspot_distances", [])
                    columns = [v["chain"] + ":" + v["residue"] for v in distances]
                    if columns and columns == run.setdefault(
                        "hotspot_columns", columns
                    ):
                        row["hotspot_distances_angstrom"] = [
                            v["distance_angstrom"] for v in distances
                        ]
                        row["hotspot_contacts"] = [v["contact"] for v in distances]
                        row.pop("hotspot_distances")
            assessment = c.get("scientific_assessment")
            if assessment:
                c["scientific_assessment"] = {
                    k: v
                    for k, v in assessment.items()
                    if k
                    in ("decision", "reason", "authority", "wetlab_ready", "stages")
                }
                stages = []
                for row in assessment["stages"]:
                    stage = {
                        k: row[k]
                        for k in ("stage", "role", "execution", "decision", "reason")
                    }
                    if row["stage"] == "site":
                        stage["sample_criteria"] = [
                            dict(
                                sample=v["sample"],
                                meets_declared_criteria=v["meets_declared_criteria"],
                            )
                            for v in row["measurements"].get("samples", [])
                        ]
                    stages.append(stage)
                c["scientific_assessment"]["stages"] = stages
        # Explain each identical stage reason once for the run. Different failure
        # reasons stay on their candidate row.
        if spec:
            run["stage_reason_defaults"] = {}
            reasons = {
                c["scientific_assessment"]["reason"]
                for c in run["candidates"]
                if c.get("scientific_assessment")
            }
            if len(reasons) == 1:
                run["candidate_reason_default"] = reasons.pop()
                for c in run["candidates"]:
                    if c.get("scientific_assessment"):
                        c["scientific_assessment"].pop("reason", None)
            for stage in {
                s["stage"]
                for c in run["candidates"]
                for s in c.get("scientific_assessment", {}).get("stages", [])
            }:
                rows = [
                    s
                    for c in run["candidates"]
                    for s in c.get("scientific_assessment", {}).get("stages", [])
                    if s["stage"] == stage
                ]
                if len(rows) > 1 and len({r["reason"] for r in rows}) == 1:
                    run["stage_reason_defaults"][stage] = rows[0]["reason"]
                    for row in rows:
                        row.pop("reason")
    for row in (context.get("analysis") or {}).get("checks", {}).get("geometry", []):
        if row.get("scientific_stages"):
            candidate = next(
                (
                    c
                    for r in context["runs"]
                    if r["id"] == row["run_id"]
                    for c in r["candidates"]
                    if c["id"] == row["candidate_id"]
                ),
                None,
            )
            if candidate and row["scientific_stages"] == original_stages.get(
                (row["run_id"], row["candidate_id"])
            ):
                row.pop("scientific_stages")
                row["stage_source"] = row["run_id"] + ":" + row["candidate_id"]
    for run in context["runs"]:
        for candidate in run["candidates"]:
            for field in (
                "folding",
                "complex",
                "occlusion",
                "screens",
                "panel_ranking",
                "measurements",
                "confidence",
                "binding_metrics",
                "reference_comparisons",
            ):
                if field in candidate:
                    candidate[field] = discussion_numbers(candidate[field])
    checks = (context.get("analysis") or {}).get("checks", {})
    checks["inputs"] = [
        dict(
            run_id=row["run_id"],
            checked_predictions=len(row.get("prediction_inputs", [])),
            all_requested_sequences_match=all(
                chain.get("matches_saved") is True
                for p in row.get("prediction_inputs", [])
                for chain in p["chains"]
            )
            if row.get("prediction_inputs")
            else None,
            mismatches=[
                p
                for p in row.get("prediction_inputs", [])
                if any(chain.get("matches_saved") is not True for chain in p["chains"])
            ],
        )
        for row in checks.get("inputs", [])
    ]
    for key, evidence in list(context.get("evidence", {}).items()):
        context["evidence"][key] = {
            k: v
            for k, v in evidence.items()
            if k
            in (
                "kind",
                "source",
                "summary",
                "measurements",
                "target_chain",
                "reference_chain",
                "cutoff_angstrom",
            )
        }
        if evidence.get("patch"):
            context["evidence"][key]["mapped_hotspots"] = [
                p["chain"] + ":" + p["residue"] for p in evidence["patch"]
            ]
    if "case" in context:
        context["case"] = {k: v for k, v in context["case"].items() if k == "title"}
    context.pop(
        "metric_definitions", None
    )  # Defined by the scientific field labels and decision prompt.
    for row in context.get("round_history", []):
        for field in (
            "target",
            "best_iptm",
        ):
            row.pop(
                field, None
            )  # Exact settings/scores already on their run/candidates.
    for run in context["runs"]:
        if not run.get("science_spec"):
            run.pop("reason", None)
            run.pop("detail", None)
        if run.get("protocol"):
            run["protocol"] = {
                k: v
                for k, v in run["protocol"].items()
                if k
                in (
                    "kind",
                    "title",
                    "seeds",
                    "model",
                    "target_msa",
                    "binder_msa",
                    "templates",
                    "median_dockq_min",
                )
            }
    context["panel_members"] = (
        "Predicted candidates are addressed as run.id:candidate.id."
    )
    if checks.get("geometry"):
        sources = [
            row["stage_source"] for row in checks["geometry"] if row.get("stage_source")
        ]
        if sources:
            checks["scientific_stage_sources"] = sources
            checks["geometry"] = [
                row for row in checks["geometry"] if not row.get("stage_source")
            ]
    for record in context.get("af3", []):
        result = record.get("result") or {}
        if isinstance(result.get("measurements"), dict):
            result["measurements"].pop("target_contact_residues", None)
            result["measurements"] = discussion_numbers(result["measurements"])
        if isinstance(record.get("closed"), dict):
            record["closed"].pop("operations_finished_basis", None)

    # Historical scientific rounds keep selection evidence, rather than being
    # downgraded to legacy complex-only records. Detailed samples remain saved;
    # the current batch and all known controls retain every sample below.
    newest_design = next(
        (r["id"] for r in context["runs"] if r.get("kind") != "reference_control"), None
    )
    for run in context["runs"]:
        if (
            not run.get("science_spec")
            or run.get("kind") == "reference_control"
            or run["id"] == newest_design
        ):
            continue
        run["detail"] = (
            "Historical scientific summary; exact samples in saved run/candidate records."
        )
        for c in run["candidates"]:
            fold = c.get("folding") or {}
            complex_ = c.get("complex") or {}
            samples = complex_.get("samples", [])

            def bounds(values):
                numbers = [v for v in values if type(v) in (int, float)]
                return [min(numbers), max(numbers)] if numbers else None

            c["folding"] = {
                k: fold[k]
                for k in (
                    "status",
                    "expected_samples",
                    "completed_samples",
                    "worst_rmsd_angstrom",
                )
                if k in fold
            }
            c["complex"] = {
                k: complex_[k]
                for k in ("execution", "expected_samples", "completed_samples")
                if k in complex_
            }
            c["complex"]["sample_ranges"] = {
                "iptm": bounds(
                    [(v.get("confidence") or {}).get("iptm") for v in samples]
                ),
                **{
                    field: bounds([v.get(field) for v in samples])
                    for field in (
                        "binder_backbone_rmsd_angstrom",
                        "target_aligned_pose_rmsd_angstrom",
                        "hotspot_hits",
                    )
                },
                "chosen_hotspot_distance_range_angstrom": bounds(
                    [
                        distance
                        for v in samples
                        for distance in v.get("hotspot_distances_angstrom", [])
                    ]
                ),
            }
            if c.get("scientific_assessment"):
                for stage in c["scientific_assessment"]["stages"]:
                    stage.pop("sample_criteria", None)
        # All reasons/decisions are retained above; repeated empty bookkeeping
        # and derived arrays are not additional historical measurements.
    for run in context["runs"]:
        candidates = run["candidates"]
        if len(candidates) < 2 or not all(
            c.get("scientific_assessment") for c in candidates
        ):
            continue
        defaults = []
        for stage in candidates[0]["scientific_assessment"]["stages"]:
            if all(stage in c["scientific_assessment"]["stages"] for c in candidates):
                defaults.append(stage)
        if defaults:
            run["stage_defaults"] = defaults
            for c in candidates:
                c["scientific_assessment"]["stages"] = [
                    s for s in c["scientific_assessment"]["stages"] if s not in defaults
                ]
    # Same case/protocol across a design and its matched control is an exact
    # equality, not an inference from matching model names.
    specifications = []
    for run in context["runs"]:
        snapshot = run.get("science_spec")
        if not snapshot:
            continue
        source = next(
            (r for r in specifications if r["science_spec"] == snapshot), None
        )
        if source:
            run["science_spec"] = {"same_as_run": source["id"]}
        else:
            specifications.append(run)
    historical = [
        c
        for r in context["runs"]
        for c in r["candidates"]
        if (c.get("complex") or {}).get("sample_ranges")
    ]
    if historical:
        context["historical_complex_range_columns"] = list(
            historical[0]["complex"]["sample_ranges"]
        )
        for c in historical:
            ranges = c["complex"]["sample_ranges"]
            c["complex"]["sample_ranges"] = [
                ranges.get(k) for k in context["historical_complex_range_columns"]
            ]
    context["scientific_table_format"] = (
        "Tables follow columns. Sample arrays follow context folding_samples_columns, complex_samples_columns or scientific_assessment_stages_columns; hotspot arrays follow run.hotspot_columns. Historical complex sample_ranges follows historical_complex_range_columns; each [min,max] includes measured samples only, null means unmeasured. Stage rows/reasons omitted on candidates use run.stage_defaults/stage_reason_defaults; candidate reason uses candidate_reason_default. Measurements rounded to 4 decimals; exact saved decisions and thresholds unchanged. Full samples/provenance remain saved."
    )
    for field in (
        "policy",
        "stage_defaults",
        "stage_reason_defaults",
        "candidate_reason_default",
    ):
        originals = []
        for run in context["runs"]:
            value = run.get(field)
            if not value:
                continue
            source = next((r for r in originals if r[field] == value), None)
            if source:
                run[field] = {"same_as_run": source["id"]}
            else:
                originals.append(run)
    # Repeated sample/stage column labels otherwise consume more prompt bytes
    # than the measurements. These named tables are only an adviser view.
    for field, name in (
        ("folding", "samples"),
        ("complex", "samples"),
        ("scientific_assessment", "stages"),
    ):
        holders = [
            c[field]
            for r in context["runs"]
            for c in r["candidates"]
            if isinstance(c.get(field), dict) and name in c[field]
        ]
        columns = list(
            dict.fromkeys(k for h in holders for row in h[name] for k in row)
        )
        if columns:
            context[field + "_" + name + "_columns"] = columns
            for holder in holders:
                holder[name] = [[row.get(k) for k in columns] for row in holder[name]]
    context["scientific_table_format"] += (
        " folding.samples, complex.samples and scientific_assessment.stages use the corresponding context *_columns. Any same_as_run field points to the identical named field on that run, including frozen case criteria and authority."
    )
    return context


def supplied_evidence_ids(context, report):
    """Validate citations against supplied evidence, including labelled table rows."""
    ids = set(context["evidence"]) | {report["id"]}
    ids.update(
        k
        for k in ("design_measurement_summary", "round_history", "next_round_policy")
        if k in context
    )
    for name in ("runs", "af3"):
        records = context.get(name, [])
        if isinstance(records, dict):
            column = records["columns"].index("id")
            ids.update(row[column] for row in records["rows"])
        else:
            ids.update(row["id"] for row in records)
    return ids


def model_context(agent, key):
    """Remove duplicated evidence, not measurements, from the bounded model input."""
    context = agent.context(key)
    from .review_data import round_summary, model_evidence

    runs = agent.live.list(key)
    context["round_history"] = round_summary(runs)
    designs = [r for r in runs if r.get("kind") != "reference_control"]
    if designs:
        latest_design = designs[0]

        def extent(values):
            values = [v for v in values if v is not None]
            return [round(min(values), 3), round(max(values), 3)] if values else None

        context["design_measurement_summary"] = dict(
            design_rounds=len(context["round_history"]),
            latest_run=latest_design["id"],
            columns=[
                "candidate",
                "worst_independent_fold_A",
                "complex_shape_A_range",
                "hotspot_hits_range",
            ],
            rows=[
                [
                    c["id"],
                    round(c["folding"]["worst_rmsd_angstrom"], 3)
                    if (c.get("folding") or {}).get("worst_rmsd_angstrom") is not None
                    else None,
                    extent(
                        x.get("binder_backbone_rmsd_angstrom")
                        for x in (c.get("complex") or {}).get("samples", [])
                    ),
                    extent(
                        x.get("hotspot_hits")
                        for x in (c.get("complex") or {}).get("samples", [])
                    ),
                ]
                for c in latest_design["candidates"]
            ],
        )
    if (
        designs
        and context.get("next_round_policy")
        and latest_design.get("science_spec")
    ):
        from .assessments import candidate_stages

        comparison_spec = copy.deepcopy(latest_design["science_spec"]["spec"])
        comparison_spec.update(
            {
                k: v
                for k, v in context["next_round_policy"].items()
                if k in ("version", "fold_screen", "site", "selection")
            }
        )
        summary = context["design_measurement_summary"]
        summary["columns"].append("prospective_comparison_only_NOT_saved_grade")
        for row, candidate in zip(summary["rows"], latest_design["candidates"]):
            row.append(candidate_stages(comparison_spec, candidate)["decision"])
    actual = {r["id"]: r for r in runs}
    # Keep calibration controls even after many design rounds. Older designs keep
    # their settings and selection metrics; only the latest two need full detail.
    detailed = {r["id"] for r in runs if r.get("kind") != "reference_control"}
    detailed = set(
        [r["id"] for r in runs if r["id"] in detailed][
            : (1 if runs and runs[0].get("science_spec") else 2)
        ]
    )
    fields = list(context["runs"][0]) if context["runs"] else []
    if "parent_run_id" not in fields:
        fields.append("parent_run_id")
    context["runs"] = [{k: copy.deepcopy(r.get(k)) for k in fields} for r in runs]
    for run in context["runs"]:
        run["kind"] = run.get("kind") or "design"
    for run in context["runs"]:
        if (
            run["kind"] != "reference_control"
            and run["id"] not in detailed
            and not run.get("science_spec")
        ):
            run["detail"] = (
                "Historical summary; full candidate and coordinate receipts remain saved."
            )
            run["candidates"] = [
                {
                    k: c.get(k)
                    for k in (
                        "id",
                        "round",
                        "backbone",
                        "status",
                        "assessment",
                        "measurements",
                        "confidence",
                    )
                }
                for c in run["candidates"]
            ]
            for c in run["candidates"]:
                c["confidence"] = {"iptm": (c["confidence"] or {}).get("iptm")}
                c["measurements"] = {
                    k: v
                    for k, v in (c["measurements"] or {}).items()
                    if k
                    in (
                        "binder_backbone_rmsd_angstrom",
                        "target_aligned_pose_rmsd_angstrom",
                        "hotspot_hits",
                    )
                }
        else:
            for c in run["candidates"]:
                for field in ("sequence", "prediction_id", "unassessed"):
                    c.pop(field, None)
    context["history_scope"] = (
        "All executed settings, scientific stage decisions and sample scores are retained. Older coordinate/contact inventories stay in saved receipts."
    )
    for run in context["runs"]:
        for candidate in run["candidates"]:
            original = next(
                c for c in actual[run["id"]]["candidates"] if c["id"] == candidate["id"]
            )
            if original.get("binding_metrics"):
                candidate["binding_metrics"] = original["binding_metrics"]
    context["metric_definitions"]["binding_confidence"] = (
        "Hosted Boltz prediction of binding occurrence, not measured affinity/Kd. Not part of this campaign's frozen grading. Compare controls before interpreting."
    )
    context.pop("preparations", None)  # Current target/settings already live in runs.
    report = context.get("analysis")
    if report:
        for row in report["checks"].get("geometry", []):
            row.pop(
                "prediction", None
            )  # Same run/candidate measurements appear in runs.
        if "controls" in report["checks"]:
            controls = report["checks"]["controls"]
            controls["boltz"] = [row["id"] for row in controls["boltz"]]
            controls["measurements"] = "See matching runs and current AF3 evidence."
    context["panel_members"] = {
        k: {"kind": r.get("kind", "design"), "label": c.get("label", c["id"])}
        for k, (r, c) in members(agent, key).items()
    }
    from .review_data import scientific_projection

    context = model_evidence(scientific_projection(context))
    context = scientific_review_projection(context)
    # Use labelled tables: repeated JSON field names were larger than the data.
    candidates = [c for r in context["runs"] for c in r["candidates"]]
    for field in ("confidence", "measurements", "binding_metrics"):
        columns = list(
            dict.fromkeys(k for c in candidates for k in (c.get(field) or {}))
        )
        context[field + "_columns"] = columns
        for candidate in candidates:
            if isinstance(candidate.get(field), dict):
                candidate[field] = [candidate[field].get(k) for k in columns]
    columns = list(dict.fromkeys(k for c in candidates for k in c))
    context["candidate_columns"] = columns
    for run in context["runs"]:
        run["candidates"] = [[c.get(k) for k in columns] for c in run["candidates"]]
    for inputs in (context.get("analysis") or {}).get("checks", {}).get("inputs", []):
        groups = {}
        for prediction in inputs.pop("prediction_inputs", []):
            identity = prediction.pop("candidate_id")
            fingerprint = digest(prediction)
            groups.setdefault(fingerprint, dict(candidate_ids=[], **prediction))[
                "candidate_ids"
            ].append(identity)
        inputs["prediction_input_groups"] = list(groups.values())
    return (
        scientific_tables(context) if "scientific_table_format" in context else context
    )


def recommend(agent, key, request_id, preferred="auto", phase="review"):
    """At most three proposal/analysis passes and one audit. Never run a design job."""
    require_writable(agent.root.parent)
    from . import agents as implementation

    if phase not in ("discovery", "review"):
        raise ValueError("Choose discovery or results review.")
    if phase == "discovery" and preferred != "run_design":
        raise ValueError("Discovery prepares a design panel.")
    if preferred not in ("auto", "run_design", "manual_af3", "prepare_wetlab"):
        raise ValueError("Choose one of the three decision types.")
    if len(request_id) != 32 or any(c not in "0123456789abcdef" for c in request_id):
        raise ValueError("Supply a unique request ID.")
    path = agent.path(key)
    with open(path.with_suffix(".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = agent.get(key)
        old = next((m for m in state["messages"] if m["id"] == request_id), None)
        if old:
            if old.get("preferred") != preferred or old.get("phase", "review") != phase:
                raise ValueError("Request ID already belongs to another decision.")
            return state
        entry = dict(
            id=request_id,
            mode="decision",
            preferred=preferred,
            phase=phase,
            user="Analyze results and recommend " + preferred,
            time=time.time(),
            status="analyzing",
            steps=[],
            source="Configured analysis agent",
        )
        state["messages"].append(entry)
        save(path, state)
        try:
            # This operation runs even when model access is unavailable.
            report = run_checks(agent, key, list(CHECKS))
            entry["analysis_id"] = report["id"]
            entry["steps"].append(
                dict(
                    kind="local_analysis",
                    evidence_id=report["id"],
                    checks=list(report["checks"]),
                )
            )
            save(path, state)
            import os

            if not os.environ.get("OPENAI_API_KEY"):
                raise ValueError(
                    "Saved-data analysis complete. Configure the AI connection to finish the recommendation."
                )
            profile = agent.config()
            if "profile" not in state:
                runs = agent.live.list(key)
                prior = runs[0]["remote_requests"] if runs else 0
                state.update(
                    profile=profile,
                    deadline=time.time() + profile["seconds"],
                    started_at=time.time(),
                    reserved_usd=0.0,
                    model_requests=0,
                    compute_start_requests=prior,
                    compute_request_limit=prior
                    + profile["additional_compute_requests"],
                )
            p = state["profile"]
            limits = agent.review_limits(key)
            if not limits["available"]:
                raise ValueError("AI review limits: " + " ".join(limits["reasons"]))
            review_deadline = min(state["deadline"], time.time() + 300)
            context = model_context(agent, key)
            instructions = Path(__file__).with_name("decision_prompt.md").read_text()
            if phase == "discovery":
                context = {
                    k: context[k]
                    for k in (
                        "objective",
                        "case",
                        "evidence",
                        "design_defaults",
                        "evidence_rules",
                        "round_history",
                    )
                }
                instructions += "\nDISCOVERY: assess this selected target, residue mapping and supplied source controls. Prepare its initial design panel or name a precise blocker. Later design/prediction outcomes are reviewed separately. Never choose AF3 or wet-lab preparation in Discovery."
            context["available_evidence_ids"] = sorted(
                supplied_evidence_ids(context, report)
            )
            conversation = [
                dict(role="system", content=instructions),
                dict(
                    role="user",
                    content=json.dumps(
                        dict(phase=phase, preferred=preferred, context=context),
                        separators=(",", ":"),
                        ensure_ascii=False,
                    ),
                ),
            ]

            def invoke(audit=False):
                runs = agent.live.list(key)
                science = runs[0]["reserved_usd"] if runs else 0
                # AF3 keeps its separate full reservation; use its explicit total cap.
                total_cap, external = agent.total_allowance(key)
                cost = profile["reservation_usd"]
                if (
                    time.time() >= review_deadline
                    or state.get("model_requests", 0) >= p["max_calls"]
                    or state["reserved_usd"] + cost > p["max_agent_cost_usd"] + 1e-9
                    or science + state["reserved_usd"] + external + cost
                    > total_cap + 1e-9
                ):
                    raise ValueError(
                        "Saved-data analysis complete. AI review limits are exhausted; review the remaining campaign allowance."
                    )
                body = dict(
                    model=profile["model"],
                    store=False,
                    max_completion_tokens=profile["max_output_tokens"],
                    messages=copy.deepcopy(conversation),
                    response_format={
                        "type": "json_schema",
                        "json_schema": {
                            "name": "binder_decision",
                            "strict": True,
                            "schema": schema(),
                        },
                    },
                )
                if profile.get("reasoning_effort"):
                    body["reasoning_effort"] = profile["reasoning_effort"]
                if (
                    not entry["steps"][1:]
                    and len(implementation.model_payload(body))
                    > profile["max_context_bytes"] - 4096
                ):
                    raise ValueError(
                        "The evidence package leaves too little room for the audit. No model call was submitted; the saved evidence needs a smaller review package."
                    )
                if (
                    len(implementation.model_payload(body))
                    > profile["max_context_bytes"]
                ):
                    raise ValueError(
                        (
                            "Draft received, but its audit input is too large. The draft is saved; no audit was submitted."
                            if audit
                            else "This review input is too large. Earlier returned drafts remain saved; this call was not submitted."
                        )
                    )
                entry["phase_label"] = (
                    "Checking the draft recommendation"
                    if audit
                    else "Preparing a design recommendation"
                    if preferred == "run_design"
                    else "Reviewing the results"
                )
                step = dict(
                    kind="audit" if audit else "proposal",
                    request=body,
                    status="reserved",
                    reserved_usd=cost,
                )
                entry["steps"].append(step)
                state["reserved_usd"] = round(state["reserved_usd"] + cost, 6)
                state["model_requests"] = state.get("model_requests", 0) + 1
                save(path, state)
                response = implementation.call_model(
                    body, min(60, max(1, review_deadline - time.time()))
                )
                step.update(response=response, status="returned")
                save(path, state)
                choice = response["choices"][0]
                if choice["finish_reason"] != "stop":
                    raise ValueError("Incomplete model answer; no executable decision.")
                return json.loads(choice["message"]["content"])

            def validate_choice(answer):
                ids = supplied_evidence_ids(context, report)
                if (
                    not answer.get("evidence_ids")
                    or not set(answer["evidence_ids"]) <= ids
                ):
                    raise ValueError(
                        "Cite exact available_evidence_ids only: "
                        + ", ".join(sorted(ids))
                        + ". Do not create IDs for nested fields."
                    )
                if preferred != "auto" and answer.get("action") not in (
                    preferred,
                    "blocked",
                ):
                    raise ValueError(
                        f"This request is for {preferred}. Produce that panel or explain its blocker; do not switch action types."
                    )
                return validate(agent, key, answer)

            for attempt in range(3):
                answer = invoke()
                # Retain exact requests/responses in steps, not every rejected draft
                # in the next prompt. This bounds repair and audit growth.
                conversation = conversation[:2]
                conversation.append(
                    dict(
                        role="assistant",
                        content=json.dumps(
                            answer, separators=(",", ":"), ensure_ascii=False
                        ),
                    )
                )
                if answer.get("action") == "analyze":
                    if not set(answer.get("checks", [])) - set(report["checks"]):
                        raise ValueError(
                            "Analysis made no progress: all requested saved-data checks already ran. No recommendation was approved."
                        )
                    report = run_checks(agent, key, answer["checks"])
                    conversation.append(
                        dict(role="user", content=json.dumps(context_record(report)))
                    )
                    continue
                try:
                    validated = validate_choice(answer)
                    break
                except ValueError as exc:
                    conversation.append(
                        dict(
                            role="user",
                            content="Correct this decision validation failure: "
                            + str(exc),
                        )
                    )
            else:
                raise ValueError(
                    "Three analysis/revision passes ended without a valid next action."
                )
            if answer["action"] != "blocked":
                conversation.append(
                    dict(
                        role="user",
                        content=(
                            "For Discovery, audit target mapping, coordinate-grounded site choice and diagnostic scope. An empty round_history explicitly means no design rounds exist: assess a first experiment without demanding previous measurements, rankings or a latest round. "
                            if phase == "discovery"
                            else ""
                        )
                        + "Audit the proposed action against measured evidence and chronological round_history. Require a testable measurement and specific next actions for both outcomes in decision_test. Provisional ranking is usable evidence, not a validated cutoff or an automatic blocker. State exactly what changes from the latest round; do not call a previously tried hotspot set new. Known-pair controls did not use design hotspots as restraints. Return the exact validated panel or a precise blocker. Do not delegate available saved-data analysis to the researcher. Do not change frozen grades.",
                    )
                )
                answer = invoke(audit=True)
                validated = validate_choice(answer)
            ids = supplied_evidence_ids(context, report)
            if not answer["evidence_ids"] or not set(answer["evidence_ids"]) <= ids:
                raise ValueError("The decision must cite available evidence.")
            basis = agent.context(key)
            basis.pop("preparations", None)
            entry.update(
                answer=answer,
                **validated,
                status="blocked" if answer["action"] == "blocked" else "completed",
                scientific_basis=digest(basis),
                basis=agent.fingerprint(key),
                evidence_review="completed",
            )
            if answer["action"] == "blocked":
                entry["error"] = answer["blocker"]
        except Exception as exc:
            entry.update(status="blocked", error=str(exc)[:500], no_retry=True)
        entry["finished_at"] = time.time()
        save(path, state)
        return state


def prepare_package(agent, key, entry_id):
    """Export the exact reviewed AF3/wet-lab panel locally; no submissions."""
    require_writable(agent.root.parent)
    entry = next((m for m in agent.get(key)["messages"] if m["id"] == entry_id), None)
    if (
        not entry
        or entry["status"] != "completed"
        or not agent.proposal_is_current(key, entry)
        or entry
        != agent.active_proposal(agent.get(key), entry.get("answer", {}).get("action"))
    ):
        raise ValueError(
            "Review a current completed panel before preparing its package."
        )
    panel = validate(agent, key, entry["answer"]).get("panel")
    if not panel or panel != entry.get("panel"):
        raise ValueError("Panel evidence changed; review it again.")
    folder = agent.root.parent / "packages" / key
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (entry_id + ".json")
    if not path.exists():
        save(path, dict(campaign_id=key, decision_id=entry_id, panel=panel))
    return json.loads(path.read_text())


def advance(agent, run_id):
    """One shared scientific checkpoint, then one bounded review at round end."""
    require_writable(agent.root.parent)
    run = agent.live.get(run_id)
    if run["status"] == "running":
        agent.live.step(run_id)
        run = agent.live.get(run_id)
    request = run.get("auto_review_request_id")
    if request and run["status"] == "awaiting_review":
        recommend(agent, run["campaign_id"], request)
    return agent.live.get(run_id)

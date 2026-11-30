"""Bounded adviser evidence retains all unique full-stage measurements."""

import copy
import json
from pathlib import Path
import unittest

from binder_studio.assessments import candidate_stages
from binder_studio.decisions import (
    scientific_tables,
    scientific_review_projection,
    schema,
)
from binder_studio.agents import model_payload
from test_case_spec import fixture_spec


def full_candidate(index, spec):
    """Representative labelled fixture, with distinct values across every sample."""
    fold = dict(
        status="complete",
        expected_samples=3,
        completed_samples=3,
        worst_rmsd_angstrom=1.23 + index,
        protocol=copy.deepcopy(spec["fold"]),
        reason="All fold samples measured; no fold pass/fail threshold applied.",
        samples=[
            dict(
                sample=n,
                status="complete",
                ca_rmsd_angstrom=index + n / 10,
                ptm=0.7 + n / 100,
                complex_plddt=0.8 + n / 100,
            )
            for n in range(1, 4)
        ],
    )
    complex_ = dict(
        execution="complete",
        expected_samples=3,
        completed_samples=3,
        protocol=copy.deepcopy(spec["complex"]),
        reason="All samples measured.",
        samples=[
            dict(
                sample=n,
                execution="complete",
                reason="Exact requested components measured.",
                confidence=dict(
                    iptm=0.6 + n / 100, ptm=0.7 + n / 100, complex_plddt=0.8 + n / 100
                ),
                binder_backbone_rmsd_angstrom=index + n / 10,
                target_alignment_rmsd_angstrom=0.1 + n / 100,
                target_aligned_pose_rmsd_angstrom=10 + index + n,
                hotspot_hits=2,
                hotspot_distances=[
                    dict(
                        chain="Q",
                        residue=str(h),
                        distance_angstrom=3 + h + index + n / 10,
                        contact=h < 3,
                    )
                    for h in range(1, 18)
                ],
            )
            for n in range(1, 4)
        ],
    )
    c = dict(
        id="fixture-candidate-" + str(index),
        backbone="fixture-backbone-" + str(index // 2),
        sequence="AAA",
        round=1,
        status="predicted",
        evidence_type="fixture data",
        folding=fold,
        complex=complex_,
        occlusion=dict(
            execution="complete",
            decision="eligible",
            expected_comparisons=3,
            valid_comparisons=3,
            passing_comparisons=3,
            reason="Every declared comparison complete.",
            comparisons=[
                dict(
                    sample=n,
                    reference="fixture-receptor",
                    fit_rmsd=0.1 + n / 100,
                    collisions=index + n,
                )
                for n in range(1, 4)
            ],
        ),
        screens={
            t: dict(value=index + j / 10, model_version="pipeline:fixture:1")
            for j, t in enumerate(["on1", "on2", "off1", "off2"])
        },
        panel_ranking=dict(
            decision="ranked",
            selectivity_angstrom=3 + index / 10,
            breadth_angstrom=2 + index / 10,
        ),
    )
    c["scientific_assessment"] = candidate_stages(spec, c)
    return c


def unpack(value):
    if isinstance(value, dict):
        if set(value) == {"columns", "rows"}:
            return [
                {k: unpack(v) for k, v in zip(value["columns"], row)}
                for row in value["rows"]
            ]
        restored = {k: unpack(v) for k, v in value.items()}
        if "scientific_table_format" in restored:
            by_id = {r["id"]: r for r in restored["runs"]}
            for run in restored["runs"]:
                for field, value in list(run.items()):
                    if isinstance(value, dict) and set(value) == {"same_as_run"}:
                        run[field] = copy.deepcopy(by_id[value["same_as_run"]][field])
                if restored.get("candidate_columns"):
                    run["candidates"] = [
                        dict(zip(restored["candidate_columns"], c))
                        for c in run["candidates"]
                    ]
                for candidate in run["candidates"]:
                    for field, name in (
                        ("folding", "samples"),
                        ("complex", "samples"),
                        ("scientific_assessment", "stages"),
                    ):
                        if (
                            isinstance(candidate.get(field), dict)
                            and name in candidate[field]
                        ):
                            columns = restored.get(field + "_" + name + "_columns", [])
                            candidate[field][name] = [
                                dict(zip(columns, row))
                                for row in candidate[field][name]
                            ]
                    assessment = candidate.get("scientific_assessment")
                    if assessment is not None and run.get("stage_defaults"):
                        from binder_studio.review_data import STAGE_NAMES

                        assessment["stages"] += copy.deepcopy(run["stage_defaults"])
                        assessment["stages"].sort(
                            key=lambda r: list(STAGE_NAMES).index(r["stage"])
                        )
        return restored
    if isinstance(value, list):
        return [unpack(v) for v in value]
    return value


def request_size(context):
    root = Path(__file__).resolve().parents[1]
    p = json.loads((root / "config/agent.json").read_text())
    return len(
        model_payload(
            dict(
                model=p["model"],
                store=False,
                max_completion_tokens=p["max_output_tokens"],
                reasoning_effort=p["reasoning_effort"],
                messages=[
                    dict(
                        role="system",
                        content=(root / "binder_studio/decision_prompt.md").read_text(),
                    ),
                    dict(
                        role="user",
                        content=json.dumps(
                            dict(phase="review", preferred="auto", context=context),
                            separators=(",", ":"),
                            ensure_ascii=False,
                        ),
                    ),
                ],
                response_format=dict(
                    type="json_schema",
                    json_schema=dict(
                        name="binder_decision", strict=True, schema=schema()
                    ),
                ),
            )
        )
    )


class ScientificContextTests(unittest.TestCase):
    def test_audited_recommendation_saves_when_supplied_records_are_tables(self):
        import test_decisions
        from unittest.mock import patch
        from binder_studio.decisions import model_context

        fixture = test_decisions.DecisionTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)

        def packed(agent, key):
            context = model_context(agent, key)
            context["runs"] = [dict(id="fixture-run-1"), dict(id="fixture-run-2")]
            context["af3"] = [dict(id="fixture-af3-1"), dict(id="fixture-af3-2")]
            return scientific_tables(context)

        with patch("binder_studio.decisions.model_context", side_effect=packed):
            state, model = fixture.decide()
        self.assertEqual(model.call_count, 2)
        self.assertEqual(
            state["messages"][-1]["status"],
            "completed",
            state["messages"][-1].get("error"),
        )

    def test_computed_summary_citations_require_the_summary_to_be_supplied(self):
        from binder_studio.decisions import supplied_evidence_ids

        context = dict(evidence={}, runs=[], af3=[], design_measurement_summary={})
        ids = supplied_evidence_ids(context, {"id": "analysis"})
        self.assertIn("design_measurement_summary", ids)
        self.assertNotIn("round_history", ids)
        self.assertNotIn("invented_summary", ids)

    def test_citations_use_supplied_ids_after_table_projection(self):
        from binder_studio.decisions import supplied_evidence_ids

        context = dict(
            evidence={"source": {}},
            runs=[dict(id="r1"), dict(id="r2")],
            af3=[dict(id="a1"), dict(id="a2")],
        )
        expected = {"source", "r1", "r2", "a1", "a2", "analysis"}
        self.assertEqual(supplied_evidence_ids(context, {"id": "analysis"}), expected)
        self.assertEqual(
            supplied_evidence_ids(scientific_tables(context), {"id": "analysis"}),
            expected,
        )

    def test_four_candidates_keep_unique_measurements_and_fit_review_window(self):
        spec = fixture_spec()
        spec["occlusion"] = dict(role="gate", reason="Synthetic receptor overlap.")
        spec["panel"] = dict(
            role="rank", targets=[dict(id=t) for t in ["on1", "on2", "off1", "off2"]]
        )
        candidates = [full_candidate(i, spec) for i in range(4)]
        context = dict(
            runs=[
                dict(id="latest", science_spec=dict(spec=spec), candidates=candidates),
                dict(
                    id="old",
                    settings=dict(seed=17, hotspots=["137"]),
                    candidates=[
                        dict(
                            id="old-c",
                            confidence=dict(iptm=0.3),
                            measurements=dict(hotspot_hits=[]),
                        )
                    ],
                ),
            ],
            analysis=dict(
                checks=dict(
                    geometry=[
                        dict(
                            run_id="latest",
                            candidate_id=c["id"],
                            scientific_stages=copy.deepcopy(c["scientific_assessment"]),
                        )
                        for c in candidates
                    ]
                )
            ),
        )
        original = copy.deepcopy(context)
        projected = scientific_tables(
            scientific_review_projection(copy.deepcopy(context))
        )
        restored = unpack(projected)
        self.assertLess(request_size(projected), 35904)
        self.assertLess(request_size(projected), request_size(original))

        def rounded(value):
            if type(value) is float:
                return round(value, 4)
            if isinstance(value, dict):
                return {k: rounded(v) for k, v in value.items()}
            if isinstance(value, list):
                return [rounded(v) for v in value]
            return value

        run = restored["runs"][0]
        for before, after in zip(candidates, run["candidates"]):
            self.assertEqual(after["evidence_type"], "fixture data")
            self.assertEqual(
                rounded(before["folding"]["samples"]), after["folding"]["samples"]
            )
            for a, b in zip(before["complex"]["samples"], after["complex"]["samples"]):
                for field in (
                    "sample",
                    "execution",
                    "confidence",
                    "binder_backbone_rmsd_angstrom",
                    "target_alignment_rmsd_angstrom",
                    "target_aligned_pose_rmsd_angstrom",
                    "hotspot_hits",
                ):
                    self.assertEqual(rounded(a[field]), b[field])
                self.assertEqual(
                    [v["chain"] + ":" + v["residue"] for v in a["hotspot_distances"]],
                    run["hotspot_columns"],
                )
                self.assertEqual(
                    rounded([v["distance_angstrom"] for v in a["hotspot_distances"]]),
                    b["hotspot_distances_angstrom"],
                )
                self.assertEqual(
                    [v["contact"] for v in a["hotspot_distances"]],
                    b["hotspot_contacts"],
                )
            self.assertEqual(rounded(before["occlusion"]), after["occlusion"])
            self.assertEqual(rounded(before["screens"]), after["screens"])
            self.assertEqual(
                [
                    (s["stage"], s["decision"], s["reason"])
                    for s in before["scientific_assessment"]["stages"]
                ],
                [
                    (
                        s["stage"],
                        s["decision"],
                        s.get("reason") or run["stage_reason_defaults"][s["stage"]],
                    )
                    for s in after["scientific_assessment"]["stages"]
                ],
            )
            self.assertEqual(
                before["scientific_assessment"]["reason"],
                after["scientific_assessment"].get("reason")
                or run["candidate_reason_default"],
            )
        self.assertEqual(
            original["runs"][1]["settings"], restored["runs"][1]["settings"]
        )
        self.assertEqual(
            original["runs"][1]["candidates"], restored["runs"][1]["candidates"]
        )
        self.assertEqual(original, context)
        self.assertEqual(
            original["runs"][0]["science_spec"], restored["runs"][0]["science_spec"]
        )
        self.assertTrue(
            len(restored["analysis"]["checks"]["scientific_stage_sources"]) == 4
        )

    def test_historical_science_and_matched_control_survive_bounded_model_context(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from binder_studio.decisions import model_context

        spec = fixture_spec()
        latest = dict(
            id="new",
            kind=None,
            science_spec=dict(spec=spec),
            settings=dict(seed=17),
            candidates=[full_candidate(i, spec) for i in range(4)],
        )
        for sample, hits in zip(
            latest["candidates"][0]["complex"]["samples"], [0, 7, 1]
        ):
            sample["hotspot_hits"] = hits
        older = copy.deepcopy(latest)
        older["id"] = "old"
        control = copy.deepcopy(latest)
        control.update(
            id="known",
            kind="reference_control",
            parent_run_id="new",
            protocol=dict(kind="matched_science", median_dockq_min=0.49),
        )
        control["candidates"] = [full_candidate(9, spec)]
        known = control["candidates"][0]
        known.pop("scientific_assessment")
        known["reference_comparisons"] = [
            dict(sample=i, dockq=0.123456 + i / 10, interface_rmsd_angstrom=1.25 + i)
            for i in range(1, 4)
        ]
        # Newest control owns the exact spec; older runs refer back to it.
        runs = [control, latest, older]
        context = dict(runs=copy.deepcopy(runs), evidence={}, metric_definitions={})
        agent = SimpleNamespace(
            context=lambda k: copy.deepcopy(context),
            live=SimpleNamespace(list=lambda k: copy.deepcopy(runs)),
        )
        with (
            patch("binder_studio.review_data.round_summary", return_value=[]),
            patch("binder_studio.decisions.members", return_value={}),
        ):
            projected = model_context(agent, "fixture")
        self.assertLess(request_size(projected), 35904)
        packed_rows = [
            dict(zip(projected["runs"]["columns"], row))
            for row in projected["runs"]["rows"]
        ]
        self.assertEqual(packed_rows[1]["kind"], "design")
        self.assertEqual(packed_rows[1]["settings"], {"seed": 17})
        restored = unpack(projected)
        self.assertEqual(restored["design_measurement_summary"]["latest_run"], "new")
        self.assertEqual(restored["design_measurement_summary"]["rows"][0][-1], [0, 7])
        reference, current, historical = restored["runs"]
        self.assertEqual(reference["parent_run_id"], "new")
        self.assertEqual(reference["protocol"]["kind"], "matched_science")
        self.assertEqual(reference["science_spec"], current["science_spec"])
        self.assertEqual(current["science_spec"], historical["science_spec"])
        measured = reference["candidates"][0]
        self.assertEqual(
            [s["dockq"] for s in measured["reference_comparisons"]],
            [0.2235, 0.3235, 0.4235],
        )
        self.assertEqual(len(measured["folding"]["samples"]), 3)
        self.assertEqual(len(measured["complex"]["samples"]), 3)
        for before, after in zip(older["candidates"], historical["candidates"]):
            self.assertEqual(
                after["folding"]["worst_rmsd_angstrom"],
                before["folding"]["worst_rmsd_angstrom"],
            )
            self.assertIn("sample_ranges", after["complex"])
            self.assertEqual(
                after["scientific_assessment"]["decision"],
                before["scientific_assessment"]["decision"],
            )
            self.assertEqual(
                [
                    (r["stage"], r["decision"], r["execution"])
                    for r in after["scientific_assessment"]["stages"]
                ],
                [
                    (r["stage"], r["decision"], r["execution"])
                    for r in before["scientific_assessment"]["stages"]
                ],
            )
        # A submitted-but-unmeasured matched control remains missing, never failed.
        known.pop("reference_comparisons")
        known["complex"] = dict(execution="not_run", samples=[])
        context["runs"] = copy.deepcopy(runs)
        with (
            patch("binder_studio.review_data.round_summary", return_value=[]),
            patch("binder_studio.decisions.members", return_value={}),
        ):
            missing = unpack(model_context(agent, "fixture"))["runs"][0]["candidates"][
                0
            ]
        self.assertEqual(missing["complex"]["execution"], "not_run")
        self.assertIsNone(missing.get("reference_comparisons"))
        self.assertNotIn("verdict", missing)

    def test_nonduplicated_analysis_and_missing_samples_survive(self):
        spec = fixture_spec()
        c = full_candidate(1, spec)
        c["complex"]["samples"][-1] = dict(
            sample=3, execution="not_run", reason="Missing provider sample"
        )
        extra = dict(decision="hold", reason="Additional saved analysis")
        context = dict(
            runs=[dict(id="r", science_spec=dict(spec=spec), candidates=[c])],
            analysis=dict(
                checks=dict(
                    geometry=[
                        dict(run_id="r", candidate_id=c["id"], scientific_stages=extra)
                    ]
                )
            ),
        )
        result = unpack(scientific_tables(scientific_review_projection(context)))
        self.assertEqual(
            result["analysis"]["checks"]["geometry"][0]["scientific_stages"], extra
        )
        self.assertEqual(
            result["runs"][0]["candidates"][0]["complex"]["samples"][-1]["execution"],
            "not_run",
        )
        self.assertIsNone(
            result["runs"][0]["candidates"][0]["complex"]["samples"][-1].get(
                "confidence"
            )
        )

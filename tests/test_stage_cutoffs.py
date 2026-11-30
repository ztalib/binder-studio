"""Prospective case gates change actual job fan-out without rewriting old cases."""

import copy
import unittest
import importlib.util

from binder_studio import assessments, case_spec
from binder_studio.review import save
from binder_studio.review_data import stage_report
from test_case_spec import fixture_spec
import test_scientific_execution


@unittest.skipUnless(
    all(importlib.util.find_spec(n) for n in ("gemmi", "numpy", "Bio", "scipy")),
    "Install the dev extra for scientific checks",
)
class StageCutoffTests(unittest.TestCase):
    def fixture(self, gate):
        fixture = test_scientific_execution.ScienceExecutionTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        # Freeze this synthetic case before any job executes. Never mutate a live run.
        spec = copy.deepcopy(fixture.fixture.spec)
        spec["selection"].update(
            authority="exploratory_selection",
            receipt="Synthetic prospective fixture decision",
        )
        if gate:
            spec["fold_screen"] = dict(
                role="gate", policy_id="synthetic-fold-gate", rmsd_max_angstrom=0.5
            )
        state = fixture.live.get(fixture.key)
        state["science_spec"] = case_spec.snapshot(spec)
        save(
            fixture.live.folder(fixture.key) / "scientific-case.json",
            state["science_spec"],
        )
        fixture.live.write(state)
        # The generated backbone was already serialized; only predictions distort.
        fixture.fixture.b[0][0] += 20
        return fixture

    def test_folding_gate_rejects_before_complex_and_panel_spend(self):
        fixture = self.fixture(True)
        state = fixture.finish()
        self.assertEqual(state["status"], "awaiting_review", state["reason"])
        candidate = state["candidates"][0]
        self.assertEqual(candidate["status"], "rejected")
        self.assertEqual(candidate["scientific_assessment"]["decision"], "reject")
        self.assertEqual(state["remote_requests"], 2)  # One generation, one folding.
        self.assertNotIn("complex", candidate)
        self.assertEqual(
            next(j for j in state["jobs"] if j["kind"] == "predict")["status"],
            "skipped",
        )
        self.assertEqual(state["selection_ranking"]["selected"], [])
        report = stage_report(state, 1)
        by_stage = {s["stage"]: s for s in report["stages"]}
        self.assertEqual(by_stage["folding"]["rejected"], 1)
        self.assertEqual(by_stage["complex"]["skipped"], 1)
        self.assertEqual(by_stage["complex"]["missing"], 0)
        self.assertEqual(report["candidates"][0]["stages"][3]["label"], "Skipped")

    def test_same_bad_fold_is_measured_without_an_enabled_cutoff(self):
        fixture = self.fixture(False)
        state = fixture.finish()
        self.assertEqual(state["status"], "awaiting_review", state["reason"])
        candidate = state["candidates"][0]
        self.assertGreater(candidate["folding"]["worst_rmsd_angstrom"], 0.5)
        self.assertEqual(candidate["complex"]["execution"], "complete")
        self.assertGreater(state["remote_requests"], 2)
        fold = next(
            s
            for s in candidate["scientific_assessment"]["stages"]
            if s["stage"] == "folding"
        )
        self.assertEqual((fold["role"], fold["decision"]), ("rank", "eligible"))

    def test_gate_requires_a_prospective_decision_and_rank_has_no_hidden_cutoff(self):
        spec = fixture_spec()
        spec["fold_screen"] = dict(
            role="gate", policy_id="fixture", rmsd_max_angstrom=2
        )
        with self.assertRaisesRegex(ValueError, "prospective"):
            case_spec.validate(spec)
        spec["fold_screen"]["role"] = "rank"
        with self.assertRaisesRegex(ValueError, "hide a cutoff"):
            case_spec.validate(spec)
        spec["fold_screen"]["rmsd_max_angstrom"] = None
        self.assertEqual(case_spec.validate(spec), spec)

    def test_site_can_gate_contacts_without_inventing_a_confidence_cutoff(self):
        spec = fixture_spec()
        spec["site"].update(role="gate", iptm_min=None, backbone_rmsd_max=None)
        case_spec.validate(spec)
        c = dict(
            id="candidate",
            backbone="backbone",
            sequence="AAA",
            complex=dict(
                execution="complete",
                samples=[
                    dict(
                        sample=i,
                        execution="complete",
                        binder_backbone_rmsd_angstrom=10,
                        hotspot_hits=1,
                        hotspot_distances=[],
                        confidence=dict(iptm=None),
                    )
                    for i in range(1, 4)
                ],
            ),
        )
        stage = next(
            s
            for s in assessments.candidate_stages(spec, c)["stages"]
            if s["stage"] == "site"
        )
        self.assertEqual(stage["decision"], "eligible")
        spec["site"]["iptm_min"] = 0.6
        stage = next(
            s
            for s in assessments.candidate_stages(spec, c)["stages"]
            if s["stage"] == "site"
        )
        self.assertEqual(stage["decision"], "hold")
        self.assertIn("missing", stage["reason"])

    def test_missing_fold_metric_holds_instead_of_throwing_or_failing(self):
        spec = fixture_spec()
        spec["fold_screen"] = dict(
            role="gate", policy_id="fixture", rmsd_max_angstrom=2
        )
        c = dict(
            id="candidate",
            backbone="backbone",
            sequence="AAA",
            folding=dict(status="complete", worst_rmsd_angstrom=None),
        )
        stage = next(
            s
            for s in assessments.candidate_stages(spec, c)["stages"]
            if s["stage"] == "folding"
        )
        self.assertEqual(stage["decision"], "hold")

    def test_skipped_prediction_does_not_hide_later_unknown_submission_on_resume(self):
        fixture = self.fixture(True)
        state = fixture.finish()
        state["jobs"].append(
            dict(id="later-backbone", kind="generate", status="reserved")
        )
        state.update(
            status="blocked", reason="Synthetic later submission with unknown outcome"
        )
        fixture.live.write(state)
        recovered = fixture.live.resume(fixture.key, defer_unknown=True)
        self.assertEqual(recovered["jobs"][-1]["status"], "deferred")
        self.assertEqual(recovered["remote_requests"], state["remote_requests"])

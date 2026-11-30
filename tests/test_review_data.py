import copy
import unittest
from binder_studio.review_data import round_summary, model_evidence
from binder_studio.review_data import stage_report, scientific_projection


class ReviewDataTests(unittest.TestCase):
    def test_missing_legacy_stage_is_not_a_failed_or_passed_scientific_gate(self):
        run = dict(
            id="run",
            candidates=[
                dict(
                    id="c",
                    backbone="b",
                    sequence="AAA",
                    round=1,
                    status="predicted",
                    assessment="misses exploratory checks",
                )
            ],
        )
        before = copy.deepcopy(run)
        report = stage_report(run, 1)
        fold = next(
            s for s in report["candidates"][0]["stages"] if s["stage"] == "folding"
        )
        self.assertEqual((fold["label"], fold["decision"]), ("Not run", "hold"))
        self.assertEqual(report["candidates"][0]["decision"], "legacy")
        self.assertEqual(run, before)

    def test_scientific_projection_keeps_samples_without_large_identity_arrays(self):
        source = dict(
            samples=[dict(sample=1, iptm=0.8, residue_mapping=[{}] * 400)],
            decision="hold",
        )
        projected = scientific_projection(source)
        self.assertEqual(
            projected, dict(samples=[dict(sample=1, iptm=0.8)], decision="hold")
        )
        self.assertEqual(len(source["samples"][0]["residue_mapping"]), 400)

    def test_rounds_report_execution_counts_not_the_larger_preparation(self):
        run = dict(
            id="run",
            round=2,
            settings=dict(
                chain="B",
                first_residue=5,
                last_residue=373,
                hotspots=["137"],
                seed=17,
                backbones=10,
            ),
            sequences_per_backbone=2,
            jobs=[
                dict(kind="generate", round=1, status="deferred"),
                dict(kind="generate", round=1, status="completed"),
                dict(kind="generate", round=2, status="completed"),
            ],
            candidates=[
                dict(
                    round=1,
                    status="predicted",
                    confidence={"iptm": 0.8},
                    assessment="misses exploratory checks",
                )
            ],
        )
        rows = round_summary([dict(kind="reference_control"), run])
        self.assertEqual([r["number"] for r in rows], [1, 2])
        self.assertEqual(
            (rows[0]["backbones_completed"], rows[0]["backbone_attempts"]), (1, 2)
        )
        self.assertEqual(rows[0]["sequences_per_backbone"], 2)
        self.assertFalse(rows[0]["latest"])
        self.assertTrue(rows[1]["latest"])
        self.assertEqual(rows[0]["best_iptm"], 0.8)

    def test_model_projection_preserves_measurements_and_original_receipt(self):
        source = dict(
            id="evidence",
            request_sha256="a" * 64,
            values=[dict(iptm=0.37, matches_saved=False)],
        )
        before = copy.deepcopy(source)
        result = model_evidence(source)
        self.assertEqual(source, before)
        self.assertEqual(result, dict(id="evidence", values=source["values"]))

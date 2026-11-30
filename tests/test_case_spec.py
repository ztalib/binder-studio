"""Case-specific applicability, immutable protocol and complete request fan-out."""

import copy
import unittest
import importlib.util

from binder_studio import case_spec, complexes
from test_scientific_operations import coordinates


def fixture_spec():
    return dict(version="synthetic-case-v1", target_sha256="0" * 64, sources=["Synthetic fixture"], components=[dict(id="target", chain="Q", sequence="AAA", source_residues=["1", "2", "3"])],
        binder_chain="Z", fold=dict(model="fixture", samples=3, chain_id="Z", model_options=dict(recycling_steps=3, sampling_steps=50, step_scale=1.638)),
        complex=dict(model="fixture", samples=3, model_options=dict(recycling_steps=3, sampling_steps=50, step_scale=1.638), target_msa="empty", binder_msa="empty"),
        site=dict(role="diagnostic", policy_id="fixture-geometry", contact_angstrom=5, minimum_hotspot_hits=1, backbone_rmsd_max=2, iptm_min=0.6, aggregation="all_samples"),
        occlusion=dict(role="not_applicable", reason="Fixture has no blocking objective."),
        panel=dict(role="not_applicable", reason="Fixture has no declared selectivity panel."),
        selection=dict(authority=None, receipt=None, limit=2, rank_order=["fold_rmsd_asc", "id_asc"]))


class CaseTests(unittest.TestCase):
    def test_applicability_and_authority_are_not_inferred(self):
        spec = fixture_spec()
        frozen = case_spec.snapshot(spec)
        self.assertEqual(case_spec.readiness(spec, {})["blockers"], ["Selection policy requires an explicit scientific decision."])
        spec["complex"]["samples"] = 1
        self.assertEqual(frozen["spec"]["complex"]["samples"], 3)
        self.assertNotEqual(case_spec.snapshot(spec)["fingerprint"], frozen["fingerprint"])
        spec["selection"].update(authority="qualified_selection", receipt=None)
        with self.assertRaises(ValueError): case_spec.validate(spec)

    def test_multicomponent_required_references_and_panel_fanout(self):
        spec = fixture_spec()
        spec["components"].append(dict(id="partner", chain="W", sequence="GGG", source_residues=["11", "12", "13"]))
        spec["occlusion"] = dict(role="gate", reason="Blocking is required for this synthetic case.", references=[],
            recipe=dict(fit_chains=dict(X="Q", Y="W"), anchor_chains=["P"], binder_chains=["Z"], receptor_chains=["R"],
                        anchor_radius_angstrom=12, fit_rmsd_max_angstrom=1, collision_angstrom=2.5))
        spec["panel"] = dict(role="rank", reason="Explicit synthetic target panel.", intended=["on1", "on2"], off_targets=["off"],
            protocol="protein-library-screen-no-template-v1", model_version="pipeline:fixture:1", targets=[dict(id=t, sequences=dict(Q="AAA", W="GGG"), region_chains=["W"], source="synthetic fixture") for t in ["on1", "on2", "off"]])
        self.assertIn("Required receptor references are missing.", case_spec.readiness(spec, {})["blockers"])
        counts = case_spec.fanout(spec, 2, 2)
        self.assertEqual((counts["provider_submissions"], counts["panel_comparisons"], counts["fold_samples"], counts["af3_jobs"]), (22, 12, 12, 0))
        spec["panel"]["targets"].pop()
        with self.assertRaises(ValueError): case_spec.validate(spec)

    def test_no_invented_rank_for_absent_panel_or_new_historical_fold_tie(self):
        spec = fixture_spec()
        spec["selection"]["rank_order"] = ["selectivity_desc", "id_asc"]
        with self.assertRaises(ValueError): case_spec.validate(spec)
        spec = fixture_spec()
        spec["selection"].update(authority="historical_replay", receipt="fixture baseline")
        with self.assertRaises(ValueError): case_spec.validate(spec)


@unittest.skipUnless(importlib.util.find_spec("gemmi"), "Scientific dependencies")
class ComplexTests(unittest.TestCase):
    def setUp(self):
        self.target = dict(Q=[[0, 0, 0], [2, 0, 0], [0, 2, 0]], W=[[0, 0, 3]])
        self.binder = [[4, 1, 1], [5, 2, 1], [4, 2, 2]]
        self.design = coordinates(dict(**self.target, Z=self.binder))
        self.samples = [dict(sample=i, cif=self.design, metrics=dict(iptm=0.7, ptm=0.8, complex_plddt=0.9)) for i in range(1, 4)]

    def assess(self):
        return complexes.assess_complexes(self.design, coordinates(self.target), "AAA", self.samples,
            designed_binder="Z", predicted_binder="Z", target_map=dict(Q="Q", W="W"),
            hotspots=[dict(chain="Q", residue="2"), dict(chain="W", residue="1")], contact_angstrom=5, expected_samples=3)

    def test_all_samples_multicomponent_short_peptide_and_source_map(self):
        result = self.assess()
        self.assertEqual((result["execution"], result["completed_samples"]), ("complete", 3))
        self.assertEqual(result["samples"][0]["hotspot_hits"], 2)
        self.assertLess(result["samples"][0]["binder_backbone_rmsd_angstrom"], 1e-6)
        self.assertEqual(result["samples"][0]["residue_mapping"][-1], dict(source_chain="W", source_residue="1", predicted_chain="W", predicted_residue="1"))
        self.samples.pop()
        self.assertEqual(self.assess()["samples"][-1]["execution"], "not_run")

    def test_exact_components_confidence_and_sample_identity(self):
        self.samples[0]["cif"] = coordinates(dict(Q=self.target["Q"], Z=self.binder))
        self.assertEqual(self.assess()["execution"], "error")
        self.samples[0]["cif"] = self.design
        self.samples[0]["metrics"]["iptm"] = float("nan")
        self.assertEqual(self.assess()["execution"], "error")
        self.samples.append(copy.deepcopy(self.samples[0]))
        with self.assertRaises(ValueError): self.assess()

    def test_original_empty_msa_protocol_and_no_binding_substitute(self):
        spec = fixture_spec()
        body = complexes.prediction_body(dict(Q="AAA", W="GGG"), "AAA", binder_chain="Z", protocol=spec["complex"])
        self.assertEqual([e["chain_ids"] for e in body["input"]["entities"]], [["Q"], ["W"], ["Z"]])
        self.assertEqual(body["input"]["num_samples"], 3)
        self.assertTrue(all(e["msa"] == {"type": "empty"} for e in body["input"]["entities"]))
        self.assertNotIn("binding", body["input"])


if __name__ == "__main__": unittest.main()

"""Independent geometry, complete-panel and token-map checks; all data synthetic."""

import copy
import hashlib
import importlib.util
import math
import unittest

from binder_studio.evaluation import rank_panel
from binder_studio.occlusion import assess_occlusion, decide_comparisons
from binder_studio.screening import region_binder_pae, structure_tokens


def coordinates(chains):
    import gemmi
    model = gemmi.Model(1)
    for name, points in chains.items():
        chain = gemmi.Chain(name)
        for i, point in enumerate(points, 1):
            residue = gemmi.Residue()
            residue.name, residue.seqid = "ALA", gemmi.SeqId(i, " ")
            atom = gemmi.Atom()
            atom.name, atom.element, atom.pos = "CA", gemmi.Element("C"), gemmi.Position(*point)
            residue.add_atom(atom)
            chain.add_residue(residue)
        model.add_chain(chain)
    structure = gemmi.Structure()
    structure.add_model(model)
    return structure.make_pdb_string()


@unittest.skipUnless(importlib.util.find_spec("gemmi") and importlib.util.find_spec("Bio"), "Scientific dependencies")
class OcclusionTests(unittest.TestCase):
    def setUp(self):
        self.x = [[0, 0, 0], [2, 0, 0], [0, 2, 0]]
        self.y = [[0, 0, 3], [2, 0, 3], [0, 2, 3]]
        self.b = [[4, 1, 1], [5, 2, 1], [4, 2, 2]]
        ref = coordinates(dict(X=self.x, Y=self.y, P=[[1, 1, 1]], R=self.b))
        self.references = [dict(id="fixture-receptor", coordinates=ref,
            sequences=dict(X="AAA", Y="AAA", P="A", R="AAA"), sha256=hashlib.sha256(ref.encode()).hexdigest())]
        self.sequences = dict(Q="AAA", W="AAA", Z="AAA")
        self.recipe = dict(fit_chains=dict(X="Q", Y="W"), anchor_chains=["P"],
                           binder_chains=["Z"], receptor_chains=["R"], anchor_radius_angstrom=12,
                           fit_rmsd_max_angstrom=1, collision_angstrom=2.5)
        self.samples = {str(i): coordinates(dict(Q=self.x, W=self.y, Z=self.b)) for i in range(3)}

    def assess(self, samples=None):
        return assess_occlusion(samples if samples is not None else self.samples, self.references,
                                expected_samples=["0", "1", "2"], sequences=self.sequences, recipe=self.recipe)

    def test_roles_not_chain_letters_and_rigid_invariance(self):
        result = self.assess()
        self.assertEqual((result["decision"], result["passing_comparisons"]), ("eligible", 3))
        rotated = {str(i): coordinates({c: [[-p[1] + 20, p[0] - 30, p[2] + 10] for p in coords]
                   for c, coords in dict(Q=self.x, W=self.y, Z=self.b).items()}) for i in range(3)}
        transformed = self.assess(rotated)
        self.assertEqual(transformed["decision"], "eligible")
        self.assertAlmostEqual(result["comparisons"][0]["minimum_distance_angstrom"],
                               transformed["comparisons"][0]["minimum_distance_angstrom"], places=5)

    def test_miss_then_missing_sample_holds_complete_denominator(self):
        self.samples["0"] = coordinates(dict(Q=self.x, W=self.y, Z=[[x + 100, y, z] for x, y, z in self.b]))
        self.assertEqual(self.assess()["decision"], "reject")
        del self.samples["2"]
        result = self.assess()
        self.assertEqual((result["decision"], result["valid_comparisons"], result["expected_comparisons"]), ("hold", 2, 3))

    def test_wrong_sequence_reference_hash_and_missing_ca_hold(self):
        self.sequences["Q"] = "CCC"
        self.assertEqual(self.assess()["decision"], "hold")
        self.sequences["Q"] = "AAA"
        self.references[0]["sha256"] = "wrong"
        self.assertEqual(self.assess()["decision"], "hold")
        self.references[0]["sha256"] = hashlib.sha256(self.references[0]["coordinates"].encode()).hexdigest()
        self.samples["0"] = self.samples["0"].replace(" CA ", " N  ", 1)
        self.assertEqual(self.assess()["decision"], "hold")

    def test_inclusive_unrounded_cutoffs_and_all_fit_roles(self):
        rows = self.assess()["comparisons"]
        rows[0].update(minimum_distance_angstrom=2.5, fit_rmsd_angstrom=1.0)
        self.assertEqual(decide_comparisons(rows, self.recipe)["decision"], "eligible")
        rows[0]["minimum_distance_angstrom"] = math.nextafter(2.5, 3)
        self.assertEqual(decide_comparisons(rows, self.recipe)["decision"], "reject")
        rows[0]["fit_rmsd_angstrom"] = math.nextafter(1.0, 2)
        self.assertEqual(decide_comparisons(rows, self.recipe)["decision"], "hold")
        rows = self.assess()["comparisons"]
        rows[0]["correspondence"] = [m for m in rows[0]["correspondence"] if m["reference_chain"] == "X"]
        self.assertEqual(decide_comparisons(rows, self.recipe)["decision"], "hold")
        rows = self.assess()["comparisons"]
        rows[0]["correspondence"][0]["predicted_aa"] = "GLY"
        self.assertEqual(decide_comparisons(rows, self.recipe)["decision"], "hold")


@unittest.skipUnless(importlib.util.find_spec("gemmi"), "Scientific dependencies")
class PaeTests(unittest.TestCase):
    def test_hand_calculation_token_permutation_and_invalid_maps(self):
        import numpy as np
        text = coordinates(dict(Z=[[0, 0, 0], [1, 0, 0]], Q=[[0, 1, 0], [1, 1, 0]]))
        seq = dict(Z="AA", Q="AA")
        tokens = structure_tokens(text, seq)
        matrix = np.array([[0, 0, 2, 4], [0, 0, 6, 8], [10, 12, 0, 0], [14, 16, 0, 0]], dtype=float)
        kw = dict(sequences=seq, token_order=tokens, region=[("Z", "1"), ("Z", "2")], binder_chains=["Q"])
        self.assertEqual(region_binder_pae(text, matrix, **kw)["value"], 9)
        order = [2, 0, 3, 1]
        kw["token_order"] = [tokens[i] for i in order]
        self.assertEqual(region_binder_pae(text, matrix[np.ix_(order, order)], **kw)["value"], 9)
        kw["region"] = [("Z", "0")]
        with self.assertRaises(ValueError): region_binder_pae(text, matrix, **kw)
        kw["region"] = [("Z", "1")]
        kw["token_order"] = tokens
        matrix[0, 2] = float("nan")
        with self.assertRaises(ValueError): region_binder_pae(text, matrix, **kw)
        kw["token_order"] = tokens[:-1] + [tokens[0]]
        with self.assertRaises(ValueError): region_binder_pae(text, matrix, **kw)


class PanelTests(unittest.TestCase):
    def setUp(self):
        def row(key, backbone, values):
            return dict(id=key, backbone=backbone, eligibility="eligible",
                        scores={k: dict(value=v, model_version="fixture-1") for k, v in values.items()})
        self.rows = [row("a", 1, dict(on1=2, on2=3, off=8)), row("b", 1, dict(on1=2, on2=3, off=8)),
                     row("c", 2, dict(on1=2, on2=4, off=8)), row("d", 3, dict(on1=1, off=9))]

    def rank(self):
        return rank_panel(self.rows, intended=["on1", "on2"], off_targets=["off"], limit=2)

    def test_complete_panel_deterministic_tie_and_backbone_diversity(self):
        result = self.rank()
        self.assertEqual(result["ranked"], ["a", "b", "c"])
        self.assertEqual(result["selected"], ["a", "c"])
        self.assertEqual(result["candidates"][-1]["decision"], "hold")
        self.assertIsNone(result["candidates"][-1]["breadth_angstrom"])
        self.rows[0]["folding"] = dict(worst_rmsd_angstrom=100)
        self.assertEqual(self.rank()["ranked"], result["ranked"])  # no retrospective folding tie-break

    def test_mixed_versions_and_missing_panel_cannot_claim_a_rank(self):
        self.rows[0]["scores"]["on1"]["model_version"] = "different"
        self.assertEqual(self.rank()["ranked"], [])
        with self.assertRaises(ValueError): rank_panel(self.rows, intended=["on1"], off_targets=[], limit=2)
        self.rows[0]["scores"]["on1"]["model_version"] = "fixture-1"
        self.rows[0]["eligibility"] = "reject"
        self.assertEqual(self.rank()["candidates"][0]["decision"], "reject")


if __name__ == "__main__":
    unittest.main()

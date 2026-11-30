"""Independent geometric checks of the extracted binder-alone calculation."""

import copy
import importlib.util
import unittest

from binder_studio.folding import assess_folds


@unittest.skipUnless(importlib.util.find_spec("gemmi"), "Optional scientific dependency")
class FoldingTests(unittest.TestCase):
    def setUp(self):
        import gemmi

        self.gemmi = gemmi
        self.sequence = "AGST"
        self.coords = [(0, 0, 0), (4, 0, 0), (1, 3, 0), (1, 1, 5)]
        self.design = self.structure("D", self.coords)

    def structure(self, chain_name, coords, names=("ALA", "GLY", "SER", "THR")):
        g = self.gemmi
        s, model, chain = g.Structure(), g.Model("1"), g.Chain(chain_name)
        for i, ((x, y, z), name) in enumerate(zip(coords, names)):
            residue, atom = g.Residue(), g.Atom()
            residue.name, residue.seqid = name, g.SeqId(i + 11, " ")
            atom.name, atom.element, atom.pos = "CA", g.Element("C"), g.Position(x, y, z)
            residue.add_atom(atom)
            chain.add_residue(residue)
        model.add_chain(chain)
        s.add_model(model)
        return s.make_mmcif_document().as_string()

    def sample(self, index=1, coords=None, chain="X"):
        return dict(sample=index, cif=self.structure(chain, coords or self.coords),
                    metrics=dict(complex_plddt=0.8, ptm=0.7))

    def assess(self, samples, count=1):
        return assess_folds(self.design, self.sequence, samples,
                            reference_chain="D", predicted_chain="X", expected_samples=count)

    def test_rigid_transform_chain_names_and_full_residue_fit(self):
        rotated = [(-y + 20, x - 30, z + 10) for x, y, z in self.coords]
        result = self.assess([self.sample(coords=rotated)])
        self.assertEqual(result["status"], "complete")
        self.assertLess(result["worst_rmsd_angstrom"], 1e-6)
        for actual, expected in zip(result["samples"][0]["aligned_coordinates"], self.coords):
            for x, y in zip(actual, expected):
                self.assertAlmostEqual(x, y, places=6)

    def test_worst_sample_not_best_is_retained_without_threshold(self):
        bent = [*self.coords[:-1], (1, 1, 15)]
        result = self.assess([self.sample(), self.sample(2, bent)], count=2)
        self.assertGreater(result["worst_rmsd_angstrom"], 2)
        self.assertEqual(result["worst_rmsd_angstrom"], result["samples"][1]["ca_rmsd_angstrom"])
        self.assertEqual(result["status"], "complete")  # measurement, not biological success

    def test_missing_or_invalid_sample_holds_summary(self):
        valid = self.sample()
        invalid = self.sample(2)
        invalid["metrics"]["ptm"] = float("nan")
        result = self.assess([valid, invalid], count=3)
        self.assertEqual([s["status"] for s in result["samples"]], ["complete", "invalid", "missing"])
        self.assertEqual(result["status"], "hold")
        self.assertIsNone(result["worst_rmsd_angstrom"])

    def test_wrong_sequence_chain_missing_ca_and_extra_model_hold(self):
        g = self.gemmi
        mutations = []
        for kind in ("sequence", "atom", "model", "chain"):
            sample = self.sample()
            model = g.read_structure_string(sample["cif"])
            if kind == "sequence": model[0][0][0].name = "VAL"
            if kind == "atom": del model[0][0][0][0]
            if kind == "model": model.add_model(model[0].clone())
            if kind == "chain": model[0][0].name = "Other"
            sample["cif"] = model.make_mmcif_document().as_string()
            mutations.append(sample)
        for sample in mutations:
            with self.subTest(cif=sample["cif"][:30]):
                result = self.assess([sample])
                self.assertEqual(result["status"], "hold")
                self.assertEqual(result["samples"][0]["status"], "invalid")

    def test_duplicate_sample_and_reference_length_rejected_no_mutation(self):
        sample = self.sample()
        original = copy.deepcopy(sample)
        with self.assertRaises(ValueError): self.assess([sample, sample], count=2)
        with self.assertRaises(ValueError):
            assess_folds(self.design, "AGS", [sample], reference_chain="D",
                         predicted_chain="X", expected_samples=1)
        self.assertEqual(sample, original)

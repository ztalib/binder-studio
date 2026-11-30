"""Viewer geometry preserves residue mapping and never mutates saved evidence."""

import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from binder_studio.live import LiveRuns
from binder_studio.reference import prepare_reference
from binder_studio.structures import candidate_view
from binder_studio.review_data import candidate_inspections
from binder_studio.providers import contact_geometry

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(
    importlib.util.find_spec("gemmi"), "Optional scientific dependency"
)
class StructureTests(unittest.TestCase):
    def test_alignment_mapping_provenance_and_invalid_candidate(self):
        import gemmi

        protocol = json.loads((ROOT / "examples/mbp/reference-test.json").read_text())
        native, target, mapping = prepare_reference(
            (ROOT / "examples/mbp/1svx.pdb").read_text(), protocol
        )
        with tempfile.TemporaryDirectory() as temp:
            runs = LiveRuns(temp)
            key = "c" * 32
            folder = runs.folder(key)
            (folder / "sample").mkdir(parents=True)
            (folder / "reference").mkdir()
            (folder / "target.pdb").write_text(target)
            (folder / "reference/designed-complex.pdb").write_text(native)
            shifted = gemmi.read_pdb_string(native)
            transform = gemmi.Transform()
            transform.vec.fromlist([80, -50, 20])
            shifted[0].transform_pos_and_adp(transform)
            for chain in shifted[0]:
                for index, residue in enumerate(chain):
                    residue.seqid = gemmi.SeqId(index + 1, " ")
            shifted.make_mmcif_document().write_file(
                str(folder / "sample/predicted.cif")
            )
            before = (folder / "sample/predicted.cif").read_bytes()
            runs.write(
                dict(
                    id=key,
                    kind="reference_control",
                    settings=dict(chain="B", hotspots=["137"]),
                    candidates=[
                        dict(
                            id="sample",
                            status="predicted",
                            backbone="reference",
                            sequence=next(
                                m["sequence"]
                                for m in mapping
                                if m["role"] == "reference"
                            ),
                        )
                    ],
                )
            )
            view = candidate_view(runs, key, "sample")
            self.assertLess(view["target_alignment_rmsd_angstrom"], 0.001)
            self.assertEqual(
                [len(t["residues"]) for t in view["traces"]], [369, 157, 157]
            )
            marked = [
                r["source_residue"]
                for r in view["traces"][0]["residues"]
                if r["hotspot"]
            ]
            self.assertEqual(marked, ["137"])
            self.assertEqual(
                next(
                    r["residue"] for r in view["traces"][0]["residues"] if r["hotspot"]
                ),
                "133",
            )
            for predicted, reference in zip(
                view["traces"][1]["residues"], view["traces"][2]["residues"]
            ):
                for x, y in zip(predicted["xyz"], reference["xyz"]):
                    self.assertAlmostEqual(x, y, places=3)
            self.assertEqual(
                hashlib.sha256(before).hexdigest(), view["coordinate_sha256"]
            )
            self.assertEqual(before, (folder / "sample/predicted.cif").read_bytes())
            with self.assertRaises(ValueError):
                candidate_view(runs, key, "../sample")
            state = runs.get(key)
            state["kind"] = "design"
            state["policy"] = {"contact_angstrom": 5}
            state["candidates"][0]["assessment"] = "saved grade"
            receipt = candidate_inspections(runs, [state])[key + ":sample"]
            self.assertTrue(receipt["available"])
            self.assertEqual(
                receipt["prediction_sha256"], hashlib.sha256(before).hexdigest()
            )
            self.assertLess(receipt["hotspot_distances_angstrom"]["137"], 5)
            receipt["hotspot_distances_angstrom"]["137"] = -1
            cached = candidate_inspections(runs, [state])[key + ":sample"]
            self.assertGreater(cached["hotspot_distances_angstrom"]["137"], 0)
            self.assertEqual(before, (folder / "sample/predicted.cif").read_bytes())
            for residue in shifted[0]["A"]:
                for atom in residue:
                    atom.pos.x += 100
            shifted.make_mmcif_document().write_file(
                str(folder / "sample/predicted.cif")
            )
            moved = candidate_inspections(runs, [state])[key + ":sample"]
            self.assertGreater(moved["hotspot_distances_angstrom"]["137"], 50)
            self.assertNotEqual(moved["prediction_sha256"], cached["prediction_sha256"])
            self.assertEqual(state["candidates"][0]["assessment"], "saved grade")
            state["candidates"][0]["sequence"] = "INVALID"
            self.assertFalse(
                candidate_inspections(runs, [state])[key + ":sample"]["available"]
            )

    def test_contact_cutoff_uses_heavy_atoms_and_source_numbering(self):
        import gemmi

        def chain(name, rows):
            result = gemmi.Chain(name)
            for number, coords in rows:
                residue = gemmi.Residue()
                residue.name = "ALA"
                residue.seqid = gemmi.SeqId(number, " ")
                for element, x in coords:
                    atom = gemmi.Atom()
                    atom.name = element
                    atom.element = gemmi.Element(element)
                    atom.pos = gemmi.Position(x, 0, 0)
                    residue.add_atom(atom)
                result.add_residue(residue)
            return result

        binder = chain("A", [(1, [("C", 0), ("H", 5)])])
        predicted = chain("B", [(1, [("C", 5)]), (2, [("C", 5.01), ("H", 0)])])
        source = chain("T", [(137, [("C", 0)]), (200, [("C", 0)])])
        measured = contact_geometry(binder, predicted, source, ["137", "200"], 5)
        self.assertEqual(measured["hotspot_hits"], ["137"])
        self.assertEqual(
            measured["hotspot_distances_angstrom"], {"137": 5.0, "200": 5.01}
        )
        with self.assertRaises(ValueError):
            contact_geometry(binder, predicted, chain("T", []), ["137"], 5)

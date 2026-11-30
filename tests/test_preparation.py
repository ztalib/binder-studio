"""Protect construct, chain and hotspot identity during design-input export."""

import copy
from pathlib import Path
import tempfile
import unittest

from binder_studio.campaign import Campaigns, Conflict
from binder_studio.evidence import load_case


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Campaigns(Path(self.temp.name) / "db")
        self.case, self.assets = load_case("examples/mbp/case.json")
        self.state = self.store.create(
            self.case, dict(rounds=2, requests=3, seconds=60), self.assets
        )
        self.key = self.state["id"]
        self.store.command(self.key, self.state["version"], "bounded")
        for _ in range(4):
            self.state = self.store.step(self.key)
        self.settings = copy.deepcopy(self.case["design_defaults"])

    def test_target_only_export_and_duplicate_preparation(self):
        state = self.store.prepare(self.key, self.state["version"], self.settings)
        plan = state["preparations"][0]
        text = self.store.target_input(self.key, plan["id"])
        self.assertEqual(
            set(l[21] for l in text.splitlines() if l.startswith("ATOM")), {"B"}
        )
        self.assertEqual(
            (
                plan["target_residues"],
                plan["sequence_slots"],
                plan["provider_submissions"],
            ),
            (369, 40, 0),
        )
        again = self.store.prepare(self.key, state["version"], self.settings)
        self.assertEqual(again, state)
        self.assertEqual(again["evidence"], self.state["evidence"])
        with self.assertRaises(Conflict):
            self.store.prepare(self.key, self.state["version"], self.settings)

    def test_wrong_chain_absent_hotspots_invalid_limits(self):
        for change in (
            {"chain": "A"},
            {"hotspots": ["79"]},
            {"first_residue": 150},
            {"last_residue": 130},
            {"seed": -1},
            {"backbones": 0},
            {"binder_min_length": 101},
            {"max_cost_usd": float("nan")},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.store.prepare(
                    self.key, self.state["version"], dict(self.settings, **change)
                )
        self.assertNotIn("preparations", self.store.get(self.key))

    def test_temperature_changes_preparation_identity_and_is_bounded(self):
        first = self.store.prepare(
            self.key,
            self.state["version"],
            dict(self.settings, sampling_temperature=0.1),
        )
        second = self.store.prepare(
            self.key, first["version"], dict(self.settings, sampling_temperature=0.2)
        )
        self.assertNotEqual(
            first["preparations"][-1]["id"], second["preparations"][-1]["id"]
        )
        for temperature in (0, 1.1, float("nan"), True):
            with self.assertRaises(ValueError):
                self.store.prepare(
                    self.key,
                    second["version"],
                    dict(self.settings, sampling_temperature=temperature),
                )

    def test_changed_plan_preserves_prior_input(self):
        first = self.store.prepare(self.key, self.state["version"], self.settings)
        second = self.store.prepare(
            self.key,
            first["version"],
            dict(self.settings, hotspots=["137"], backbones=2),
        )
        self.assertEqual(len(second["preparations"]), 2)
        self.assertNotEqual(*[p["id"] for p in second["preparations"]])
        for plan in second["preparations"]:
            self.assertTrue(
                self.store.target_input(self.key, plan["id"]).endswith("END\n")
            )


if __name__ == "__main__":
    unittest.main()

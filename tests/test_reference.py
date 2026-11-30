"""Known-pair controls keep the approved allowance and score withheld geometry."""

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from binder_studio.live import LiveRuns
from binder_studio.reference import create_control, prepare_reference, score_dockq
from binder_studio import providers
from test_live import FakeProviders

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = json.loads((ROOT / "examples/mbp/reference-test.json").read_text())


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.runs = LiveRuns(self.temp.name)
        self.parent = dict(
            id="a" * 32,
            campaign_id="campaign",
            created_at=time.time(),
            status="completed",
            deadline=time.time() + 3600,
            remote_requests=9,
            reserved_usd=0.4,
            nvidia_requests=5,
            boltz_requests=4,
            limits=dict(max_cost_usd=10, max_remote_requests=12),
            settings=dict(hotspots=["2"]),
            policy=dict(backbone_rmsd_max=2, minimum_hotspot_hits=1, iptm_min=0.6),
            events=[],
        )
        self.runs.folder(self.parent["id"]).mkdir()
        self.runs.write(self.parent)
        self.store = SimpleNamespace(
            _asset=lambda key: "fixture",
            get=lambda key: {
                "case": {"assets": [{"sha256": PROTOCOL["asset_sha256"]}]}
            },
        )
        self.fake = FakeProviders()

    def create(self, protocol=None):
        with (
            patch("binder_studio.reference.check_scorer"),
            patch(
                "binder_studio.reference.prepare_reference",
                return_value=(
                    "native fixture",
                    "target fixture",
                    [dict(role="reference", sequence="AAA")],
                ),
            ),
        ):
            return create_control(
                self.runs, self.store, self.parent["id"], protocol or PROTOCOL
            )

    def step(self, key, score=0.7):
        with (
            patch.object(providers, "json_request", self.fake.json_request),
            patch.object(providers, "target_sequence", return_value="AAA"),
            patch.object(providers, "score_prediction", self.fake.score_prediction),
            patch("binder_studio.reference.score_dockq", return_value={"dockq": score}),
        ):
            self.runs.step(key)
        return self.runs.get(key)

    def test_inherited_limits_idempotence_and_changed_protocol_rejected(self):
        before = self.runs.get(self.parent["id"])
        state = self.create()
        self.assertEqual((state["remote_requests"], state["reserved_usd"]), (9, 0.4))
        self.assertEqual(state["limits"]["max_cost_usd"], 10)
        self.assertLessEqual(state["deadline"], before["deadline"])
        self.assertLessEqual(state["deadline"], time.time() + 1800)
        self.assertEqual(state["id"], self.create()["id"])
        altered = dict(PROTOCOL, seeds=[1, 2, 3])
        with self.assertRaisesRegex(ValueError, "different control"):
            self.create(altered)
        self.assertEqual(before, self.runs.get(self.parent["id"]))

    def test_no_allowance_reset(self):
        for changes in (
            {"deadline": time.time() - 1},
            {"remote_requests": 10},
            {"reserved_usd": 10},
        ):
            state = dict(self.parent, **changes)
            self.runs.write(state)
            with self.assertRaises(ValueError):
                self.create()
        self.assertEqual(len(self.runs.list()), 1)

    def test_three_seeds_median_and_zero_new_jobs_on_replay(self):
        state = self.create()
        for score in [0.2, 0.7, 0.8]:
            self.step(state["id"], score)
            state = self.step(state["id"], score)
            self.assertEqual(state["status"], "running")
        state = self.step(state["id"])
        self.assertEqual(state["verdict"], "Reference pose recovered")
        self.assertEqual(state["median_dockq"], 0.7)
        self.assertEqual((state["remote_requests"], state["reserved_usd"]), (12, 1.0))
        submitted = [
            body
            for method, url, body in self.fake.calls
            if method == "POST" and url == self.fake.BOLTZ_URL
        ]
        self.assertEqual(
            [b["input"]["model_options"]["seed"] for b in submitted], [17, 23, 42]
        )
        self.assertEqual(len({b["idempotency_key"] for b in submitted}), 3)
        for body in submitted:
            self.assertNotIn("template", json.dumps(body))
            self.assertNotIn("constraint", json.dumps(body))
            self.assertNotIn("native fixture", json.dumps(body))
        calls = copy.deepcopy(self.fake.calls)
        self.step(state["id"])
        self.assertEqual(calls, self.fake.calls)
        self.assertEqual(state, self.runs.get(state["id"]))

    def test_lost_ack_keeps_seed_identity_and_reservation(self):
        state = self.create()
        original = self.fake.json_request

        def lost(method, url, **kwargs):
            result = original(method, url, **kwargs)
            if method == "POST" and url == self.fake.BOLTZ_URL:
                raise TimeoutError("Lost reply")
            return result

        self.fake.json_request = lost
        state = self.step(state["id"])
        self.assertEqual((state["remote_requests"], state["reserved_usd"]), (10, 0.6))
        self.runs.resume(state["id"])
        self.fake.json_request = original
        state = self.step(state["id"])
        self.assertEqual(
            (len(self.fake.remote), state["remote_requests"], state["reserved_usd"]),
            (1, 10, 0.6),
        )


@unittest.skipUnless(
    importlib.util.find_spec("gemmi") and importlib.util.find_spec("DockQ"),
    "Optional control/scientific dependencies",
)
class GeometryTests(unittest.TestCase):
    def test_declared_mapping_and_scoring_positive_and_displaced_control(self):
        import gemmi

        files = list((ROOT / "examples/mbp").rglob("*.pdb"))
        self.assertEqual(len(files), 1)
        native, target, mapping = prepare_reference(files[0].read_text(), PROTOCOL)
        self.assertEqual(
            [(m["role"], len(m["sequence"])) for m in mapping],
            [("reference", 157), ("target", 369)],
        )
        self.assertEqual(mapping[0]["source_residue_ids"][0], "12")
        self.assertEqual(mapping[1]["source_residue_ids"][-1], "373")
        self.assertEqual(len(gemmi.read_pdb_string(target)[0]), 1)
        with tempfile.TemporaryDirectory() as temp:
            reference = Path(temp) / "native.pdb"
            reference.write_text(native)
            self.assertAlmostEqual(
                score_dockq(reference, reference)["dockq"], 1, places=6
            )
            displaced = gemmi.read_pdb_string(native)
            for residue in displaced[0]["A"]:
                for atom in residue:
                    atom.pos.x += 100
            decoy = Path(temp) / "displaced.pdb"
            decoy.write_text(displaced.make_pdb_string())
            self.assertLess(score_dockq(decoy, reference)["dockq"], 0.05)

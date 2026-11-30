"""Matched controls retain protocol, all samples, cumulative limits and recovery."""

import copy
import hashlib
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
import importlib.util
from unittest.mock import patch

from binder_studio import case_spec, complexes, folding, matched_control, providers
from binder_studio.live import LiveRuns
from binder_studio.review import save
from test_case_spec import fixture_spec
from test_scientific_execution import ScienceFixture, protein_pdb


@unittest.skipUnless(
    all(importlib.util.find_spec(n) for n in ("gemmi", "numpy", "Bio", "scipy")),
    "Install the dev extra for scientific checks",
)
class MatchedControlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.live = LiveRuns(self.root)
        self.fake = ScienceFixture()
        self.spec = fixture_spec()
        self.target = protein_pdb(dict(Q=("AAA", self.fake.q)))
        self.native = protein_pdb(dict(X=("AAA", self.fake.b), Y=("AAA", self.fake.q)))
        sha = hashlib.sha256(self.native.encode()).hexdigest()
        self.spec["target_sha256"] = hashlib.sha256(self.target.encode()).hexdigest()
        self.protocol = dict(
            asset_sha256=sha,
            reference=dict(chain="X", first=1, last=3, residues=3),
            target=dict(chain="Y", first=1, last=3, residues=3),
            max_seconds=600,
            max_additional_cost_usd=1,
            median_dockq_min=0.49,
        )
        self.store = SimpleNamespace(
            get=lambda _: dict(case=dict(assets=[dict(sha256=sha)])),
            _asset=lambda _: self.native,
        )
        self.agent_path = self.root / "agent.json"
        save(
            self.agent_path,
            dict(
                profile=dict(max_total_cost_usd=10, max_agent_cost_usd=2),
                compute_request_limit=30,
            ),
        )
        self.agents = SimpleNamespace(
            path=lambda _: self.agent_path,
            get=lambda _: json.loads(self.agent_path.read_text()),
            total_allowance=lambda _: (10, 3),
        )
        self.parent = dict(
            id="a" * 32,
            campaign_id="fixture",
            status="awaiting_review",
            created_at=time.time(),
            science_spec=case_spec.snapshot(self.spec),
            reserved_usd=4.5,
            remote_requests=30,
            nvidia_requests=6,
            boltz_requests=24,
            settings=dict(chain="Q", hotspots=["2"]),
            policy=dict(backbone_rmsd_max=2, minimum_hotspot_hits=1, iptm_min=0.6),
            limits=dict(max_cost_usd=9, max_remote_requests=30),
            events=[],
        )
        self.live.folder(self.parent["id"]).mkdir()
        (self.live.folder(self.parent["id"]) / "target.pdb").write_text(self.target)
        self.live.write(self.parent)

    def create(self):
        with patch("binder_studio.reference.check_scorer"):
            return matched_control.create(
                self.live,
                self.store,
                self.agents,
                "fixture",
                self.parent["id"],
                self.protocol,
                "Explicit fixture authorization",
            )

    def step(self, key):
        with (
            patch.object(providers, "json_request", self.fake.request),
            patch("binder_studio.reference.score_dockq", return_value=dict(dockq=0.8)),
        ):
            self.live.step(key)
        return self.live.get(key)

    def test_two_matched_requests_all_samples_no_generation_and_replay(self):
        state = self.create()
        self.assertEqual(state["limits"]["max_cost_usd"], 5)  # 10 - 3 AF3 - 2 AI
        self.assertEqual(state["limits"]["max_remote_requests"], 32)
        self.assertEqual(
            (self.live.folder(state["id"]) / "target.pdb").read_text(), self.target
        )
        self.assertEqual(state["science_spec"], self.parent["science_spec"])
        for _ in range(8):
            state = self.step(state["id"])
            if state["status"] != "running":
                break
        self.assertEqual(state["status"], "completed", state.get("reason"))
        candidate = state["candidates"][0]
        self.assertEqual(len(candidate["folding"]["samples"]), 3)
        self.assertEqual(len(candidate["complex"]["samples"]), 3)
        self.assertEqual(len(candidate["reference_comparisons"]), 3)
        self.assertEqual(
            candidate["scientific_assessment"]["stages"][0]["role"], "reference"
        )
        expected = [
            folding.prediction_body("AAA", self.spec["fold"]),
            complexes.prediction_body(
                dict(Q="AAA"), "AAA", binder_chain="Z", protocol=self.spec["complex"]
            ),
        ]
        actual = [
            dict(b)
            for m, u, b in self.fake.calls
            if m == "POST" and u == providers.BOLTZ_URL
        ]
        for b in actual:
            b.pop("idempotency_key")
        self.assertEqual(actual, expected)
        self.assertEqual((state["remote_requests"], state["reserved_usd"]), (32, 4.54))
        calls = copy.deepcopy(self.fake.calls)
        self.assertEqual(self.create(), state)
        self.step(state["id"])
        self.assertEqual(calls, self.fake.calls)

    def test_crash_after_grant_does_not_renew_deadline_or_allowance(self):
        with patch.object(self.live, "write", side_effect=OSError("fixture crash")):
            with self.assertRaises(OSError):
                self.create()
        before = self.agent_path.read_text()
        state = self.create()
        self.assertEqual(before, self.agent_path.read_text())
        self.assertEqual(
            state["deadline"],
            json.loads(before)["control_authorizations"][0]["deadline"],
        )

    def test_bad_construct_and_exhausted_budget_create_no_grant(self):
        self.protocol["target"]["residues"] = 2
        with self.assertRaisesRegex(ValueError, "length"):
            self.create()
        self.assertNotIn("control_authorizations", self.agents.get("fixture"))
        self.protocol["target"]["residues"] = 3
        self.agents.total_allowance = lambda _: (10, 4)
        with self.assertRaisesRegex(ValueError, "commitments"):
            self.create()

    def test_lost_ack_and_interrupted_download_do_not_resubmit_paid_work(self):
        state = self.create()
        original = self.fake.request
        lost = [True]

        def request(method, url, **kwargs):
            reply = original(method, url, **kwargs)
            if method == "POST" and url == providers.BOLTZ_URL and lost[0]:
                lost[0] = False
                raise TimeoutError("lost reply after acceptance")
            return reply

        self.fake.request = request
        state = self.step(state["id"])
        self.assertEqual(state["status"], "blocked")
        self.live.resume(state["id"])
        self.step(state["id"])
        self.fake.fail_download = True
        state = self.step(state["id"])
        self.assertEqual(state["status"], "blocked")
        self.live.resume(state["id"])
        for _ in range(8):
            state = self.step(state["id"])
            if state["status"] != "running":
                break
        self.assertEqual(state["status"], "completed", state["reason"])
        self.assertEqual(len(self.fake.jobs), 2)
        self.assertEqual(state["remote_requests"], 32)

    def test_missing_complex_sample_blocks_instead_of_reporting_success(self):
        state = self.create()
        self.fake.missing_sample = True
        for _ in range(8):
            state = self.step(state["id"])
            if state["status"] != "running":
                break
        self.assertEqual(state["status"], "blocked")
        self.assertNotIn("reference_comparisons", state["candidates"][0])

    def test_expired_grant_does_not_submit_or_extend(self):
        with patch.object(self.live, "write", side_effect=OSError("fixture crash")):
            with self.assertRaises(OSError):
                self.create()
        agent = self.agents.get("fixture")
        agent["control_authorizations"][0]["deadline"] = time.time() - 1
        save(self.agent_path, agent)
        with self.assertRaisesRegex(ValueError, "expired"):
            self.create()
        self.assertEqual(self.agents.get("fixture"), agent)

    def test_quote_exceeding_remaining_cap_never_submits(self):
        state = self.create()
        original = self.fake.request

        def request(method, url, **kwargs):
            if url.endswith("estimate-cost"):
                return SimpleNamespace(json=lambda: dict(estimated_cost_usd=1))
            return original(method, url, **kwargs)

        self.fake.request = request
        state = self.step(state["id"])
        self.assertEqual(state["status"], "blocked")
        self.assertEqual(state["remote_requests"], 30)
        self.assertEqual(len(self.fake.jobs), 0)

    def test_corrupted_saved_sample_blocks_final_scoring(self):
        state = self.create()
        for _ in range(4):
            state = self.step(state["id"])
        (self.live.folder(state["id"]) / "known-reference/sample-1.cif").write_text(
            "corrupted fixture"
        )
        state = self.step(state["id"])
        self.assertEqual(state["status"], "blocked")
        self.assertIn("integrity", state["reason"])
        self.assertNotIn("reference_comparisons", state["candidates"][0])

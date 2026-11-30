"""Fold jobs reuse the existing reservations and lost-acknowledgement lifecycle."""

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from binder_studio.live import LiveRuns
from binder_studio import providers
import test_folding


@unittest.skipUnless(importlib.util.find_spec("gemmi"), "Optional scientific dependency")
class FoldExecutionTests(unittest.TestCase):
    def setUp(self):
        helper = test_folding.FoldingTests()
        helper.setUp()
        self.coords = helper.structure("A", helper.coords)
        self.sequence = helper.sequence
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.live = LiveRuns(self.temp.name)
        store = SimpleNamespace(get=lambda key: {"preparations": [{"id": "p", "settings": {"seed": 1, "hotspots": ["1"]}}]},
                                target_input=lambda *args: "fixture target")
        self.protocol = dict(model="fixture-fold-model", samples=3, chain_id="A",
                             model_options=dict(recycling_steps=3, sampling_steps=50, step_scale=1.638))
        with patch.object(providers, "mpnn_location"), patch.dict("os.environ", NVIDIA_API_KEY="fixture", BOLTZ_API_KEY="fixture"):
            state = self.live.create(store, "campaign", "p", max_cost_usd=1, backbones=1,
                                     sequences=1, max_rounds=1, fold_protocol=self.protocol)
        self.key = state["id"]
        self.folder = self.live.folder(self.key)
        (self.folder / "backbone-1").mkdir()
        (self.folder / "backbone-1/designed-complex.pdb").write_text(self.coords)
        state["jobs"][0].update(status="completed", geometry={"binder_chain": "A"})
        state["jobs"].append(dict(id="c-fold", candidate_id="c", kind="fold", status="planned", backbone="backbone-1", round=1))
        state["candidates"] = [dict(id="c", sequence=self.sequence, backbone="backbone-1", round=1, status="awaiting_prediction")]
        self.live.write(state)
        self.calls, self.submissions = [], {}
        self.fail_post, self.fail_download = False, False
        self.return_samples = 3

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, copy.deepcopy(kwargs.get("body"))))
        if url.endswith("estimate-cost"):
            return SimpleNamespace(json=lambda: {"estimated_cost_usd": 0.1})
        if method == "POST":
            key = kwargs["body"]["idempotency_key"]
            self.submissions.setdefault(key, "fixture-1")
            if self.fail_post:
                self.fail_post = False
                raise TimeoutError("Fixture: lost accepted reply")
            return SimpleNamespace(json=lambda: {"id": self.submissions[key]})
        if url.startswith(providers.BOLTZ_URL):
            return SimpleNamespace(json=lambda: dict(id="fixture-1", model=self.protocol["model"],
                version="fixture", status="succeeded", livemode=True, output={"all_sample_results": [
                    dict(structure={"url": f"https://fixture.invalid/{i}"}, metrics={"complex_plddt": 0.9, "ptm": 0.8})
                    for i in range(self.return_samples)]}))
        if self.fail_download and url.endswith("/1"):
            self.fail_download = False
            raise TimeoutError("Fixture: download interrupted")
        return SimpleNamespace(text=self.coords)

    def step(self):
        with patch.object(providers, "json_request", self.request):
            self.live.step(self.key)
        return self.live.get(self.key)

    def test_three_samples_persist_one_submission_and_replay_needs_no_network(self):
        self.assertEqual(self.live.get(self.key)["limits"]["max_remote_requests"], 3)
        self.step()
        state = self.step()
        fold = state["candidates"][0]["folding"]
        self.assertEqual((fold["status"], fold["completed_samples"]), ("complete", 3))
        self.assertLess(fold["worst_rmsd_angstrom"], 1e-6)
        self.assertEqual((state["remote_requests"], state["reserved_usd"]), (1, 0.2))
        before = len(self.calls)
        state = self.step()
        self.assertEqual(state["status"], "awaiting_review")
        self.assertEqual(len(self.calls), before)
        self.assertEqual(json.loads((self.folder / "c-fold/assessment.json").read_text()), fold)

    def test_lost_reply_reuses_key_reservation_and_deadline(self):
        self.fail_post = True
        state = self.step()
        self.assertEqual(state["status"], "blocked")
        deadline = state["deadline"]
        self.live = LiveRuns(self.temp.name)  # process restart
        self.live.resume(self.key)
        self.step()
        state = self.step()
        self.assertEqual(len(self.submissions), 1)
        self.assertEqual((state["remote_requests"], state["reserved_usd"], state["deadline"]), (1, 0.2, deadline))
        posts = [body for method, url, body in self.calls if method == "POST" and url == providers.BOLTZ_URL]
        self.assertEqual(posts[0], posts[1])

    def test_download_recovery_retains_samples_and_does_not_resubmit(self):
        self.step()
        self.fail_download = True
        self.assertEqual(self.step()["status"], "blocked")
        self.live.resume(self.key)
        self.assertEqual(self.step()["candidates"][0]["folding"]["status"], "complete")
        self.assertEqual(sum(url == "https://fixture.invalid/0" for _, url, _ in self.calls), 1)
        self.assertEqual(len(self.submissions), 1)

    def test_partial_provider_result_is_a_hold_not_a_partial_pass(self):
        self.return_samples = 2
        self.step()
        state = self.step()
        self.assertEqual(state["status"], "blocked")
        fold = state["candidates"][0]["folding"]
        self.assertEqual(fold["status"], "hold")
        self.assertEqual(fold["samples"][-1]["status"], "missing")
        self.assertIsNone(fold["worst_rmsd_angstrom"])

    def test_cost_stop_and_changed_protocol_cannot_expand_work(self):
        state = self.live.get(self.key)
        state["limits"]["max_cost_usd"] = 0.1
        self.live.write(state)
        self.assertEqual(self.step()["status"], "blocked")
        self.assertEqual(self.submissions, {})
        state = self.live.get(self.key)
        state["limits"]["max_cost_usd"] = 1
        self.live.write(state)
        self.live.resume(self.key)
        self.step()
        state = self.live.get(self.key)
        state["fold_protocol"]["samples"] = 2
        self.live.write(state)
        self.assertIn("changed after reservation", self.step()["reason"])
        self.live.stop(self.key)
        with self.assertRaises(ValueError): self.live.resume(self.key)

"""Exercise real-run orchestration with explicit fake providers and lost replies."""

import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from binder_studio.live import LiveRuns
from binder_studio import providers


class FakeProviders:
    NVIDIA_URL = providers.NVIDIA_URL
    BOLTZ_URL = providers.BOLTZ_URL
    generation_body = staticmethod(lambda *args: {"input": "fixture"})
    target_sequence = staticmethod(lambda *args: "AAA")
    prediction_body = staticmethod(
        lambda *args: {"model": "boltz-2.1", "input": {"entities": []}}
    )
    prepare_generated = staticmethod(lambda *args: {"binder_length": 3})
    design_sequences = staticmethod(
        lambda pdb, folder, count, seed: [{"sequence": "AAA"} for _ in range(count)]
    )
    score_prediction = staticmethod(
        lambda *args: {"binder_backbone_rmsd_angstrom": 1.0, "hotspot_hits": ["2"]}
    )

    def __init__(self):
        self.calls = []
        self.remote = {}

    def json_request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs.get("body")))
        if url == self.NVIDIA_URL:
            return SimpleNamespace(
                status_code=200, json=lambda: {"output_pdb": "fixture coordinates"}
            )
        if url.endswith("estimate-cost"):
            return SimpleNamespace(json=lambda: {"estimated_cost_usd": "0.10"})
        if url == self.BOLTZ_URL:
            key = kwargs["body"]["idempotency_key"]
            identity = self.remote.setdefault(
                key, "prediction-" + str(len(self.remote))
            )
            return SimpleNamespace(json=lambda: {"id": identity, "status": "pending"})
        if url.startswith(self.BOLTZ_URL + "/"):
            return SimpleNamespace(
                json=lambda: {
                    "id": url.rsplit("/", 1)[1],
                    "status": "succeeded",
                    "livemode": True,
                    "output": {
                        "all_sample_results": [
                            {
                                "metrics": {"iptm": 0.7},
                                "structure": {"url": "https://example.org/output"},
                            }
                        ]
                    },
                }
            )
        return SimpleNamespace(text="fake CIF")


class LiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.runs = LiveRuns(self.temp.name)
        store = SimpleNamespace(
            get=lambda key: {
                "preparations": [
                    {"id": "prepared", "settings": {"seed": 17, "hotspots": ["2"]}}
                ]
            },
            target_input=lambda *args: "fixture target",
        )
        with (
            patch.object(providers, "mpnn_location"),
            patch.dict(
                "os.environ", {"NVIDIA_API_KEY": "fixture", "BOLTZ_API_KEY": "fixture"}
            ),
        ):
            self.state = self.runs.create(
                store, "campaign", "prepared", max_cost_usd=1, backbones=1, sequences=1
            )
        self.key = self.state["id"]
        self.fake = FakeProviders()

    def step(self):
        with (
            patch("binder_studio.providers.json_request", self.fake.json_request),
            patch("binder_studio.providers.generation_body", self.fake.generation_body),
            patch(
                "binder_studio.providers.prepare_generated", self.fake.prepare_generated
            ),
            patch(
                "binder_studio.providers.design_sequences", self.fake.design_sequences
            ),
            patch("binder_studio.providers.target_sequence", self.fake.target_sequence),
            patch("binder_studio.providers.prediction_body", self.fake.prediction_body),
            patch(
                "binder_studio.providers.score_prediction", self.fake.score_prediction
            ),
        ):
            self.runs.step(self.key)
        return self.runs.get(self.key)

    def test_real_turn_contract_then_one_bounded_child(self):
        for _ in range(6):
            state = self.step()
        self.assertEqual(state["status"], "awaiting_review")
        self.assertEqual((state["remote_requests"], state["reserved_usd"]), (2, 0.2))
        self.runs.recommend(
            self.key,
            rationale="Fixture evidence requires another backbone.",
            action="more_backbones",
            count=1,
        )
        self.runs.accept(self.key, self.runs.get(self.key)["recommendations"][-1]["id"])
        for _ in range(6):
            state = self.step()
        self.assertEqual(
            (state["round"], len(state["candidates"]), len(self.fake.remote)), (2, 2, 1)
        )
        self.assertEqual(state["reserved_usd"], 0.4)
        self.runs.recommend(
            self.key, rationale="Round cap reached.", action="more_backbones", count=1
        )
        with self.assertRaises(ValueError):
            self.runs.accept(
                self.key, self.runs.get(self.key)["recommendations"][-1]["id"]
            )

    def test_reviewed_sampling_temperature_reaches_sequence_design(self):
        state = self.runs.get(self.key)
        state["settings"]["sampling_temperature"] = 0.37
        self.runs.write(state)
        original = self.fake.design_sequences
        with patch.object(
            self.fake,
            "design_sequences",
            side_effect=lambda *args, **kwargs: original(*args),
        ) as sequence:
            for _ in range(6):
                result = self.step()
        self.assertEqual(result["status"], "awaiting_review")
        self.assertEqual(sequence.call_args.kwargs, {"temperature": 0.37})

    def test_unknown_nvidia_submission_never_repeats(self):
        def timeout(*args, **kwargs):
            raise TimeoutError("Lost reply")

        self.fake.json_request = timeout
        state = self.step()
        self.assertEqual(state["remote_requests"], 1)
        state["status"] = "running"
        self.runs.write(state)
        state = self.step()
        self.assertIn("outcome is unknown", state["reason"])
        self.assertEqual(state["remote_requests"], 1)

    def test_unknown_resume_is_blocked_but_other_planned_work_can_continue(self):
        self.state = self.runs.get(self.key)
        self.runs.add_backbones(self.state, 1)
        self.runs.write(self.state)
        original = self.fake.json_request
        self.fake.json_request = lambda *a, **kw: (_ for _ in ()).throw(
            TimeoutError("Lost reply")
        )
        state = self.step()
        with self.assertRaisesRegex(ValueError, "outcome is unknown"):
            self.runs.resume(self.key)
        state = self.runs.resume(self.key, defer_unknown=True)
        self.assertEqual(state["jobs"][0]["status"], "deferred")
        self.assertEqual(state["remote_requests"], 1)
        self.assertEqual(state["deadline"], self.state["deadline"])
        self.fake.json_request = original
        for _ in range(6):
            state = self.step()
        self.assertEqual(state["status"], "awaiting_review")
        self.assertIn("unresolved", state["reason"])
        self.assertEqual(
            len([c for c in self.fake.calls if c[1] == self.fake.NVIDIA_URL]), 1
        )

    def test_error_request_id_allows_polling_without_resubmission(self):
        response = SimpleNamespace(
            status_code=504, headers={"NVCF-REQID": "saved-id"}, text="timeout"
        )
        self.fake.json_request = lambda *a, **kw: (_ for _ in ()).throw(
            providers.ProviderError("nvidia", response)
        )
        state = self.step()
        self.assertEqual(state["jobs"][0]["remote_id"], "saved-id")
        self.runs.resume(self.key)
        calls = []

        def polled(method, url, **kw):
            calls.append((method, url))
            return SimpleNamespace(
                status_code=200, json=lambda: {"output_pdb": "fixture"}
            )

        self.fake.json_request = polled
        state = self.step()
        self.assertEqual(
            calls, [("GET", "https://health.api.nvidia.com/v1/status/saved-id")]
        )
        self.assertEqual(state["remote_requests"], 1)

    def test_resume_keeps_deadline_and_stop(self):
        state = self.runs.get(self.key)
        state.update(status="blocked", deadline=0)
        self.runs.write(state)
        with self.assertRaisesRegex(ValueError, "deadline"):
            self.runs.resume(self.key)

    def test_cost_limit_stops_before_prediction_submission(self):
        state = self.runs.get(self.key)
        state["limits"]["max_cost_usd"] = 0.1
        self.runs.write(state)
        for _ in range(4):
            state = self.step()
        self.assertEqual(state["status"], "blocked")
        self.assertEqual(state["boltz_requests"], 0)
        self.assertFalse(self.fake.remote)

    def test_stop_and_deadline_prevent_new_work(self):
        self.runs.stop(self.key)
        state = self.step()
        self.assertEqual((state["status"], state["remote_requests"]), ("stopped", 0))

    def test_boltz_reservation_and_key_survive_lost_submit_reply(self):
        self.step()
        self.step()
        original = self.fake.json_request

        def lost(method, url, **kwargs):
            result = original(method, url, **kwargs)
            if method == "POST" and url == self.fake.BOLTZ_URL:
                raise TimeoutError("Lost acknowledgement")
            return result

        self.fake.json_request = lost
        state = self.step()
        self.assertEqual((state["boltz_requests"], len(self.fake.remote)), (1, 1))
        self.runs.resume(self.key)
        self.fake.json_request = original
        state = self.step()
        self.assertEqual((state["boltz_requests"], len(self.fake.remote)), (1, 1))


if __name__ == "__main__":
    unittest.main()

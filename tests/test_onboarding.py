"""Onboarding checks must not grant spending or erase an existing plan."""

import json
import unittest
from unittest.mock import patch
from uuid import uuid4

from binder_studio import readiness
from binder_studio.review import save
import test_agents


class ReadinessTests(unittest.TestCase):
    def test_missing_dependencies_and_keys_are_reported_without_values(self):
        with (
            patch.dict("os.environ", {"OPENAI_API_KEY": "private-fixture"}, clear=True),
            patch(
                "binder_studio.readiness.importlib.util.find_spec", return_value=None
            ),
            patch(
                "binder_studio.providers.mpnn_location",
                side_effect=ValueError("missing"),
            ),
        ):
            status = readiness.status()
        self.assertFalse(status["ready"])
        self.assertFalse(status["installation_ready"])
        self.assertTrue(status["connections"][0]["ready"])
        self.assertNotIn("private-fixture", json.dumps(status))
        self.assertIn("PyTorch", [c["name"] for c in status["local"] if not c["ready"]])


class BudgetOnlyTests(unittest.TestCase):
    setUp = test_agents.AgentTests.setUp
    ask = test_agents.AgentTests.ask

    def test_budget_edit_keeps_permissions_usage_and_plan_and_replays(self):
        before, _ = self.ask()
        current = self.agent.proposal_is_current(self.key, before["messages"][-1])
        args = dict(request_id=uuid4().hex, expected_cap_usd=10, total_cap_usd=15)
        after = self.agent.update_budget(self.key, **args)
        for field in (
            "profile",
            "deadline",
            "started_at",
            "reserved_usd",
            "model_requests",
            "compute_request_limit",
            "messages",
        ):
            self.assertEqual(after.get(field), before.get(field), field)
        self.assertEqual(self.agent.total_allowance(self.key)[0], 15)
        self.assertEqual(
            self.agent.proposal_is_current(self.key, after["messages"][-1]), current
        )
        self.assertEqual(after, self.agent.update_budget(self.key, **args))
        with self.assertRaisesRegex(ValueError, "different amounts"):
            self.agent.update_budget(self.key, **dict(args, total_cap_usd=20))
        with self.assertRaisesRegex(ValueError, "changed"):
            self.agent.update_budget(self.key, **dict(args, request_id=uuid4().hex))
        with self.assertRaisesRegex(ValueError, "Keep or increase"):
            self.agent.update_budget(
                self.key, request_id=uuid4().hex, expected_cap_usd=15, total_cap_usd=14
            )

    def test_active_review_prevents_budget_change(self):
        before, _ = self.ask()
        before["messages"][-1]["status"] = "analyzing"
        save(self.agent.path(self.key), before)
        with self.assertRaisesRegex(ValueError, "active work"):
            self.agent.update_budget(
                self.key, request_id=uuid4().hex, expected_cap_usd=10, total_cap_usd=20
            )
        self.assertEqual(self.agent.get(self.key), before)

    def test_missing_setup_does_not_write_a_run_grant(self):
        from binder_studio.decisions import recommend

        answer = dict(
            self.answer,
            action="run_design",
            sampling_temperature=0.1,
            checks=[],
            members=[],
            seeds=[],
            blocker="",
            decision_test=dict(
                measurement="Compare all sample folds and site contacts.",
                if_supported="Repeat with a new seed",
                otherwise="Change the hotspot patch",
            ),
        )
        reply = dict(
            choices=[
                dict(finish_reason="stop", message={"content": json.dumps(answer)})
            ]
        )
        with patch("binder_studio.agents.call_model", return_value=reply):
            before = recommend(self.agent, self.key, uuid4().hex, "run_design")
        entry = self.agent.active_proposal(before, "run_design")
        self.ready.stop()  # Exercise the real gate for this test.
        missing = dict(local=[dict(name="ProteinMPNN", ready=False)], connections=[])
        with patch("binder_studio.readiness.status", return_value=missing):
            with self.assertRaisesRegex(ValueError, "Not ready to run"):
                self.agent.authorize_run(
                    self.key, entry["id"], seconds=180, expected_cap_usd=10
                )
        self.assertEqual(self.agent.get(self.key), before)
        self.assertEqual(self.live.list(self.key), [])

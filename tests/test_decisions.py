"""Offline decision tools, non-progress, replay and real shared execution boundaries."""

import json
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import test_agents
from binder_studio.analysis import run_checks, latest, CHECKS
from binder_studio.decisions import recommend, validate, prepare_package
from binder_studio.review import save


class DecisionTests(unittest.TestCase):
    setUp = test_agents.AgentTests.setUp

    @property
    def answer_fields(self):
        # AgentTests stores a legacy answer on the instance.
        return dict(
            self.answer,
            action="run_design",
            sampling_temperature=0.2,
            checks=[],
            members=[],
            seeds=[],
            blocker="",
            decision_test=dict(
                measurement="Compare all-sample folding and intended-site contacts with the previous round.",
                if_supported="Repeat with a new seed",
                otherwise="Change the hotspot patch",
            ),
        )

    @staticmethod
    def response(a):
        return dict(
            choices=[dict(finish_reason="stop", message={"content": json.dumps(a)})]
        )

    def decide(self, answers=None, request_id=None):
        with patch(
            "binder_studio.agents.call_model",
            side_effect=[
                self.response(a) for a in (answers or [self.answer_fields] * 2)
            ],
        ) as model:
            state = recommend(self.agent, self.key, request_id or uuid4().hex)
        return state, model

    def test_analysis_then_audited_action_replay_and_discussion_does_not_replace(self):
        request = uuid4().hex
        state, model = self.decide(request_id=request)
        entry = state["messages"][-1]
        self.assertEqual(entry["status"], "completed", entry.get("error"))
        self.assertEqual(model.call_count, 2)
        self.assertEqual(entry["settings"]["sampling_temperature"], 0.2)
        self.assertEqual(set(latest(self.agent, self.key)["checks"]), set(CHECKS))
        self.assertTrue(self.agent.view(self.key)["decision_current"])
        repeated, called = self.decide(request_id=request)
        self.assertEqual(repeated, state)
        self.assertEqual(called.call_count, 0)
        self.answer["action"] = "discuss"
        with patch(
            "binder_studio.agents.call_model", return_value=self.response(self.answer)
        ):
            self.agent.ask(self.key, "adviser", "Explain", uuid4().hex)
        self.assertEqual(
            self.agent.active_proposal(self.agent.get(self.key))["id"], entry["id"]
        )

    def test_invented_nested_citation_is_repaired_before_audit(self):
        invalid = dict(self.answer_fields, evidence_ids=["invented_nested_field"])
        state, model = self.decide([invalid, self.answer_fields, self.answer_fields])
        self.assertEqual(model.call_count, 3)
        self.assertEqual(state["messages"][-1]["status"], "completed")
        self.assertIn(
            "exact available_evidence_ids",
            model.call_args_list[1].args[0]["messages"][-1]["content"],
        )

    def test_missing_experiment_outcome_is_repaired_before_acceptance(self):
        invalid = dict(
            self.answer_fields,
            decision_test=dict(
                measurement="Review uncertainty", if_supported="", otherwise=""
            ),
        )
        state, model = self.decide([invalid, self.answer_fields, self.answer_fields])
        self.assertEqual(model.call_count, 3)
        self.assertEqual(state["messages"][-1]["status"], "completed")
        self.assertIn(
            "Specify the measurement",
            model.call_args_list[1].args[0]["messages"][-1]["content"],
        )

    def test_unsupported_future_batch_cannot_pass_audit(self):
        invalid = dict(
            self.answer_fields,
            decision_test=dict(
                measurement="Compare all samples with the saved criteria.",
                if_supported="Increase to 6 backbones",
                otherwise="Change the hotspot patch",
            ),
        )
        state, model = self.decide([self.answer_fields, invalid])
        self.assertEqual(state["messages"][-1]["status"], "blocked")
        self.assertIn("supported follow-up", state["messages"][-1]["error"])

    def test_audit_cannot_remove_the_experiment_decision(self):
        invalid = dict(
            self.answer_fields,
            decision_test=dict(measurement="", if_supported="", otherwise=""),
        )
        state, model = self.decide([self.answer_fields, invalid])
        self.assertEqual(model.call_count, 2)
        self.assertEqual(state["messages"][-1]["status"], "blocked")
        self.assertFalse(self.agent.view(self.key)["decision_current"])

    def test_invalid_manual_review_and_no_progress_cannot_be_finished(self):
        invalid = dict(self.answer_fields, action="discuss")
        state, model = self.decide([invalid] * 3)
        self.assertEqual(model.call_count, 3)
        self.assertEqual(state["messages"][-1]["status"], "blocked")
        self.assertIsNone(self.agent.active_proposal(state))
        analyze = dict(self.answer_fields, action="analyze", checks=["geometry"])
        state, model = self.decide([analyze])
        self.assertEqual(model.call_count, 1)
        self.assertIn("no progress", state["messages"][-1]["error"])

    def test_expired_review_still_saves_local_analysis_without_model_submission(self):
        state, _ = self.decide()
        state["deadline"] = time.time() - 1
        save(self.agent.path(self.key), state)
        state, model = self.decide()
        self.assertEqual(model.call_count, 0)
        self.assertIn("limits", state["messages"][-1]["error"])
        self.assertTrue(latest(self.agent, self.key))

    def test_unknown_call_is_reserved_and_never_repeated(self):
        request = uuid4().hex
        with patch(
            "binder_studio.agents.call_model",
            side_effect=TimeoutError("Unknown outcome"),
        ) as model:
            state = recommend(self.agent, self.key, request)
            again = recommend(self.agent, self.key, request)
        self.assertEqual(model.call_count, 1)
        self.assertEqual(state, again)
        self.assertEqual(state["model_requests"], 1)
        self.assertEqual(state["messages"][-1]["steps"][-1]["status"], "reserved")

    def test_audit_cannot_promote_a_non_action(self):
        state, _ = self.decide(
            [
                self.answer_fields,
                dict(self.answer_fields, action="analyze", checks=["inputs"]),
            ]
        )
        self.assertEqual(state["messages"][-1]["status"], "blocked")
        self.assertFalse(self.agent.view(self.key)["decision_current"])

    def test_oversized_audit_reports_the_returned_draft_and_one_used_call(self):
        answer = dict(self.answer_fields, members=["x" * 40000])
        state, model = self.decide([answer])
        entry = state["messages"][-1]
        self.assertEqual(model.call_count, 1)
        self.assertEqual(entry["status"], "blocked")
        self.assertIn("Draft received", entry["error"])
        self.assertIn("no audit was submitted", entry["error"])
        self.assertEqual(entry["steps"][-1]["status"], "returned")
        self.assertEqual(state["model_requests"], 1)

    def test_no_call_when_evidence_leaves_no_audit_headroom(self):
        from unittest.mock import patch
        from binder_studio.decisions import model_context

        context = model_context(self.agent, self.key)
        context["large_fixture"] = "X" * 40000
        with patch("binder_studio.decisions.model_context", return_value=context):
            state, model = self.decide()
        self.assertEqual(model.call_count, 0)
        self.assertIn("too little room", state["messages"][-1]["error"])

    def test_cumulative_external_reservation_applies_to_review(self):
        self.decide()
        with patch.object(self.agent, "total_allowance", return_value=(1, 0.89)):
            state, model = self.decide()
        self.assertEqual(model.call_count, 0)
        self.assertIn("limits", state["messages"][-1]["error"])

    def test_exact_af3_panel_export_and_stale_evidence(self):
        run = dict(
            id="b" * 32,
            campaign_id=self.key,
            created_at=1,
            status="completed",
            settings={},
            candidates=[
                dict(
                    id="c1",
                    status="predicted",
                    sequence="AAA",
                    backbone="b1",
                    assessment="passes exploratory checks",
                )
            ],
        )
        folder = self.live.folder(run["id"])
        folder.mkdir()
        (folder / "target.pdb").write_text("fixture target")
        self.live.write(run)
        # Real artifact identities; a labelled fixture replaces only structural parsing.
        with patch("binder_studio.providers.target_sequence", return_value="GGG"):
            answer = dict(
                self.answer_fields,
                action="manual_af3",
                members=[run["id"] + ":c1"],
                seeds=[17, 29],
            )
            panel = validate(self.agent, self.key, answer)["panel"]
            basis = self.agent.context(self.key)
            basis.pop("preparations", None)
            from binder_studio.evidence import digest

            entry = dict(
                id=uuid4().hex,
                status="completed",
                mode="decision",
                answer=answer,
                panel=panel,
                scientific_basis=digest(basis),
            )
            save(
                self.agent.path(self.key), dict(campaign_id=self.key, messages=[entry])
            )
            package = prepare_package(self.agent, self.key, entry["id"])
            self.assertEqual(package["panel"]["predictions"], 2)
            self.assertEqual(package["panel"]["provider_submissions"], 0)
            self.assertEqual(
                package, prepare_package(self.agent, self.key, entry["id"])
            )
            with self.assertRaisesRegex(ValueError, "unique"):
                validate(self.agent, self.key, dict(answer, seeds=[17, 17]))
            with self.assertRaisesRegex(ValueError, "criteria"):
                validate(self.agent, self.key, dict(answer, action="prepare_wetlab"))

    def test_af3_saved_seed_aliases_are_one_pair_not_nine_predictions(self):
        run = dict(
            id="d" * 32,
            campaign_id=self.key,
            created_at=1,
            status="completed",
            settings={},
            kind="reference_control",
            protocol={"title": "Fixture known pair"},
            candidates=[
                dict(
                    id=f"seed-{seed}",
                    status="predicted",
                    sequence="AAA",
                    backbone="known",
                    seed=seed,
                )
                for seed in (17, 23, 42)
            ],
        )
        folder = self.live.folder(run["id"])
        folder.mkdir()
        (folder / "target.pdb").write_text("fixture target")
        self.live.write(run)
        answer = dict(
            self.answer_fields,
            action="manual_af3",
            members=[run["id"] + ":" + c["id"] for c in run["candidates"]],
            seeds=[17, 23, 42],
        )
        with patch("binder_studio.providers.target_sequence", return_value="GGG"):
            panel = validate(self.agent, self.key, answer)["panel"]
        self.assertEqual(len(panel["members"]), 1)
        self.assertEqual(panel["predictions"], 3)
        self.assertEqual(len(panel["members"][0]["source_member_ids"]), 3)

    def test_unavailable_options_explain_the_gate_without_model_calls(self):
        with patch("binder_studio.agents.call_model") as model:
            choices = self.agent.view(self.key)["action_availability"]
        self.assertIn("No new design", choices["prepare_wetlab"])
        self.assertIn("prediction", choices["manual_af3"])
        model.assert_not_called()

    def test_failed_alternative_keeps_saved_decision_current_and_readable(self):
        state, _ = self.decide()
        good = state["messages"][-1]
        state["deadline"] = time.time() - 1
        save(self.agent.path(self.key), state)
        with patch("binder_studio.agents.call_model") as model:
            failed = recommend(self.agent, self.key, uuid4().hex, "manual_af3")
            view = self.agent.view(self.key)
        self.assertEqual(failed["messages"][-1]["status"], "blocked")
        model.assert_not_called()
        self.assertEqual(view["recommended_decision_id"], good["id"])
        self.assertEqual(
            view["decision_options"]["run_design"], {"id": good["id"], "current": True}
        )
        saved = self.agent.accept(self.key, good["id"], save_only=True)
        self.assertTrue(
            next(m for m in saved["messages"] if m["id"] == good["id"])["accepted"]
        )
        self.assertEqual(len(saved["messages"]), 2)

    def test_scientific_blocker_supersedes_its_action_but_failed_request_does_not(self):
        state, _ = self.decide()
        old = state["messages"][-1]
        other = dict(
            old, id=uuid4().hex, answer=dict(old["answer"], action="manual_af3")
        )
        state["messages"].append(other)
        self.assertEqual(
            self.agent.active_proposal(state, "run_design")["id"], old["id"]
        )
        self.assertEqual(self.agent.active_proposal(state)["id"], other["id"])
        state["messages"].append(
            dict(
                id=uuid4().hex,
                mode="decision",
                status="blocked",
                preferred="run_design",
                answer=dict(
                    action="blocked", blocker="Fixture scientific prerequisite missing"
                ),
            )
        )
        self.assertIsNone(self.agent.active_proposal(state, "run_design"))
        self.assertEqual(
            self.agent.active_proposal(state, "manual_af3")["id"], other["id"]
        )

    def test_budget_explanation_uses_current_prices_and_retained_af3_reservation(self):
        self.decide()
        before = self.agent.get(self.key)
        with patch.object(self.agent, "total_allowance", return_value=(1, 0.89)):
            limits = self.agent.review_limits(self.key)
        self.assertFalse(limits["available"])
        self.assertFalse(limits["can_enable"])
        self.assertAlmostEqual(limits["unreserved_usd"], 0.01)
        self.assertIn("$0.01", limits["message"])
        self.assertAlmostEqual(limits["per_review_usd"], 0.1)
        self.assertEqual(before, self.agent.get(self.key))

    def test_discovery_keeps_source_context_and_corrects_wrong_action(self):
        wrong = dict(self.answer_fields, action="manual_af3")
        with patch(
            "binder_studio.agents.call_model",
            side_effect=[
                self.response(x)
                for x in (wrong, self.answer_fields, self.answer_fields)
            ],
        ) as model:
            state = recommend(
                self.agent, self.key, uuid4().hex, "run_design", phase="discovery"
            )
        entry = state["messages"][-1]
        self.assertEqual(entry["status"], "completed", entry.get("error"))
        self.assertEqual(entry["phase"], "discovery")
        self.assertEqual(entry["answer"]["action"], "run_design")
        context = json.loads(model.call_args_list[0].args[0]["messages"][1]["content"])
        self.assertEqual(context["phase"], "discovery")
        self.assertNotIn("runs", context["context"])
        self.assertNotIn("af3", context["context"])
        self.assertEqual(model.call_count, 3)
        with self.assertRaises(ValueError):
            recommend(self.agent, self.key, entry["id"], "run_design", phase="review")

    def test_new_analysis_input_invalidates_cache_and_decision(self):
        self.decide()
        old = run_checks(self.agent, self.key, list(CHECKS))
        self.assertEqual(old, run_checks(self.agent, self.key, list(CHECKS)))
        with patch(
            "binder_studio.analysis.inputs",
            return_value={"runs": [], "af3": [{"new": "evidence"}]},
        ):
            self.assertIsNone(latest(self.agent, self.key))
            self.assertFalse(self.agent.view(self.key)["decision_current"])


if __name__ == "__main__":
    unittest.main()

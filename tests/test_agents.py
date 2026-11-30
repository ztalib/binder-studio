"""Exercise model advice → discussion → accepted scientific child without real services."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from binder_studio.agents import Agents
from binder_studio.campaign import Campaigns
from binder_studio.evidence import load_case
from binder_studio.live import LiveRuns
from binder_studio import providers
from test_live import FakeProviders

ROOT = Path(__file__).resolve().parents[1]


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Campaigns(Path(self.temp.name) / "db")
        self.live = LiveRuns(self.temp.name)
        case, assets = load_case(ROOT / "examples/mbp/case.json")
        s = self.store.create(case, dict(rounds=2, requests=10, seconds=1000), assets)
        self.key = s["id"]
        self.store.command(self.key, s["version"], "bounded")
        for _ in range(7):
            self.store.step(self.key)
        profile = json.loads((ROOT / "config/agent.json").read_text())
        profile.update(
            reservation_usd=0.05, input_usd_per_million=0.4, output_usd_per_million=1.6
        )
        self.profile_path = Path(self.temp.name) / "profile.json"
        self.profile_path.write_text(json.dumps(profile))
        self.agent = Agents(self.temp.name, self.store, self.live, self.profile_path)
        self.answer = dict(
            summary="Fixture model advice",
            rationale="Based on the saved target patch.",
            action="prepare_design",
            evidence_ids=["1svx-interface"],
            hotspots=["137", "200"],
            seed=81,
            backbones=1,
            sequences=2,
            binder_min_length=60,
            binder_max_length=80,
        )
        self.env = patch.dict(
            "os.environ",
            OPENAI_API_KEY="fixture",
            NVIDIA_API_KEY="fixture",
            BOLTZ_API_KEY="fixture",
        )
        self.ready = patch("binder_studio.readiness.require_ready")
        self.ready.start()
        self.addCleanup(self.ready.stop)
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_larger_evidence_window_still_requires_worst_case_cost_coverage(self):
        profile = json.loads((ROOT / "config/agent.json").read_text())
        profile.update(max_context_bytes=52000, reservation_usd=0.15)
        self.profile_path.write_text(json.dumps(profile))
        self.assertEqual(self.agent.config()["max_context_bytes"], 52000)
        profile["max_context_bytes"] = 64000
        self.profile_path.write_text(json.dumps(profile))
        with self.assertRaisesRegex(ValueError, "worst-case token charge"):
            self.agent.config()

    def ask(self, message="Review", request_id=None):
        raw = dict(
            choices=[
                dict(finish_reason="stop", message={"content": json.dumps(self.answer)})
            ],
            usage={"prompt_tokens": 20, "completion_tokens": 20},
        )
        with patch("binder_studio.agents.call_model", return_value=raw) as model:
            result = self.agent.ask(
                self.key, "adviser", message, request_id or uuid4().hex
            )
        return result, model

    def test_fold_authorization_counts_jobs_and_freezes_protocol(self):
        from binder_studio.decisions import recommend

        proposal = dict(
            self.answer,
            action="run_design",
            sampling_temperature=0.1,
            checks=[],
            members=[],
            seeds=[],
            blocker="",
            decision_test=dict(
                measurement="Compare all-sample folding and intended-site contacts.",
                if_supported="Repeat with a new seed",
                otherwise="Change the hotspot patch",
            ),
        )
        raw = dict(
            choices=[
                dict(finish_reason="stop", message={"content": json.dumps(proposal)})
            ],
            usage={},
        )
        with patch("binder_studio.agents.call_model", return_value=raw):
            state = recommend(self.agent, self.key, uuid4().hex, "run_design")
        entry = self.agent.active_proposal(state, "run_design")
        protocol = json.loads((ROOT / "config/folding.json").read_text())
        cap = self.agent.total_allowance(self.key)[0]
        state = self.agent.authorize_run(
            self.key,
            entry["id"],
            seconds=180,
            expected_cap_usd=cap,
            fold_protocol=protocol,
        )
        grant = self.agent.active_proposal(state, "run_design")["run_authorization"]
        self.assertEqual(
            grant["new_scientific_requests"], 5
        )  # 1 backbone, 2 fold, 2 complex
        self.assertEqual(grant["fold_protocol"], protocol)
        self.assertFalse(self.live.list())  # approval does not itself submit
        with self.assertRaisesRegex(ValueError, "different run allowance"):
            self.agent.authorize_run(
                self.key, entry["id"], seconds=180, expected_cap_usd=cap
            )
        with patch.object(providers, "mpnn_location"):
            self.agent.accept(self.key, entry["id"], execute=True)
        run = self.live.list()[0]
        self.assertEqual(run["fold_protocol"], protocol)
        self.assertEqual(run["limits"]["max_remote_requests"], 5)

    def test_discover_discuss_execute_and_same_notebook_history(self):
        s, _ = self.ask()
        self.assertEqual(s["messages"][-1]["status"], "completed")
        s = self.agent.accept(self.key, s["messages"][-1]["id"])
        self.assertFalse(self.live.list())
        self.answer["action"] = "discuss"
        s, _ = self.ask("Why those hotspots?")
        self.assertEqual(len(s["messages"]), 2)
        self.answer["action"] = "run_design"
        s, _ = self.ask("Propose one round")
        with patch.object(providers, "mpnn_location"):
            s = self.agent.accept(self.key, s["messages"][-1]["id"])
        run = self.live.list()[0]
        self.assertEqual(run["status"], "running")
        self.assertEqual(self.agent.accept(self.key, s["messages"][-1]["id"]), s)
        self.assertEqual(len(self.live.list()), 1)
        fake = FakeProviders()
        with (
            patch.object(providers, "json_request", fake.json_request),
            patch.object(providers, "generation_body", fake.generation_body),
            patch.object(providers, "prepare_generated", fake.prepare_generated),
            patch.object(providers, "design_sequences", fake.design_sequences),
            patch.object(providers, "target_sequence", fake.target_sequence),
            patch.object(providers, "score_prediction", fake.score_prediction),
        ):
            for _ in range(8):
                self.live.step(run["id"])
        self.assertEqual(self.live.get(run["id"])["status"], "awaiting_review")
        self.assertEqual(len(self.live.get(run["id"])["candidates"]), 2)
        self.answer["action"] = "finish"
        s, _ = self.ask("Review and finish this test")
        self.agent.accept(self.key, s["messages"][-1]["id"])
        self.assertEqual(self.live.get(run["id"])["status"], "completed")
        reopened = Agents(
            self.temp.name, self.store, self.live, ROOT / "config/agent.json"
        )
        self.assertEqual(reopened.get(self.key), self.agent.get(self.key))

    def test_run_allowance_is_exact_idempotent_and_keeps_reservations(self):
        from binder_studio.review import save

        s, _ = self.ask()
        proposal = s["messages"][-1]["id"]
        s["deadline"] = time.time() - 1
        s["compute_request_limit"] = 0
        save(self.agent.path(self.key), s)
        used = s["reserved_usd"]
        authorized = self.agent.authorize_run(
            self.key, proposal, seconds=120, expected_cap_usd=10
        )
        self.assertEqual(authorized["compute_request_limit"], 3)
        self.assertEqual(authorized["reserved_usd"], used)
        self.assertEqual(self.agent.total_allowance(self.key)[0], 10)
        self.assertEqual(self.live.list(), [])
        grant = authorized["messages"][-1]["run_authorization"]
        self.assertEqual(authorized["deadline"], grant["deadline"] + 300)
        self.assertEqual(
            authorized,
            self.agent.authorize_run(
                self.key, proposal, seconds=120, expected_cap_usd=10
            ),
        )
        with self.assertRaisesRegex(ValueError, "different run allowance"):
            self.agent.authorize_run(
                self.key, proposal, seconds=180, expected_cap_usd=10
            )
        with patch.object(providers, "mpnn_location"):
            self.agent.accept(self.key, proposal, execute=True)
        run = self.live.list()[0]
        self.assertEqual(run["limits"]["max_remote_requests"], 3)
        self.assertLessEqual(run["deadline"], grant["deadline"])
        self.assertEqual(
            run["limits"]["max_cost_usd"],
            10 - authorized["profile"]["max_agent_cost_usd"],
        )

    def test_run_allowance_rejects_changed_cap_stale_plan_and_external_reservations(
        self,
    ):
        s, _ = self.ask()
        proposal = s["messages"][-1]["id"]
        with self.assertRaisesRegex(ValueError, "cap changed"):
            self.agent.authorize_run(
                self.key, proposal, seconds=120, expected_cap_usd=11
            )
        with patch.object(self.agent, "total_allowance", return_value=(10, 9.8)):
            with self.assertRaisesRegex(ValueError, "No design allowance"):
                self.agent.authorize_run(
                    self.key, proposal, seconds=120, expected_cap_usd=10
                )
        with patch.object(self.agent, "proposal_is_current", return_value=False):
            with self.assertRaisesRegex(ValueError, "current design panel"):
                self.agent.authorize_run(
                    self.key, proposal, seconds=120, expected_cap_usd=10
                )
        self.assertEqual(self.agent.get(self.key), s)

    def test_duplicate_message_is_not_resubmitted(self):
        identity = uuid4().hex
        s, _ = self.ask(request_id=identity)
        again, model = self.ask(request_id=identity)
        self.assertEqual(s, again)
        model.assert_not_called()

    def test_unknown_outcome_keeps_reservation_and_does_not_retry(self):
        identity = uuid4().hex
        with patch(
            "binder_studio.agents.call_model", side_effect=TimeoutError("timeout")
        ):
            s = self.agent.ask(self.key, "adviser", "Review", identity)
        self.assertEqual(s["messages"][-1]["status"], "blocked")
        again, model = self.ask(request_id=identity)
        model.assert_not_called()
        self.assertEqual(again["reserved_usd"], 0.10)

    def test_unmapped_hotspots_and_fabricated_evidence_rejected(self):
        self.answer["hotspots"] = ["9999"]
        s, _ = self.ask()
        self.assertEqual(s["messages"][-1]["status"], "blocked")
        self.answer["evidence_ids"] = ["made-up"]
        s, _ = self.ask()
        self.assertEqual(s["messages"][-1]["status"], "blocked")
        self.assertFalse(self.live.list())

    def test_stale_recommendation_rejected(self):
        s, _ = self.ask()
        entry = s["messages"][-1]
        changed = self.agent.context(self.key)
        changed["objective"] = "A different scientific objective"
        with patch.object(self.agent, "context", return_value=changed):
            with self.assertRaisesRegex(ValueError, "evidence changed"):
                self.agent.accept(self.key, entry["id"])

    def test_saved_preparation_can_execute_after_reload_and_discussion(self):
        s, _ = self.ask()
        proposal = s["messages"][-1]["id"]
        saved = self.agent.accept(self.key, proposal, save_only=True)
        self.assertTrue(saved["messages"][-1]["accepted"])
        self.assertFalse(self.live.list())
        self.answer["action"] = "discuss"
        self.ask("Explain the count before I run it")
        reopened = Agents(self.temp.name, self.store, self.live, self.profile_path)
        with (
            patch.object(providers, "mpnn_location"),
            patch("binder_studio.agents.call_model") as model,
        ):
            done = reopened.accept(self.key, proposal, execute=True)
            again = reopened.accept(self.key, proposal, execute=True)
        model.assert_not_called()
        self.assertEqual(done, again)
        self.assertEqual(len(self.live.list()), 1)
        self.assertEqual(
            self.live.list()[0]["settings"], saved["messages"][-1]["settings"]
        )

    def test_researcher_revision_supersedes_plan_and_is_explicit(self):
        s, _ = self.ask()
        old = s["messages"][-1]["id"]
        changes = {
            k: self.answer[k]
            for k in (
                "hotspots",
                "seed",
                "backbones",
                "sequences",
                "binder_min_length",
                "binder_max_length",
            )
        }
        changes["seed"] = 91
        s = self.agent.revise(self.key, old, changes)
        self.assertEqual(s["messages"][-1]["source"], "Researcher edit")
        with self.assertRaisesRegex(ValueError, "latest completed"):
            self.agent.accept(self.key, old, execute=True)
        with patch.object(providers, "mpnn_location"):
            self.agent.accept(self.key, s["messages"][-1]["id"], execute=True)
        self.assertEqual(self.live.list()[0]["settings"]["seed"], 91)

    def test_first_pilot_route_cannot_reset_existing_campaign_usage(self):
        s, _ = self.ask()
        with patch.object(providers, "mpnn_location"):
            self.agent.accept(self.key, s["messages"][-1]["id"], execute=True)
        run = self.live.list()[0]
        with self.assertRaisesRegex(ValueError, "already has scientific work"):
            self.live.create(
                self.store, self.key, run["preparation_id"], max_cost_usd=10
            )

    def test_no_time_reset_on_restart(self):
        s, _ = self.ask()
        s["deadline"] = time.time() - 1
        from binder_studio.review import save

        save(self.agent.path(self.key), s)
        with self.assertRaisesRegex(ValueError, "allowance exhausted"):
            self.ask()

    def test_cumulative_child_usage_and_request_cap(self):
        self.answer["action"] = "run_design"
        s, _ = self.ask()
        with patch.object(providers, "mpnn_location"):
            s = self.agent.accept(self.key, s["messages"][-1]["id"])
        parent = self.live.list()[0]
        parent.update(
            status="completed",
            remote_requests=3,
            reserved_usd=0.4,
            nvidia_requests=1,
            boltz_requests=2,
        )
        self.live.write(parent)
        self.answer["seed"] = 82
        s, _ = self.ask("Next round")
        with patch.object(providers, "mpnn_location"):
            self.agent.accept(self.key, s["messages"][-1]["id"])
        child = self.live.list()[0]
        self.assertEqual(child["remote_requests"], 3)
        self.assertEqual(child["reserved_usd"], 0.4)
        self.assertEqual(child["limits"]["max_remote_requests"], 6)
        self.assertLessEqual(child["deadline"], s["deadline"])
        child.update(status="completed", remote_requests=6)
        self.live.write(child)
        s, _ = self.ask("Another round")
        with self.assertRaisesRegex(ValueError, "request allowance"):
            self.agent.accept(self.key, s["messages"][-1]["id"])

    def test_af3_is_advice_only(self):
        self.answer["action"] = "manual_af3"
        s, _ = self.ask()
        with self.assertRaisesRegex(ValueError, "manual decision"):
            self.agent.accept(self.key, s["messages"][-1]["id"])
        self.assertFalse(self.live.list())

    def test_review_context_uses_current_measurements_and_not_prior_false_prose(self):
        self.answer["summary"] = (
            "Incorrect historical prose: new designs have low DockQ."
        )
        self.ask()
        self.answer["action"] = "discuss"
        _, model = self.ask("Review the actual results and next step.")
        request = model.call_args.args[0]
        context = json.loads(request["messages"][1]["content"])
        self.assertNotIn("Incorrect historical prose", json.dumps(context))
        self.assertNotIn("outstanding", context["context"]["case"])
        self.assertIn("unmeasured", context["context"]["metric_definitions"]["dockq"])

    def test_fresh_review_excludes_earlier_user_coaching(self):
        self.ask("Correct the earlier answer in a very specific way")
        raw = dict(
            choices=[
                dict(finish_reason="stop", message={"content": json.dumps(self.answer)})
            ]
        )
        with patch("binder_studio.agents.call_model", return_value=raw) as model:
            self.agent.ask(
                self.key, "adviser", "Review the evidence", uuid4().hex, fresh=True
            )
        self.assertEqual(
            json.loads(model.call_args.args[0]["messages"][1]["content"])["discussion"],
            [],
        )

    def test_model_change_preserves_limits_and_reserves_new_price(self):
        s, _ = self.ask()
        prior_deadline = s["deadline"]
        profile = json.loads((ROOT / "config/agent.json").read_text())
        profile.update(model="fixture-new-model", reservation_usd=0.2, max_calls=100)
        # Model changes can never silently increase the original campaign allowances.
        path = Path(self.temp.name) / "model.json"
        profile["max_calls"] = 20
        path.write_text(json.dumps(profile))
        self.agent.profile = path
        s, model = self.ask("Another question")
        self.assertEqual(model.call_args.args[0]["model"], "fixture-new-model")
        self.assertEqual(s["deadline"], prior_deadline)
        self.assertAlmostEqual(s["reserved_usd"], 0.50)
        self.assertEqual(s["profile"]["max_agent_cost_usd"], 1)

    def test_explicit_renewal_preserves_usage_and_cannot_exceed_total(self):
        before, _ = self.ask()
        after = self.agent.renew(
            self.key, seconds=300, additional_calls=4, max_agent_cost_usd=2
        )
        self.assertEqual(after["reserved_usd"], before["reserved_usd"])
        self.assertEqual(
            after["compute_request_limit"], before["compute_request_limit"]
        )
        self.assertEqual(after["messages"], before["messages"])
        self.assertEqual(after["allowance_history"][0]["deadline"], before["deadline"])
        with self.assertRaises(ValueError):
            self.agent.renew(
                self.key, seconds=300, additional_calls=4, max_agent_cost_usd=11
            )

    def test_audit_can_remove_a_draft_execution_action(self):
        draft = dict(self.answer, action="run_design")
        corrected = dict(
            self.answer, action="discuss", summary="Review mapping before more compute."
        )

        def response(a):
            return dict(
                choices=[dict(finish_reason="stop", message={"content": json.dumps(a)})]
            )

        with patch(
            "binder_studio.agents.call_model",
            side_effect=[response(draft), response(corrected)],
        ) as model:
            state = self.agent.ask(
                self.key, "adviser", "Review", uuid4().hex, fresh=True
            )
        self.assertEqual(model.call_count, 2)
        self.assertEqual(state["messages"][-1]["answer"]["action"], "discuss")
        self.assertEqual(state["model_requests"], 2)
        with self.assertRaises(ValueError):
            self.agent.accept(self.key, state["messages"][-1]["id"])

    def test_explicit_budget_review_keeps_af3_and_all_usage_and_replays(self):
        before, _ = self.ask()
        args = dict(
            request_id=uuid4().hex,
            expected_cap_usd=20,
            total_cap_usd=25,
            review_reservation_usd=0.2,
        )
        af3 = [dict(total_cap_usd=20, reserved_usd=19.85, active=False)]
        with patch("binder_studio.af3_records.records", return_value=af3):
            with self.assertRaisesRegex(ValueError, "cannot cover"):
                self.agent.authorize_review(self.key, **dict(args, total_cap_usd=20))
            self.assertEqual(self.agent.get(self.key), before)
            after = self.agent.authorize_review(self.key, **args)
            self.assertEqual(self.agent.total_allowance(self.key), (25, 19.85))
            self.assertEqual(after["reserved_usd"], before["reserved_usd"])
            self.assertEqual(after["model_requests"], before["model_requests"])
            self.assertEqual(
                after["compute_request_limit"], before["compute_request_limit"]
            )
            self.assertEqual(after["messages"], before["messages"])
            self.assertEqual(
                after["profile"]["max_calls"], before["model_requests"] + 4
            )
            self.assertEqual(len(after["budget_history"]), 1)
            self.assertEqual(
                after["budget_history"][0]["prior"]["deadline"], before["deadline"]
            )
            self.assertEqual(after, self.agent.authorize_review(self.key, **args))
            reopened = Agents(self.temp.name, self.store, self.live, self.profile_path)
            self.assertEqual(reopened.total_allowance(self.key), (25, 19.85))
            self.assertEqual(reopened.get(self.key), after)
            with self.assertRaisesRegex(ValueError, "different amounts"):
                self.agent.authorize_review(self.key, **dict(args, total_cap_usd=30))
            self.assertFalse(self.live.list())

    def test_budget_preview_rejects_stale_price_cap_and_active_work(self):
        before, _ = self.ask()
        args = dict(
            request_id=uuid4().hex,
            expected_cap_usd=10,
            total_cap_usd=15,
            review_reservation_usd=0.2,
        )
        for changes in (
            dict(expected_cap_usd=9),
            dict(total_cap_usd=9),
            dict(review_reservation_usd=0.1),
            dict(total_cap_usd=float("nan")),
            dict(total_cap_usd=True),
        ):
            with self.assertRaises(ValueError):
                self.agent.authorize_review(self.key, **dict(args, **changes))
        with patch.object(self.live, "list", return_value=[dict(status="running")]):
            with self.assertRaisesRegex(ValueError, "active scientific"):
                self.agent.authorize_review(self.key, **args)
        with patch(
            "binder_studio.af3_records.records",
            return_value=[dict(total_cap_usd=10, reserved_usd=1, active=True)],
        ):
            with self.assertRaisesRegex(ValueError, "active scientific"):
                self.agent.authorize_review(self.key, **args)
        self.assertEqual(before, self.agent.get(self.key))

    def test_first_budget_approval_does_not_grant_scientific_requests(self):
        state = self.agent.authorize_review(
            self.key,
            request_id=uuid4().hex,
            expected_cap_usd=10,
            total_cap_usd=10,
            review_reservation_usd=0.2,
        )
        self.assertEqual(state["compute_request_limit"], 0)
        self.assertEqual(state["reserved_usd"], 0)
        self.assertEqual(state["model_requests"], 0)
        self.assertTrue(self.agent.view(self.key)["review_limits"]["available"])

    def test_full_evidence_survives_a_tightly_bounded_audit(self):
        context = self.agent.context(self.key)
        # A saved campaign can be large: retain every value for both review passes.
        context["stage_measurements"] = [
            dict(candidate=f"candidate-{i}", distances=[1.234, 5.678, 9.012])
            for i in range(250)
        ]
        raw = dict(
            choices=[
                dict(finish_reason="stop", message={"content": json.dumps(self.answer)})
            ]
        )
        profile = json.loads(self.profile_path.read_text())
        profile["max_context_bytes"] = 29500
        self.profile_path.write_text(json.dumps(profile))
        with (
            patch.object(self.agent, "context", return_value=context),
            patch("binder_studio.agents.call_model", return_value=raw) as model,
        ):
            state = self.agent.ask(
                self.key, "adviser", "Review", uuid4().hex, fresh=True
            )
        self.assertEqual(state["messages"][-1]["status"], "completed")
        self.assertEqual(model.call_count, 2)
        for call in model.call_args_list:
            body = call.args[0]
            self.assertLessEqual(
                len(json.dumps(body).encode()), profile["max_context_bytes"]
            )
            self.assertEqual(
                json.loads(body["messages"][1]["content"])["context"], context
            )

    def test_explicit_variant_panel_usage_recovery_and_diagnostic_verdict(self):
        from binder_studio.reference import create_diagnostic_control
        import copy

        self.ask()
        profile = self.agent.get(self.key)
        parent = dict(
            id="e" * 32,
            campaign_id=self.key,
            created_at=time.time(),
            status="awaiting_review",
            remote_requests=6,
            reserved_usd=0.7,
            nvidia_requests=2,
            boltz_requests=4,
            settings=dict(chain="B", hotspots=["137"]),
            policy=dict(backbone_rmsd_max=2, minimum_hotspot_hits=1, iptm_min=0.6),
            limits=dict(max_cost_usd=9, max_remote_requests=6),
            events=[],
        )
        self.live.folder(parent["id"]).mkdir()
        self.live.write(parent)
        protocol = json.loads((ROOT / "examples/mbp/variant-test.json").read_text())
        protocol["reference"].update(first=1, last=3, residues=3)
        protocol["variants"] = [
            dict(
                label="Fixture mutant", residue="2", **{"from": "Y", "to": "A"}, seed=17
            )
        ]
        prepare = patch(
            "binder_studio.reference.prepare_reference",
            return_value=(
                "fixture native",
                "fixture target",
                [
                    dict(
                        role="reference",
                        sequence="AYA",
                        source_residue_ids=["1", "2", "3"],
                    )
                ],
            ),
        )
        with prepare, patch("binder_studio.reference.check_scorer"):
            bad = copy.deepcopy(protocol)
            bad["variants"][0]["from"] = "W"
            with self.assertRaisesRegex(ValueError, "residue"):
                create_diagnostic_control(
                    self.live,
                    self.store,
                    self.agent,
                    self.key,
                    bad,
                    "operator fixture authorization",
                )
            self.assertEqual(
                profile["compute_request_limit"],
                self.agent.get(self.key)["compute_request_limit"],
            )
            original = self.live.write
            with patch.object(
                self.live,
                "write",
                side_effect=OSError("simulated crash after reservation"),
            ):
                with self.assertRaises(OSError):
                    create_diagnostic_control(
                        self.live,
                        self.store,
                        self.agent,
                        self.key,
                        protocol,
                        "operator fixture authorization",
                    )
            reserved = self.agent.get(self.key)
            result = create_diagnostic_control(
                self.live,
                self.store,
                self.agent,
                self.key,
                protocol,
                "operator fixture authorization",
            )
            self.assertEqual(reserved, self.agent.get(self.key))
            self.assertEqual(result["remote_requests"], 6)
            self.assertEqual(result["reserved_usd"], 0.7)
            self.assertEqual(result["candidates"][0]["sequence"], "AAA")
            self.assertEqual(
                result["id"],
                create_diagnostic_control(
                    self.live,
                    self.store,
                    self.agent,
                    self.key,
                    protocol,
                    "same authorization",
                )["id"],
            )
        fake = FakeProviders()
        with (
            patch.object(providers, "json_request", fake.json_request),
            patch.object(providers, "target_sequence", return_value="AAA"),
            patch.object(providers, "score_prediction", fake.score_prediction),
            patch("binder_studio.reference.score_dockq", return_value={"dockq": 0.9}),
        ):
            for _ in range(3):
                self.live.step(result["id"])
        result = self.live.get(result["id"])
        self.assertEqual(result["status"], "completed")
        c = result["candidates"][0]
        self.assertEqual(c["measurements"]["reference_pose_similarity_dockq"], 0.9)
        self.assertNotIn("dockq", c["measurements"])
        self.assertIn("Diagnostic only", c["assessment"])
        self.assertEqual(result["remote_requests"], 7)

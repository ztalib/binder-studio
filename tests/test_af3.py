"""Offline checks of AF3 reservations, ownership and uncertain shutdown outcomes."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from binder_studio import af3


def response(status, body):
    r = Mock(status_code=status)
    r.json.return_value = body
    if status >= 400:
        r.raise_for_status.side_effect = RuntimeError(str(status))
    return r


class AF3Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.plan = dict(
            model="projects/test-project/locations/us-west1/models/test@1",
            endpoint="projects/test-project/locations/us-west1/endpoints/123",
            session_id="fixture",
        )

    def test_unknown_dispatch_is_reserved_and_never_retried(self):
        session = Mock()
        session.post.side_effect = TimeoutError("Unknown outcome")
        with self.assertRaises(TimeoutError):
            af3.dispatch(
                session, self.folder, "predict", "https://fixture", {"data": 1}, 1
            )
        with self.assertRaises(FileExistsError):
            af3.dispatch(
                session, self.folder, "predict", "https://fixture", {"data": 1}, 1
            )
        self.assertEqual(session.post.call_count, 1)

    def test_unknown_creation_does_not_claim_shutdown(self):
        af3.once(self.folder / "create-request.json", {"time": 1})
        session = Mock()
        session.get.return_value = response(404, {})
        self.assertFalse(af3.shutdown_step(session, self.folder, self.plan))
        session.post.assert_not_called()

    def test_shutdown_refuses_another_owner(self):
        session = Mock()
        session.get.return_value = response(
            200, {"labels": {"binder-studio-session": "someone-else"}}
        )
        with self.assertRaisesRegex(ValueError, "ownership"):
            af3.shutdown_step(session, self.folder, self.plan)
        session.delete.assert_not_called()
        session.post.assert_not_called()

    def test_shutdown_undeploys_only_owned_model_then_verifies_absence(self):
        session = Mock()
        session.get.return_value = response(
            200,
            {
                "labels": {"binder-studio-session": "fixture"},
                "deployedModels": [{"id": "42"}],
            },
        )
        session.post.return_value = response(200, {"name": "operation"})
        self.assertFalse(af3.shutdown_step(session, self.folder, self.plan))
        args, kw = session.post.call_args
        self.assertTrue(args[0].endswith("/endpoints/123:undeployModel"))
        self.assertEqual(kw["json"], {"deployedModelId": "42", "trafficSplit": {}})
        session.get.return_value = response(404, {})
        self.assertTrue(af3.shutdown_step(session, self.folder, self.plan))

    def test_live_deployment_operation_prevents_false_closed(self):
        af3.once(self.folder / "deploy-request.json", {})
        af3.once(
            self.folder / "deploy-response.json",
            {
                "http_status": 200,
                "response": {
                    "name": "projects/test-project/locations/us-west1/operations/42"
                },
            },
        )
        session = Mock()
        session.get.side_effect = [response(404, {}), response(200, {"done": False})]
        self.assertFalse(af3.shutdown_step(session, self.folder, self.plan))

    def test_completed_operation_receipt_survives_endpoint_deletion(self):
        session = Mock()
        operation = {"name": "projects/test-project/locations/us-west1/operations/42", "done": True}
        af3.once(self.folder / "deploy-request.json", {})
        af3.once(self.folder / "deploy-response.json", {"http_status": 200, "response": operation})
        af3.poll(session, self.plan, operation, 1, self.folder / "deploy-operation-final.json")
        session.get.return_value = response(404, {})
        self.assertTrue(af3.shutdown_step(session, self.folder, self.plan))
        self.assertEqual(session.get.call_count, 1)
        # A different operation's receipt must never dismiss pending work.
        af3.save(self.folder / "deploy-operation-final.json", {"name": "different", "done": True})
        session.get.side_effect = [response(404, {}), response(200, {"done": False})]
        self.assertFalse(af3.shutdown_step(session, self.folder, self.plan))

    def test_server_error_does_not_prove_dispatch_failed(self):
        af3.once(self.folder / "deploy-request.json", {})
        af3.once(self.folder / "deploy-response.json", {"http_status": 503, "response": {}})
        session = Mock()
        session.get.return_value = response(404, {})
        self.assertFalse(af3.shutdown_step(session, self.folder, self.plan))

    def test_review_distinguishes_shutdown_from_failed_pose_and_keeps_raw_evidence(self):
        from binder_studio.af3_records import records, artifact

        folder = self.folder / "af3" / "test"
        folder.mkdir(parents=True)
        af3.once(folder / "plan.json", dict(self.plan, campaign_id="campaign", interpretation="Fixture"))
        af3.once(folder / "authorization.json", dict(prior_reserved_usd=3.4, campaign_total_cap_usd=20))
        result = dict(criterion={"passed": False}, reported_confidence={"pae": [[1, 2]], "summary": {"iptm": 0.1, "chain_ids": ["A"]}})
        af3.once(folder / "result.json", result)
        af3.once(folder / "closed.json", {"endpoint_absent": True})
        row = records(self.folder, "campaign")[0]
        self.assertEqual(row["status"], "Shutdown verified · reference pose not recovered")
        self.assertFalse(row["active"])
        self.assertEqual(row["result"]["reported_confidence"], {"iptm": 0.1})
        self.assertEqual(af3.read(artifact(self.folder, "fixture", "result.json")), result)
        with self.assertRaises(ValueError):
            artifact(self.folder, "fixture", "../../secret")

    def test_frozen_budget_request_and_deadline_cannot_change(self):
        auth = dict(
            approved=True,
            max_deployments=1,
            max_predictions=1,
            af3_allowance_usd=16.6,
            prior_reserved_usd=3.4,
            campaign_total_cap_usd=20,
        )
        price = {"total_hourly_usd": 16.3}
        req = {"instances": [{"name": "fixture"}]}
        for name, value in [
            ("authorization", auth),
            ("pricing", price),
            ("request", req),
        ]:
            af3.once(self.folder / (name + ".json"), value)
        plan = dict(
            self.plan,
            shutdown_after_seconds=1800,
            operating_window_seconds=3600,
            authorization_sha256=af3.fingerprint(auth),
            pricing_sha256=af3.fingerprint(price),
            request_sha256=af3.fingerprint(req),
            input_sha256={},
        )
        plan["sha256"] = af3.fingerprint(plan)
        af3.once(self.folder / "plan.json", plan)
        self.assertEqual(af3.load(self.folder), plan)
        invalid = dict(plan, endpoint=plan["endpoint"] + "123456789012")
        invalid.pop("sha256")
        invalid["sha256"] = af3.fingerprint(invalid)
        (self.folder / "plan.json").write_text(json.dumps(invalid))
        with self.assertRaisesRegex(ValueError, "naming constraints"):
            af3.load(self.folder)
        (self.folder / "plan.json").write_text(json.dumps(plan))
        (self.folder / "request.json").write_text(json.dumps({"changed": True}))
        with self.assertRaisesRegex(ValueError, "request changed"):
            af3.load(self.folder)
        (self.folder / "request.json").write_text(json.dumps(req))
        plan["shutdown_after_seconds"] = 2000
        plan.pop("sha256")
        plan["sha256"] = af3.fingerprint(plan)
        (self.folder / "plan.json").write_text(json.dumps(plan))
        with self.assertRaisesRegex(ValueError, "window was enlarged"):
            af3.load(self.folder)


if __name__ == "__main__":
    unittest.main()

"""Keep manual diagnostic submissions inside the original scientific allowance."""

import importlib.util
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from binder_studio.live import LiveRuns

spec = importlib.util.spec_from_file_location(
    "diagnose_nvidia", Path(__file__).parents[1] / "scripts/diagnose_nvidia.py"
)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.runs = LiveRuns(self.temp.name)
        self.key = "a" * 32
        folder = self.runs.folder(self.key)
        (folder / "backbone-1").mkdir(parents=True)
        (folder / "backbone-1" / "request.json").write_text('{"input_pdb": "fixture"}')
        self.state = dict(
            id=self.key,
            status="blocked",
            jobs=[
                dict(
                    id="backbone-1",
                    kind="generate",
                    status="submitted",
                    remote_id="earlier",
                )
            ],
            deadline=time.time() + 7200,
            limits=dict(max_remote_requests=4, max_cost_usd=10),
            remote_requests=2,
            nvidia_requests=2,
            boltz_requests=0,
            reserved_usd=0,
            events=[],
        )
        self.runs.write(self.state)
        self.args = [
            "probe",
            self.key,
            "--workspace",
            self.temp.name,
            "--job",
            "backbone-1",
        ]

    def test_curl_probe_retains_prior_job_and_records_attempt_before_network(self):
        def curl(command, **kwargs):
            state = self.runs.get(self.key)
            self.assertEqual(state["remote_requests"], 3)
            self.assertEqual(state["diagnostics"][0]["status"], "reserved")
            self.assertNotIn("fixture-secret", " ".join(command))
            self.assertIn("fixture-secret", kwargs["input"])
            Path(command[command.index("--dump-header") + 1]).write_text(
                "HTTP/2 504\nnvcf-reqid: new-request\n"
            )
            Path(command[command.index("--output") + 1]).write_text("")
            return SimpleNamespace(stdout="504", stderr="", returncode=0)

        with (
            patch("sys.argv", self.args),
            patch.dict("os.environ", {"NVIDIA_API_KEY": "fixture-secret"}),
            patch.object(probe.subprocess, "run", side_effect=curl),
            patch("builtins.print"),
        ):
            probe.main()
        state = self.runs.get(self.key)
        self.assertEqual(state["jobs"], self.state["jobs"])
        self.assertEqual(state["deadline"], self.state["deadline"])
        self.assertEqual(state["diagnostics"][0]["remote_id"], "new-request")
        self.assertEqual(state["diagnostics"][0]["http_status"], 504)
        self.assertNotIn("fixture-secret", json.dumps(state))

    def test_recovered_response_must_match_original_inputs_and_keeps_usage(self):
        folder = self.runs.folder(self.key)
        source = folder / "diagnostic-1"
        source.mkdir()
        (folder / "target.pdb").write_text("fixture target")
        (source / "request.json").write_text('{"input_pdb": "changed"}')
        (source / "response-body.txt").write_text('{"output_pdb": "fixture result"}')
        self.state["diagnostics"] = [
            dict(
                id="diagnostic-1",
                source_job="backbone-1",
                http_status=200,
                curl_exit_code=0,
                remote_id="recovered",
            )
        ]
        self.runs.write(self.state)
        with self.assertRaisesRegex(ValueError, "inputs differ"):
            self.runs.adopt_diagnostic(self.key, "diagnostic-1")
        (source / "request.json").write_text(
            (folder / "backbone-1" / "request.json").read_text()
        )
        with patch("binder_studio.providers.prepare_generated"):
            state = self.runs.adopt_diagnostic(self.key, "diagnostic-1")
        self.assertEqual(state["status"], "running")
        self.assertEqual(state["remote_requests"], self.state["remote_requests"])
        self.assertEqual(state["deadline"], self.state["deadline"])
        self.assertEqual(state["jobs"][0]["prior_remote_id"], "earlier")
        self.assertEqual(state["jobs"][0]["remote_id"], "recovered")
        self.assertTrue((folder / "backbone-1" / "response.json").exists())

    def test_original_limit_prevents_probe(self):
        self.state["limits"]["max_remote_requests"] = 2
        self.runs.write(self.state)
        with (
            patch("sys.argv", self.args),
            patch.dict("os.environ", {"NVIDIA_API_KEY": "fixture"}),
            patch.object(probe.subprocess, "run") as curl,
        ):
            with self.assertRaisesRegex(ValueError, "allowance"):
                probe.main()
            curl.assert_not_called()

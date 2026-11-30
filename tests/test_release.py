"""Public-demo integrity, unchanged evidence, package defaults and execution boundaries."""

import copy
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from email.message import Message
from types import SimpleNamespace

from binder_studio.demo import import_demo
from binder_studio.environment import resources, load_environment, is_demo
from binder_studio.workspace import open_workspace
from binder_studio.review_data import stage_report


def http_response(store, workspace, method, path, payload=None):
    """Exercise the real HTTP dispatch without opening a socket."""
    from binder_studio.web import handler

    cls = handler(
        store,
        workspace,
        resources() / "examples/synthetic.json",
        resources() / "examples",
    )
    request = object.__new__(cls)
    request.path = path
    request.command = method
    request.request_version = "HTTP/1.1"
    request.requestline = f"{method} {path} HTTP/1.1"
    request.server = SimpleNamespace(server_port=8766)
    request.headers = Message()
    request.headers["Host"] = "127.0.0.1:8766"
    body = json.dumps(payload or {}).encode()
    request.headers["Content-Type"] = "application/json"
    request.headers["Content-Length"] = str(len(body))
    request.rfile = io.BytesIO(body)
    request.wfile = io.BytesIO()
    getattr(request, "do_" + method)()
    raw = request.wfile.getvalue()
    head, body = raw.split(b"\r\n\r\n", 1)
    return int(head.split()[1]), json.loads(body)


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.workspace = self.root / "demo"

    def test_real_demo_stage_records_match_http_and_original_outcomes(self):
        manifest = import_demo(self.workspace)
        store, live, agents = open_workspace(self.workspace)
        key = manifest["campaign_id"]
        reports = []
        status, runs = http_response(store, self.workspace, "GET", "/api/live/" + key)
        self.assertEqual(status, 200)
        self.assertEqual(runs, live.list(key))
        for run in reversed(runs):
            if run.get("kind") == "reference_control":
                continue
            for n in range(1, run["round"] + 1):
                reports.append(stage_report(run, n))
        self.assertEqual([len(r["candidates"]) for r in reports], [2, 2, 2, 2, 4, 4])
        latest = next(r for r in runs if r.get("kind") != "reference_control")
        chosen = [
            c["id"]
            for c in latest["candidates"]
            if c.get("selection", {}).get("selected")
        ]
        self.assertEqual(chosen, ["backbone-1-candidate-2"])
        self.assertEqual(manifest["control_runs"], 3)
        self.assertTrue(agents.view(key)["messages"])
        for name, expected in manifest["files"].items():
            if name.startswith("live/"):
                self.assertEqual(
                    hashlib.sha256((self.workspace / name).read_bytes()).hexdigest(),
                    expected,
                )

    def test_demo_refuses_ui_and_direct_execution_even_with_keys(self):
        m = import_demo(self.workspace)
        store, live, agents = open_workspace(self.workspace)
        key = m["campaign_id"]
        from binder_studio.decisions import recommend, advance
        from binder_studio import providers, reference, matched_control, analysis

        run = live.list(key)[0]
        before = (self.workspace / "live" / run["id"] / "state.json").read_bytes()
        with (
            patch.dict(
                os.environ,
                OPENAI_API_KEY="unused",
                NVIDIA_API_KEY="unused",
                BOLTZ_API_KEY="unused",
            ),
            patch.object(
                providers,
                "request",
                create=True,
                side_effect=AssertionError("Network forbidden"),
            ),
        ):
            for action in [
                lambda: agents.ask(key, "adviser", "New work", "a" * 32),
                lambda: recommend(agents, key, "a" * 32),
                lambda: advance(agents, run["id"]),
                lambda: live.step(run["id"]),
                lambda: live.write(run),
                lambda: reference.create_control(live, store, run["id"], {}),
                lambda: reference.create_diagnostic_control(
                    live, store, agents, key, {}, "test"
                ),
                lambda: matched_control.create(
                    live, store, agents, key, run["id"], {}, "test"
                ),
                lambda: analysis.run_checks(agents, key, ["geometry"]),
                lambda: store.command(key, store.get(key)["version"], "one"),
            ]:
                with self.assertRaisesRegex(ValueError, "read-only"):
                    action()
            status, result = http_response(
                store,
                self.workspace,
                "POST",
                "/api/agents/recommend",
                {"campaign_id": key, "request_id": "a" * 32},
            )
            self.assertEqual(status, 400)
            self.assertIn("read-only", result["error"])
        self.assertEqual(
            before, (self.workspace / "live" / run["id"] / "state.json").read_bytes()
        )
        self.assertEqual(
            http_response(store, self.workspace, "GET", "/api/workspace")[1]["mode"],
            "saved-demo",
        )

    def test_import_does_not_overwrite_or_accept_changed_artifacts(self):
        import_demo(self.workspace)
        with self.assertRaisesRegex(ValueError, "never overwritten"):
            import_demo(self.workspace)
        source = resources() / "examples/mbp/demo/mbp-demo.tar.gz"
        bad = self.root / "bad.tar.gz"
        with tarfile.open(source) as original, tarfile.open(bad, "w:gz") as out:
            for member in original.getmembers():
                data = original.extractfile(member).read()
                if member.name == "campaign.json":
                    data += b" "
                member.size = len(data)
                out.addfile(member, io.BytesIO(data))
        target = self.root / "bad-output"
        with self.assertRaisesRegex(ValueError, "integrity"):
            import_demo(target, bad)
        self.assertFalse(target.exists())

    def test_archive_paths_cannot_escape(self):
        bad = self.root / "bad.tar.gz"
        with tarfile.open(bad, "w:gz") as out:
            member = tarfile.TarInfo("../escape")
            member.size = 1
            out.addfile(member, io.BytesIO(b"x"))
        with self.assertRaisesRegex(ValueError, "unsafe"):
            import_demo(self.workspace, bad)
        self.assertFalse((self.root / "escape").exists())

    def test_environment_is_literal_and_existing_values_win(self):
        env = self.root / ".env"
        env.write_text(
            'OPENAI_API_KEY="literal value"\nSTUDIO_WORKSPACE="space folder"\nNVIDIA_API_KEY=$(echo-secret)\n'
        )
        with patch.dict(os.environ, {"OPENAI_API_KEY": "existing"}, clear=True):
            load_environment(env)
            self.assertEqual(os.environ["OPENAI_API_KEY"], "existing")
            self.assertEqual(os.environ["NVIDIA_API_KEY"], "$(echo-secret)")
            self.assertEqual(os.environ["STUDIO_WORKSPACE"], "space folder")

    def test_defaults_are_workspace_local_and_case_exists(self):
        with patch.dict(os.environ, {}, clear=True):
            store, live, agents = open_workspace(self.root / "fresh")
            self.assertEqual(
                agents.profile.parent, (self.root / "fresh/config").resolve()
            )
            self.assertTrue(agents.config()["model"])
            registry = json.loads(
                agents.profile.with_name("science-cases.json").read_text()
            )
            self.assertTrue(all(Path(p).is_file() for p in registry))


if __name__ == "__main__":
    unittest.main()

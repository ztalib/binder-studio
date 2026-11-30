import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from binder_studio import launch
from binder_studio.workspace import open_workspace
from binder_studio.environment import is_demo
from test_release import http_response


class LauncherTests(unittest.TestCase):
    def test_demo_imports_once_and_reopens_without_changing_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder) / "demo"
            for _ in range(2):
                with (
                    patch.object(
                        sys, "argv", ["launch", "demo", "--workspace", str(workspace)]
                    ),
                    patch.object(launch.web, "main") as server,
                ):
                    launch.main()
                    server.assert_called_once()
                self.assertTrue(is_demo(workspace))
                self.assertEqual(len(open_workspace(workspace)[0].ids()), 1)
            with (
                patch.object(
                    sys, "argv", ["launch", "new", "--workspace", str(workspace)]
                ),
                patch.object(launch.web, "main") as server,
            ):
                with self.assertRaises(SystemExit):
                    launch.main()
                server.assert_not_called()

    def test_new_workspace_and_stale_campaign_routes(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder) / "live"

            def open_server():
                store, _, _ = open_workspace(workspace)
                self.assertEqual(store.ids(), [])

            with (
                patch.object(
                    sys, "argv", ["launch", "new", "--workspace", str(workspace)]
                ),
                patch.object(launch.web, "main", side_effect=open_server),
            ):
                launch.main()
            store, _, _ = open_workspace(workspace)
            for route in ("af3", "analysis", "agents", "campaigns"):
                status, result = http_response(
                    store,
                    workspace,
                    "GET",
                    "/api/" + route + "/previous-workspace-campaign",
                )
                self.assertEqual(status, 404)
                self.assertEqual(result["error"], "Unknown campaign.")
            (workspace / "keep.txt").write_text("saved work")
            with (
                patch.object(
                    sys, "argv", ["launch", "demo", "--workspace", str(workspace)]
                ),
                patch.object(launch.web, "main") as server,
            ):
                with self.assertRaises(SystemExit):
                    launch.main()
                server.assert_not_called()
            self.assertEqual((workspace / "keep.txt").read_text(), "saved work")

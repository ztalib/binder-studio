"""Stop must target a real Studio listener without harming another process."""

import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from binder_studio import launch


class StopIdentityTests(unittest.TestCase):
    def test_module_identity_including_paths_with_spaces(self):
        for command, expected in [
            ("/a folder/python3.11 -m binder_studio.launch new", True),
            ("/usr/bin/python3 -m binder_studio.web --port 9000", True),
            ("/usr/bin/python3 -m http.server 9000", False),
            ("/usr/bin/python3 -c \"print(' -m binder_studio.launch')\"", False),
            ("/bin/sh -c python -m binder_studio.launch new", False),
            ("", False),
        ]:
            with (
                self.subTest(command=command),
                patch.object(
                    launch.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess([], 0, command, ""),
                ),
            ):
                self.assertEqual(launch.studio_process(123), expected)


@unittest.skipUnless(shutil.which("lsof"), "Stop integration requires lsof")
class StopServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name) / "workspace with spaces"
        self.env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]

    def start(self, module, *args):
        process = subprocess.Popen(
            [sys.executable, "-m", module, *map(str, args)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=self.env,
        )

        def cleanup():
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)

        self.addCleanup(cleanup)
        deadline = time.monotonic() + 10
        while process.pid not in launch.listener_pids(self.port):
            if process.poll() is not None or time.monotonic() > deadline:
                self.fail("Test server failed to listen")
            time.sleep(0.05)
        return process

    def stop(self):
        return subprocess.run(
            [str(Path("run.sh").resolve()), "stop", "--port", str(self.port)],
            capture_output=True,
            text=True,
            timeout=10,
            env=self.env,
        )

    def test_stop_restart_preserves_data_and_repeated_stop_is_harmless(self):
        for _ in range(2):
            process = self.start(
                "binder_studio.launch",
                "new",
                "--workspace",
                self.workspace,
                "--port",
                self.port,
            )
            marker = self.workspace / "saved-marker.txt"
            if marker.exists():
                self.assertEqual(marker.read_text(), "saved results")
            else:
                marker.write_text("saved results")
            stopped = self.stop()
            self.assertEqual(stopped.returncode, 0, stopped.stderr)
            self.assertIn(f"PID {process.pid}", stopped.stdout)
            process.wait(timeout=5)
            self.assertEqual(marker.read_text(), "saved results")
        again = self.stop()
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("Nothing to stop", again.stdout)

    def test_unrelated_listener_is_not_killed(self):
        process = self.start(
            "http.server",
            self.port,
            "--bind",
            "127.0.0.1",
            "--directory",
            self.temp.name,
        )
        stopped = self.stop()
        self.assertNotEqual(stopped.returncode, 0)
        self.assertIn("refusing to stop", stopped.stderr)
        self.assertIsNone(process.poll())

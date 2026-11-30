import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from binder_studio.review import begin, check, review_rows, sign_off


class ReviewTests(unittest.TestCase):
    def test_failed_then_passing_turn_preserves_evidence_and_versioned_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path.cwd()
            self.addCleanup(os.chdir, cwd)
            os.chdir(tmp)

            def git(*args):
                return subprocess.run(["git", *args], check=True, capture_output=True)

            git("init", "-q")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "fixture@example.invalid")
            Path(".gitignore").write_text(".studio/\n__pycache__/\n")
            folder = Path(".studio/reviews")
            key = begin(
                folder, "Check a coding change", "An intentional failure is visible."
            )
            Path("tests").mkdir()
            test = Path("tests/test_value.py")
            test.write_text(
                "import unittest\nclass Value(unittest.TestCase):\n    def test_one(self): self.assertEqual(1, 2)\n"
            )
            git("add", ".")
            git("commit", "-qm", "Exercise a failed check")
            self.assertFalse(check(folder, key, False))
            test.write_text(test.read_text().replace("1, 2", "1, 1") + "\n# Fixed\n")
            git("add", "tests")
            git("commit", "-qm", "Correct the fixture")
            self.assertTrue(check(folder, key, False))
            row = review_rows(folder)[0]
            self.assertEqual(
                [a["status"] for a in row["attempts"]], ["failed", "passed"]
            )
            self.assertIn("AssertionError", row["attempts"][0]["checks"][-1]["output"])
            self.assertEqual(row["walkthroughs"], [])
            with self.assertRaises(ValueError):
                sign_off(folder, key, "unverified", "note")
            sign_off(
                folder, key, row["attempts"][1]["head"], "Fixture walkthrough note"
            )
            self.assertEqual(
                review_rows(folder)[0]["walkthroughs"][0]["note"],
                "Fixture walkthrough note",
            )
            os.chdir(cwd)

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from binder_studio.campaign import Campaigns, Conflict


def fixture():
    return {
        "objective": "Review arbitrary local IDs",
        "rounds": [
            {"label": "First", "reason": "Set the baseline", "records": ["z", "q"]},
            {"label": "Second", "reason": "Add another", "records": ["q", "w"]},
            {"label": "Third", "reason": "Add a fourth", "records": ["v"]},
        ],
    }


class CampaignTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "state.sqlite"
        self.now = 100
        self.store = self.reopen()
        self.limits = dict(rounds=2, requests=3, seconds=10)

    def reopen(self):
        return Campaigns(self.path, clock=lambda: self.now)

    def start(self, mode="one", case=None):
        state = self.store.create(case or fixture(), self.limits)
        self.key = state["id"]
        return self.store.command(self.key, state["version"], mode)

    def finish_steps(self, count=8):
        for _ in range(count):
            self.store.step(self.key)
        return self.store.get(self.key)

    def test_manual_review_and_immutable_fresh_inputs(self):
        case = fixture()
        self.start(case=case)
        case["rounds"][0]["records"] = []
        state = self.finish_steps()
        self.assertEqual((state["status"], state["seen"]), ("review", ["z", "q"]))
        self.assertEqual(self.store.step(self.key), state)

    def test_cap_and_replay(self):
        self.start("bounded")
        with patch("socket.socket", side_effect=AssertionError("Network access")):
            result = self.finish_steps()
            self.assertEqual(result["reason"], "Round limit reached.")
            self.assertEqual(result["requests"], 3)
            self.assertEqual(result["completed"][1]["reused"], 1)
            self.assertEqual(self.reopen().step(self.key), result)

    def test_smaller_request_budget_stops_before_reservation(self):
        self.limits["requests"] = 2
        self.start("bounded")
        state = self.finish_steps()
        self.assertEqual((len(state["completed"]), state["requests"]), (1, 2))
        self.assertIn("evidence read limit", state["reason"])

    def test_restart_after_reserve_and_concurrent_clients(self):
        self.start("bounded")
        state = self.store.step(self.key)
        self.assertEqual((state["stage"], state["requests"]), ("collect", 2))
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda _: self.reopen().step(self.key), range(8)))
        final = self.store.get(self.key)
        self.assertEqual((final["requests"], len(final["completed"])), (3, 2))
        self.assertEqual(final["seen"], ["z", "q", "w"])

    def test_clock_does_not_reset_on_pause_or_restart(self):
        self.start()
        state = self.store.step(self.key)
        self.store.command(self.key, state["version"], "pause")
        self.now += 11
        state = self.reopen().get(self.key)
        expired = self.reopen().command(self.key, state["version"], "one")
        self.assertEqual(expired["reason"], "Elapsed time limit reached.")
        self.assertFalse(expired["completed"])
        self.assertEqual(expired["requests"], 2)

    def test_worker_honors_deadline_mid_round(self):
        self.start("bounded")
        self.store.step(self.key)
        self.now += 10
        self.assertEqual(self.finish_steps()["reason"], "Elapsed time limit reached.")

    def test_stale_click_and_manual_finish(self):
        state = self.start()
        self.store.step(self.key)
        with self.assertRaises(Conflict):
            self.store.command(self.key, state["version"], "one")
        state = self.store.get(self.key)
        closed = self.store.command(self.key, state["version"], "finish")
        self.assertEqual(self.finish_steps(), closed)

    def test_no_new_evidence(self):
        case = fixture()
        case["rounds"][1]["records"] = ["q"]
        self.start("bounded", case)
        self.assertIn("No new", self.finish_steps()["reason"])

    def test_case_specific_values_are_outside_shared_code(self):
        case = fixture()
        case["rounds"][0]["records"] = ["chain-Z/207", "chain-Y/18"]
        self.start(case=case)
        self.assertEqual(self.finish_steps()["seen"], case["rounds"][0]["records"])
        example = Path("examples/synthetic.json")
        if example.exists():
            example_ids = json.loads(example.read_text())["rounds"][0]["records"]
            for source in [
                *Path("binder_studio").glob("*.py"),
                *Path("binder_studio").glob("*.html"),
                *Path("binder_studio").glob("*.js"),
                Path("notebooks/manual.ipynb"),
            ]:
                for record in example_ids:
                    self.assertNotIn(record, source.read_text())

    def test_names_do_not_change_scientific_identity_or_reused_evidence(self):
        state = self.store.create(
            fixture(), self.limits, name="First test", timezone="America/Los_Angeles"
        )
        key = state["id"]
        self.assertEqual(state["display"]["number"], 1)
        self.assertEqual(state["display"]["created_date"], "1969-12-31")
        renamed = self.store.rename(key, state["version"], "Renamed test")
        for field in ("id", "case_fingerprint", "case", "evidence", "seen", "limits"):
            self.assertEqual(renamed[field], state[field])
        self.assertEqual(renamed["events"][:-1], state["events"])
        self.assertEqual(renamed["display"]["number"], 1)
        self.assertEqual(self.reopen().get(key), renamed)
        second = self.store.create(fixture(), self.limits)
        self.assertEqual(second["display"]["number"], 2)

    def test_label_backfill_preserves_legacy_records(self):
        import sqlite3

        state = self.store.create(fixture(), self.limits)
        with sqlite3.connect(self.path) as db:
            original = db.execute(
                "SELECT state FROM campaigns WHERE id=?", (state["id"],)
            ).fetchone()[0]
            db.execute("DELETE FROM campaign_labels")
        reopened = self.reopen().get(state["id"])
        with sqlite3.connect(self.path) as db:
            self.assertEqual(
                db.execute(
                    "SELECT state FROM campaigns WHERE id=?", (state["id"],)
                ).fetchone()[0],
                original,
            )
        self.assertEqual(reopened["display"]["number"], 1)

    def test_unknown_controls_and_unbounded_inputs_rejected(self):
        for value in (0, True, -1, 10001):
            with self.assertRaises(ValueError):
                self.store.create(fixture(), dict(self.limits, requests=value))
        with self.assertRaises(ValueError):
            self.store.create(dict(fixture(), provider="anything"), self.limits)
        self.assertEqual(self.store.ids(), [])


if __name__ == "__main__":
    unittest.main()

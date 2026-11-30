"""Case approval and stage records stay identical across operator surfaces."""

import copy
import json
from pathlib import Path
import unittest
import importlib.util
from unittest.mock import patch

from binder_studio import providers
from binder_studio.review_data import stage_report, round_summary
from binder_studio.structures import candidate_view
import test_agents

ROOT = test_agents.ROOT
import test_scientific_execution


@unittest.skipUnless(
    all(importlib.util.find_spec(n) for n in ("gemmi", "numpy", "Bio", "scipy")),
    "Install the dev extra for scientific checks",
)
class ScientificSurfaceTests(unittest.TestCase):
    def test_exact_case_grant_covers_full_fanout_and_cannot_change_on_retry(self):
        fixture = test_agents.AgentTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        spec = json.loads((ROOT / "examples/mbp/science.json").read_text())
        Path(fixture.temp.name, "science-cases.json").write_text(
            json.dumps([str(ROOT / "examples/mbp/science.json")])
        )
        state, _ = fixture.ask()
        entry = state["messages"][-1]
        self.assertEqual(
            fixture.agent.science_protocol(fixture.key, entry["settings"]), spec
        )
        state = fixture.agent.authorize_run(
            fixture.key,
            entry["id"],
            seconds=600,
            expected_cap_usd=10,
            science_spec=spec,
        )
        grant = state["messages"][-1]["run_authorization"]
        self.assertEqual(grant["new_scientific_requests"], 5)
        self.assertEqual(grant["fold_protocol"]["samples"], 3)
        changed = copy.deepcopy(spec)
        changed["complex"]["samples"] = 2
        with self.assertRaisesRegex(ValueError, "different run allowance"):
            fixture.agent.authorize_run(
                fixture.key,
                entry["id"],
                seconds=600,
                expected_cap_usd=10,
                science_spec=changed,
            )
        with patch.object(providers, "mpnn_location"):
            accepted = fixture.agent.accept(fixture.key, entry["id"], execute=True)
        run = fixture.live.get(accepted["messages"][-1]["run_id"])
        self.assertEqual(run["science_spec"]["spec"], spec)
        self.assertEqual(run["science_plan"]["complex_samples"], 6)
        self.assertEqual(run["limits"]["max_remote_requests"], 5)

    def test_full_stage_report_counts_and_all_sample_viewer_preserve_evidence(self):
        fixture = test_scientific_execution.ScienceExecutionTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        state = fixture.finish()
        before = copy.deepcopy(state)
        report = stage_report(state, 1)
        self.assertEqual(len(report["stages"]), 9)
        self.assertEqual([s["measured"] for s in report["stages"]], [1] * 8 + [0])
        self.assertEqual(report["candidates"][0]["stages"][2]["label"], "Measured")
        self.assertEqual(round_summary([state])[0]["complex_samples"], 3)
        for sample in [1, 2, 3]:
            view = candidate_view(
                fixture.live, state["id"], state["candidates"][0]["id"], sample
            )
            self.assertEqual(view["sample"], sample)
            self.assertEqual(view["evidence_type"], "fixture data")
            self.assertEqual(len(view["traces"]), 4)
        self.assertEqual(fixture.live.get(state["id"]), before)

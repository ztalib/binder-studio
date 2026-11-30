"""Fresh-target onboarding preserves provenance and never invents scientific success."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_evidence import atom

from binder_studio.campaign import Campaigns
from binder_studio.case_spec import fanout
from binder_studio.providers import generation_body_assembly
from binder_studio.target_import import (
    diagnostic_protocol,
    fetch_structure,
    import_target,
    surface_evidence,
)


def coordinates():
    return (
        "\n".join(
            atom(i, "X", i + 10 if i < 10 else i + 15, i * 3.8) for i in range(1, 25)
        )
        + "\nEND\n"
    )


class TargetImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Campaigns(Path(self.tmp.name) / "campaigns.sqlite")
        self.case = dict(
            objective="Explain target and function. " * 40,
            rounds=[],
            metadata={"workflow": "new_target"},
        )
        self.state = self.store.create(
            self.case, dict(rounds=2, requests=3, seconds=300)
        )

    def imported(self):
        with patch(
            "binder_studio.target_import.fetch_structure",
            return_value=("1ABC", coordinates()),
        ):
            return import_target(
                self.store, self.state["id"], self.state["version"], "1ABC", "X"
            )

    def test_brief_only_draft_survives_restart_without_fake_round(self):
        self.assertEqual(
            self.store.get(self.state["id"])["case"]["objective"],
            self.case["objective"],
        )
        self.assertEqual(self.state["completed"], [])
        with self.assertRaisesRegex(ValueError, "Import your target"):
            self.store.command(self.state["id"], self.state["version"], "bounded")

    def test_author_gaps_preserved_and_provider_mapping_is_contiguous(self):
        state = self.imported()
        ev = state["evidence"]["target-surface"]
        self.assertEqual(ev["residue_map"][9]["author_residue"], "25")
        self.assertEqual(ev["residue_map"][9]["residue"], "10")
        settings = dict(state["case"]["design_defaults"], hotspots=["5", "6"])
        spec = diagnostic_protocol(self.store, state["id"], settings)
        self.assertEqual(spec["selection"]["authority"], "diagnostic_only")
        self.assertEqual(spec["site"]["role"], "diagnostic")
        self.assertEqual(fanout(spec, 1, 2)["provider_submissions"], 5)
        state = self.store.prepare(state["id"], state["version"], settings)
        pdb = self.store.target_input(state["id"], state["preparations"][0]["id"])
        self.assertEqual(
            generation_body_assembly(pdb, settings, 17, spec)["contigs"],
            "X1-24/0 60-90",
        )
        self.assertEqual(len(self.store.get(state["id"])["case"]["assets"]), 2)
        from binder_studio.evidence import evaluate

        assets = {
            entry["sha256"]: self.store._asset(entry["sha256"])
            for entry in state["case"]["assets"]
        }
        self.assertEqual(
            evaluate(state["case"]["evidence"]["target-surface"], assets), ev
        )

    def test_stale_or_repeated_import_cannot_replace_evidence(self):
        state = self.imported()
        with self.assertRaisesRegex(ValueError, "already imported"):
            self.imported()
        self.assertEqual(self.store.get(state["id"])["evidence"], state["evidence"])

    def test_ambiguous_chain_requires_selection_and_bad_ids_never_fetch(self):
        with self.assertRaisesRegex(ValueError, "Choose a target chain"):
            surface_evidence(coordinates() + atom(90, "Y", 1, 0), "")
        for accession in ("https://evil.example", "../bad", "", "1ABC/secret"):
            with patch("binder_studio.target_import.urlopen") as call:
                with self.assertRaises(ValueError):
                    fetch_structure(accession)
                call.assert_not_called()

    def test_mmCIF_and_pdb_have_same_prepared_coordinates(self):
        import gemmi

        pdb = coordinates()
        cif = gemmi.read_pdb_string(pdb).make_mmcif_document().as_string()
        self.assertEqual(surface_evidence(pdb, "X")[0], surface_evidence(cif, "X")[0])

    def test_non_target_case_retains_round_requirement(self):
        with self.assertRaisesRegex(ValueError, "between 1 and 100"):
            self.store.create(
                dict(objective="A generic local-record case", rounds=[]),
                dict(rounds=2, requests=3, seconds=300),
            )

    def test_adviser_proposal_and_run_grant_use_the_custom_target(self):
        import json
        from binder_studio.agents import Agents
        from binder_studio.live import LiveRuns
        from binder_studio.decisions import recommend, schema

        state = self.imported()
        live = LiveRuns(self.tmp.name)
        agent = Agents(self.tmp.name, self.store, live)
        answer = {
            k: []
            if v["type"] == "array"
            else 0
            if v["type"] in ("integer", "number")
            else ""
            for k, v in schema()["properties"].items()
        }
        answer.update(
            action="run_design",
            summary="Test a small exposed patch.",
            rationale="A diagnostic experiment; no binding is established.",
            evidence_ids=["target-surface"],
            hotspots=["5", "6"],
            seed=17,
            backbones=1,
            sequences=2,
            binder_min_length=60,
            binder_max_length=90,
            sampling_temperature=0.1,
            decision_test=dict(
                measurement="Compare fold consistency and site contacts across three samples.",
                if_supported="Repeat with a new seed",
                otherwise="Change the hotspot patch",
            ),
        )
        response = {
            "choices": [
                {"finish_reason": "stop", "message": {"content": json.dumps(answer)}}
            ]
        }
        with (
            patch.dict(
                "os.environ",
                {
                    "OPENAI_API_KEY": "fixture",
                    "NVIDIA_API_KEY": "fixture",
                    "BOLTZ_API_KEY": "fixture",
                },
            ),
            patch("binder_studio.agents.call_model", return_value=response) as model,
            patch("binder_studio.readiness.require_ready"),
            patch(
                "binder_studio.providers.mpnn_location",
                return_value=Path(self.tmp.name),
            ),
        ):
            result = recommend(agent, state["id"], "1" * 32, "run_design", "discovery")
            entry = result["messages"][-1]
            self.assertEqual(entry["status"], "completed", entry.get("error"))
            self.assertEqual(model.call_count, 2)
            proposal_context = json.loads(
                model.call_args_list[0].args[0]["messages"][1]["content"]
            )["context"]
            self.assertEqual(proposal_context["round_history"], [])
            self.assertIn("target-surface", proposal_context["available_evidence_ids"])
            self.assertIn(
                "empty round_history",
                model.call_args_list[1].args[0]["messages"][-1]["content"],
            )
            view = agent.view(state["id"])
            protocol = view["science_protocol"]
            self.assertEqual(protocol["selection"]["authority"], "diagnostic_only")
            agent.authorize_run(
                state["id"],
                entry["id"],
                seconds=600,
                expected_cap_usd=10,
                science_spec=protocol,
                fold_protocol=protocol["fold"],
            )
            agent.accept(state["id"], entry["id"], execute=True)
            run = live.list(state["id"])[0]
            self.assertEqual(run["initial_backbones"], 1)
            self.assertEqual(run["sequences_per_backbone"], 2)
            self.assertEqual(run["science_spec"]["spec"]["components"][0]["chain"], "X")
            self.assertEqual(run["remote_requests"], 0)

"""Verify residue identity, contact geometry and durable evidence across restarts."""

import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from binder_studio.campaign import Campaigns
from binder_studio.evidence import evaluate, load_case, read_pdb


def atom(serial, chain, residue, x, insertion=" ", name="ALA"):
    return f"ATOM  {serial:5d}  CA  {name} {chain}{residue:4d}{insertion}   {x:8.3f}{0:8.3f}{0:8.3f}{1:6.2f}{20:6.2f}           C  "


def tiny_case():
    text = "\n".join(
        (atom(1, "X", -2, 0), atom(2, "Z", 35, 4, "A"), atom(3, "Z", 36, 10))
    )
    sha = hashlib.sha256(text.encode()).hexdigest()
    definition = dict(
        title="Contacts",
        operation="interface_contacts",
        source="https://example.org/reference",
        asset=sha,
        target_chain="X",
        reference_chain="Z",
        cutoff_angstrom=5,
    )
    return {
        "objective": "Measure an explicit contact",
        "assets": [dict(path="input.pdb", sha256=sha)],
        "evidence": {"contacts": definition},
        "rounds": [
            dict(
                label="Inspect",
                reason="Measure the selected pair",
                records=["contacts"],
            )
        ],
    }, {sha: text}


class EvidenceTests(unittest.TestCase):
    def test_geometry_uses_declared_chains_and_author_ids(self):
        case, assets = tiny_case()
        result = evaluate(case["evidence"]["contacts"], assets)
        self.assertEqual(
            result["contacts"],
            [dict(target_residue="-2", reference_residue="35A", distance_angstrom=4)],
        )
        spec = copy.deepcopy(case["evidence"]["contacts"])
        spec.update(target_chain="Z", reference_chain="X")
        reverse = evaluate(spec, assets)
        self.assertEqual(reverse["patch"][0]["residue"], "35A")
        self.assertNotEqual(result["fingerprint"], reverse["fingerprint"])
        spec["cutoff_angstrom"] = 3
        self.assertEqual(evaluate(spec, assets)["contacts"], [])

    def test_multiple_models_rejected(self):
        case, assets = tiny_case()
        with self.assertRaises(ValueError):
            read_pdb(
                "MODEL        1\n"
                + next(iter(assets.values()))
                + "\nENDMDL\nMODEL        2\n"
            )

    def test_unknown_operation_and_damaged_input_rejected(self):
        case, assets = tiny_case()
        with tempfile.TemporaryDirectory() as tmp:
            store = Campaigns(Path(tmp) / "db")
            changed = copy.deepcopy(case)
            changed["evidence"]["contacts"]["operation"] = "remote_design"
            with self.assertRaises(ValueError):
                store.create(changed, dict(rounds=1, requests=1, seconds=100), assets)
            with self.assertRaises(ValueError):
                store.create(
                    case,
                    dict(rounds=1, requests=1, seconds=100),
                    {next(iter(assets)): "wrong bytes"},
                )

    def test_frozen_assets_replay_without_source_folder_or_network(self):
        case, assets = tiny_case()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "db"
            store = Campaigns(path)
            state = store.create(case, dict(rounds=1, requests=1, seconds=100), assets)
            key = state["id"]
            store.command(key, state["version"], "one")
            store.step(key)
            assets.clear()
            with patch("socket.socket", side_effect=AssertionError("Network call")):
                reopened = Campaigns(path)
                result = reopened.step(key)
                self.assertEqual(
                    result["evidence"]["contacts"]["contacts"][0]["distance_angstrom"],
                    4,
                )
                self.assertEqual(reopened.step(key), result)

    def test_evaluator_change_keeps_completed_evidence(self):
        case, assets = tiny_case()
        with tempfile.TemporaryDirectory() as tmp:
            store = Campaigns(Path(tmp) / "db")
            state = store.create(case, dict(rounds=1, requests=1, seconds=100), assets)
            store.command(state["id"], state["version"], "one")
            with patch("binder_studio.campaign.EVALUATOR_VERSION", "new"):
                with self.assertRaises(ValueError):
                    store.step(state["id"])
            self.assertEqual(store.get(state["id"])["requests"], 0)

    def test_case_asset_checksum_and_directory_boundary(self):
        case, assets = tiny_case()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "case.json").write_text(json.dumps(case))
            (root / "input.pdb").write_text(next(iter(assets.values())))
            self.assertEqual(load_case(root / "case.json"), (case, assets))
            (root / "input.pdb").write_text("changed")
            with self.assertRaises(ValueError):
                load_case(root / "case.json")
            case["assets"][0]["path"] = "../outside.pdb"
            (root / "case.json").write_text(json.dumps(case))
            with self.assertRaises(ValueError):
                load_case(root / "case.json")

    def test_public_reference_regression(self):
        case, assets = load_case("examples/mbp/case.json")
        with tempfile.TemporaryDirectory() as tmp:
            store = Campaigns(Path(tmp) / "db")
            state = store.create(case, dict(rounds=2, requests=3, seconds=100), assets)
            store.command(state["id"], state["version"], "bounded")
            for _ in range(4):
                state = store.step(state["id"])
            self.assertEqual((state["requests"], len(state["completed"])), (3, 2))
            inventory = state["evidence"]["1svx-construct"]
            self.assertEqual(
                [
                    (c["chain"], c["resolved"], len(c["missing"]))
                    for c in inventory["chains"]
                ],
                [("B", 369, 26), ("A", 157, 12)],
            )
            contact = state["evidence"]["1svx-interface"]
            self.assertEqual(
                (len(contact["patch"]), len(contact["contacts"])), (17, 42)
            )
            self.assertEqual(
                state["completed"][0]["evidence_fingerprints"]["1svx-interface"],
                state["completed"][1]["evidence_fingerprints"]["1svx-interface"],
            )
            self.assertEqual(state["advice"]["kind"], "Rule-based evidence review")
            self.assertTrue(state["advice"]["outstanding"])

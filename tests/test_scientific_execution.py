"""Full-stage labelled fixture through the actual runner; no paid transports."""

import copy
import hashlib
from io import BytesIO
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from binder_studio import providers
from binder_studio.live import LiveRuns
from binder_studio.scientific_jobs import SCREEN_URL
from test_case_spec import fixture_spec


def protein_pdb(chains):
    import gemmi

    model = gemmi.Model(1)
    for name, (sequence, points) in chains.items():
        chain = gemmi.Chain(name)
        for i, (letter, point) in enumerate(zip(sequence, points, strict=True), 1):
            residue = gemmi.Residue()
            residue.name, residue.seqid = (
                {"A": "ALA", "G": "GLY"}[letter],
                gemmi.SeqId(i, " "),
            )
            for atom_name, delta, element in [
                ("N", -0.2, "N"),
                ("CA", 0, "C"),
                ("C", 0.2, "C"),
                ("O", 0.3, "O"),
            ]:
                atom = gemmi.Atom()
                atom.name = atom_name
                atom.element = gemmi.Element(element)
                atom.pos = gemmi.Position(point[0] + delta, point[1], point[2])
                residue.add_atom(atom)
            chain.add_residue(residue)
        model.add_chain(chain)
    structure = gemmi.Structure()
    structure.add_model(model)
    return structure.make_pdb_string()


class ScienceFixture:
    """Explicit synthetic coordinates and deterministic fixture-provider receipts."""

    def __init__(self):
        self.q = [[0, 0, 0], [2, 0, 0], [0, 2, 0]]
        self.w = [[0, 0, 3], [2, 0, 3], [0, 2, 3]]
        self.b = [[4, 1, 1], [5, 2, 1], [4, 2, 2]]
        self.target = protein_pdb(dict(Q=("AAA", self.q), W=("GGG", self.w)))
        self.generated = protein_pdb(
            dict(A=("AAA", self.b), B=("AAAGGG", self.q + self.w))
        )
        reference = protein_pdb(
            dict(
                X=("AAA", self.q),
                Y=("GGG", self.w),
                P=("A", [[1, 1, 1]]),
                R=("AAA", self.b),
            )
        )
        sha = hashlib.sha256(reference.encode()).hexdigest()
        self.assets = {sha: reference}
        self.spec = fixture_spec()
        self.spec.update(target_sha256=hashlib.sha256(self.target.encode()).hexdigest())
        self.spec["components"].append(
            dict(
                id="partner", chain="W", sequence="GGG", source_residues=["1", "2", "3"]
            )
        )
        self.spec["occlusion"] = dict(
            role="gate",
            reason="Synthetic blocking fixture.",
            recipe=dict(
                fit_chains=dict(X="Q", Y="W"),
                anchor_chains=["P"],
                binder_chains=["Z"],
                receptor_chains=["R"],
                anchor_radius_angstrom=12,
                fit_rmsd_max_angstrom=1,
                collision_angstrom=2.5,
            ),
            references=[
                dict(
                    id="synthetic-receptor",
                    asset=sha,
                    sequences=dict(X="AAA", Y="GGG", P="A", R="AAA"),
                    source="Synthetic fixture",
                )
            ],
        )
        self.spec["panel"] = dict(
            role="rank",
            reason="Synthetic two-target panel.",
            intended=["on"],
            off_targets=["off"],
            protocol="protein-library-screen-no-template-v1",
            model_version="pipeline:fixture:1",
            targets=[
                dict(
                    id=t,
                    sequences=dict(Q="AAA", W="GGG"),
                    region_chains=["W"],
                    source="Synthetic fixture",
                )
                for t in ["on", "off"]
            ],
        )
        self.spec["selection"].update(
            authority="diagnostic_only",
            receipt="Synthetic test authorization",
            rank_order=["selectivity_desc", "breadth_asc", "fold_rmsd_asc", "id_asc"],
        )
        self.settings = dict(
            seed=1,
            chain="Q",
            hotspots=["2"],
            binder_min_length=3,
            binder_max_length=3,
        )
        self.calls, self.jobs, self.accepted = [], {}, {}
        self.lose_screen_ack = False
        self.missing_sample = False
        self.fail_download = False
        self.pipeline_version = "1"

    def sequence(self, *args, **kwargs):
        return [dict(sequence="AAA", header="synthetic")]

    def structure(self, entities):
        return protein_pdb(
            {
                c: (e["value"], self.q if c == "Q" else self.w if c == "W" else self.b)
                for e in entities
                for c in e["chain_ids"]
            }
        )

    def request(self, method, url, **kwargs):
        body = kwargs.get("body")
        self.calls.append((method, url, copy.deepcopy(body)))

        def reply(data):
            return SimpleNamespace(json=lambda: data, status_code=200, headers={})

        if url == providers.NVIDIA_URL:
            return reply(dict(output_pdb=self.generated))
        if url.endswith("estimate-cost"):
            return reply(dict(estimated_cost_usd="0.01"))
        if method == "POST":
            key = body["idempotency_key"]
            if key not in self.accepted:
                remote = ("screen-" if url == SCREEN_URL else "prediction-") + str(
                    len(self.jobs) + 1
                )
                self.accepted[key] = remote
                self.jobs[remote] = copy.deepcopy(body)
            if url == SCREEN_URL and self.lose_screen_ack:
                self.lose_screen_ack = False
                raise TimeoutError("Synthetic lost accepted screen reply")
            return reply(dict(id=self.accepted[key]))
        if url.startswith(SCREEN_URL):
            parts = url[len(SCREEN_URL) + 1 :].split("/")
            remote = parts[0]
            request = self.jobs[remote]
            if len(parts) == 2:
                return reply(
                    dict(
                        has_more=False,
                        data=[
                            dict(
                                id="result-" + remote,
                                external_id=request["proteins"][0]["id"],
                                entities=request["proteins"][0]["entities"],
                                artifacts=dict(
                                    structure=dict(
                                        url=f"https://fixture.invalid/{remote}/structure"
                                    ),
                                    archive=dict(
                                        url=f"https://fixture.invalid/{remote}/archive"
                                    ),
                                ),
                            )
                        ],
                    )
                )
            return reply(
                dict(
                    id=remote,
                    status="succeeded",
                    livemode=True,
                    pipeline="fixture",
                    pipeline_version=self.pipeline_version,
                    input=dict(target=request["target"]),
                )
            )
        if url.startswith(providers.BOLTZ_URL):
            remote = url.rsplit("/", 1)[-1]
            request = self.jobs[remote]
            count = request["input"]["num_samples"]
            if self.missing_sample and len(request["input"]["entities"]) > 1:
                count -= 1
            return reply(
                dict(
                    id=remote,
                    model=request["model"],
                    version="fixture-1",
                    status="succeeded",
                    livemode=True,
                    output=dict(
                        all_sample_results=[
                            dict(
                                structure=dict(
                                    url=f"https://fixture.invalid/{remote}/{i}"
                                ),
                                metrics=dict(ptm=0.8, iptm=0.7, complex_plddt=0.9),
                            )
                            for i in range(count)
                        ]
                    ),
                )
            )
        if not url.startswith("https://fixture.invalid/"):
            raise AssertionError("Unexpected transport: " + url)
        remote, kind = url[len("https://fixture.invalid/") :].split("/")
        request = self.jobs[remote]
        if self.fail_download:
            self.fail_download = False
            raise TimeoutError("Synthetic interrupted download")
        if remote.startswith("prediction"):
            return SimpleNamespace(text=self.structure(request["input"]["entities"]))
        entities = request["target"]["entities"] + request["proteins"][0]["entities"]
        if kind == "structure":
            return SimpleNamespace(text=self.structure(entities))
        import numpy as np

        n = sum(len(e["value"]) * len(e["chain_ids"]) for e in entities)
        buffer = BytesIO()
        np.savez(
            buffer,
            pae=np.full((n, n), 2.0 if request["proteins"][0]["id"] == "on" else 8.0),
        )
        archive = BytesIO()
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("result/pae.npz", buffer.getvalue())
        return SimpleNamespace(content=archive.getvalue())


@unittest.skipUnless(
    importlib.util.find_spec("gemmi") and importlib.util.find_spec("Bio"),
    "Scientific dependencies",
)
class ScienceExecutionTests(unittest.TestCase):
    def setUp(self):
        self.fixture = ScienceFixture()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.live = LiveRuns(self.temp.name)
        self.store = SimpleNamespace(
            get=lambda key: dict(
                preparations=[dict(id="p", settings=self.fixture.settings)]
            ),
            target_input=lambda *args: self.fixture.target,
        )
        with (
            patch.object(providers, "mpnn_location"),
            patch.dict("os.environ", NVIDIA_API_KEY="fixture", BOLTZ_API_KEY="fixture"),
        ):
            state = self.live.create(
                self.store,
                "campaign",
                "p",
                backbones=1,
                sequences=1,
                max_rounds=1,
                max_cost_usd=1,
                science_spec=self.fixture.spec,
                reference_assets=self.fixture.assets,
            )
        state["evidence_type"] = "fixture data"
        self.key = state["id"]
        self.live.write(state)

    def advance(self):
        with (
            patch.object(providers, "json_request", self.fixture.request),
            patch.object(providers, "design_sequences", self.fixture.sequence),
        ):
            self.live.step(self.key)
        return self.live.get(self.key)

    def finish(self):
        for _ in range(30):
            state = self.advance()
            if state["status"] != "running":
                return state
        self.fail("Fixture did not finish its bounded stage sequence")

    def test_full_loop_keeps_samples_decisions_rank_and_exact_request_count(self):
        state = self.finish()
        self.assertEqual(state["status"], "awaiting_review", state["reason"])
        c = state["candidates"][0]
        self.assertEqual(
            (c["folding"]["completed_samples"], c["complex"]["completed_samples"]),
            (3, 3),
        )
        self.assertEqual(c["occlusion"]["passing_comparisons"], 3)
        self.assertEqual(c["panel_ranking"]["selectivity_angstrom"], 6)
        self.assertEqual(c["scientific_assessment"]["decision"], "eligible")
        self.assertFalse(c["scientific_assessment"]["wetlab_ready"])
        self.assertEqual(
            (state["remote_requests"], state["limits"]["max_remote_requests"]), (5, 5)
        )
        self.assertAlmostEqual(state["reserved_usd"], 0.08)
        self.assertEqual(c["complex"]["evidence_type"], "fixture data")
        before = len(self.fixture.calls)
        self.advance()
        self.assertEqual(len(self.fixture.calls), before)

    def test_out_of_panel_backbone_stops_before_sequence_or_prediction(self):
        state = self.live.get(self.key)
        state["settings"].update(binder_min_length=20, binder_max_length=30)
        self.live.write(state)
        state = self.finish()
        self.assertEqual(state["status"], "blocked")
        self.assertIn("outside the approved panel", state["reason"])
        self.assertEqual([j["kind"] for j in state["jobs"]], ["generate"])
        self.assertEqual(state["remote_requests"], 1)

    def test_lost_screen_ack_restart_reuses_job_budget_and_deadline(self):
        self.fixture.lose_screen_ack = True
        state = self.finish()
        self.assertEqual(state["status"], "blocked")
        deadline, reserved = state["deadline"], state["reserved_usd"]
        self.live = LiveRuns(self.temp.name)
        self.live.resume(self.key)
        state = self.finish()
        self.assertEqual(state["status"], "awaiting_review", state["reason"])
        self.assertEqual(
            (len(self.fixture.jobs), state["remote_requests"], state["deadline"]),
            (4, 5, deadline),
        )
        self.assertEqual(reserved, 0.06)
        posts = [
            body
            for method, url, body in self.fixture.calls
            if method == "POST" and url == SCREEN_URL
        ]
        self.assertEqual(posts[0], posts[1])

    def test_missing_complex_sample_holds_and_starts_no_target_screens(self):
        self.fixture.missing_sample = True
        state = self.finish()
        self.assertEqual(state["status"], "blocked")
        c = state["candidates"][0]
        self.assertEqual(c["complex"]["completed_samples"], 2)
        self.assertEqual(c["scientific_assessment"]["decision"], "hold")
        self.assertFalse(
            any(remote.startswith("screen") for remote in self.fixture.jobs)
        )

    def test_partial_download_and_corrupt_artifact_keep_the_original_jobs(self):
        self.fixture.fail_download = True
        state = self.finish()
        self.assertEqual(state["status"], "blocked")
        before = len(self.fixture.jobs)
        self.live.resume(self.key)
        state = self.finish()
        self.assertEqual(state["status"], "awaiting_review", state["reason"])
        self.assertEqual(
            (before, len(self.fixture.jobs), state["remote_requests"]), (1, 4, 5)
        )
        from binder_studio.scientific_jobs import retained_artifact

        path = self.live.folder(self.key) / (state["candidates"][0]["id"] + "-fold")
        (path / "sample-1.cif").write_text("corrupted fixture")
        with self.assertRaisesRegex(ValueError, "integrity receipt"):
            retained_artifact(
                path,
                "sample-1.cif",
                lambda: self.fail(
                    "A corrupt cache cannot trigger a silent replacement"
                ),
            )

    def test_allowance_and_case_change_block_before_new_submissions(self):
        state = self.live.get(self.key)
        state["limits"]["max_cost_usd"] = 0.01
        self.live.write(state)
        state = self.finish()
        self.assertEqual(state["status"], "blocked")
        self.assertEqual((state["remote_requests"], len(self.fixture.jobs)), (1, 0))
        state["science_spec"]["spec"]["complex"]["samples"] = 2
        self.live.write(state)
        self.live.resume(self.key)
        self.assertIn("case changed", self.advance()["reason"])
        self.assertEqual(len(self.fixture.jobs), 0)

    def test_tampered_backbone_and_changed_screen_version_block(self):
        state = self.advance()
        path = self.live.folder(self.key) / "backbone-1/designed-complex.pdb"
        original = path.read_text()
        path.write_text(original + "REMARK changed\n")
        self.assertIn("backbone changed", self.advance()["reason"])
        path.write_text(original)
        self.live.resume(self.key)
        self.fixture.pipeline_version = "changed"
        state = self.finish()
        self.assertEqual(state["status"], "blocked")
        self.assertIn("pipeline version", state["reason"])
        self.assertEqual(
            state["candidates"][0]["scientific_assessment"]["decision"], "hold"
        )

    def test_stage_rejection_skips_expensive_panels_and_counts_them(self):
        spec = self.fixture.spec
        # Test-only frozen gate: no authority is installed in any real campaign.
        spec["site"].update(role="gate", iptm_min=0.9)
        state = self.live.get(self.key)
        from binder_studio.case_spec import snapshot
        from binder_studio.review import save

        state["science_spec"] = snapshot(spec)
        save(self.live.folder(self.key) / "scientific-case.json", state["science_spec"])
        self.live.write(state)
        state = self.finish()
        self.assertEqual(state["status"], "awaiting_review", state["reason"])
        self.assertEqual(
            state["candidates"][0]["scientific_assessment"]["decision"], "reject"
        )
        self.assertEqual(sum(j["status"] == "skipped" for j in state["jobs"]), 2)
        self.assertEqual(state["remote_requests"], 3)


if __name__ == "__main__":
    unittest.main()

"""Prospective selection follows case authority and exact declared ordering."""

import copy
import unittest

from binder_studio.evaluation import rank_candidates, rank_panel
from binder_studio.evidence import digest
from test_case_spec import fixture_spec


def selection_spec(order=None, authority="exploratory_selection", limit=2):
    spec = fixture_spec()
    spec["panel"] = dict(
        role="rank",
        reason="Synthetic comparison panel.",
        intended=["on"],
        off_targets=["off"],
        protocol="protein-library-screen-no-template-v1",
        model_version="pipeline:fixture:1",
        targets=[
            dict(id=t, sequences=dict(Q="AAA"), region_chains=["Q"], source="Fixture")
            for t in ("on", "off")
        ],
    )
    spec["selection"] = dict(
        authority=authority,
        receipt="Synthetic policy receipt" if authority else None,
        limit=limit,
        rank_order=order
        or ["selectivity_desc", "breadth_asc", "fold_rmsd_asc", "id_asc"],
    )
    return spec


def candidate(
    spec, key, *, backbone=None, selectivity=5, breadth=2, fold=1, decision="eligible"
):
    return dict(
        id=key,
        backbone=backbone or key,
        scientific_assessment=dict(decision=decision, policy_fingerprint=digest(spec)),
        panel_ranking=dict(selectivity_angstrom=selectivity, breadth_angstrom=breadth),
        folding=dict(worst_rmsd_angstrom=fold),
    )


class ProspectiveSelectionTests(unittest.TestCase):
    def test_fold_tiebreak_and_id_are_deterministic_without_mutation(self):
        spec = selection_spec()
        rows = [
            candidate(spec, "a", fold=3),
            candidate(spec, "c", fold=1),
            candidate(spec, "b", fold=1),
        ]
        before = copy.deepcopy((spec, rows))
        result = rank_candidates(spec, rows)
        self.assertEqual(result["ranked"], ["b", "c", "a"])
        self.assertEqual(result["selected"], ["b", "c"])
        self.assertEqual(result["policy_fingerprint"], digest(spec))
        self.assertEqual(result["rank_order"], spec["selection"]["rank_order"])
        self.assertEqual(before, (spec, rows))

    def test_configured_order_is_not_a_fixed_sort(self):
        spec = selection_spec(
            ["fold_rmsd_asc", "breadth_asc", "selectivity_desc", "id_asc"],
            "qualified_selection",
        )
        rows = [
            candidate(spec, "high-selectivity", selectivity=100, fold=5),
            candidate(spec, "better-fold", selectivity=1, fold=1),
        ]
        self.assertEqual(
            rank_candidates(spec, rows)["ranked"], ["better-fold", "high-selectivity"]
        )
        spec = selection_spec(["breadth_asc", "id_asc"])
        rows = [
            candidate(spec, "a", breadth=3, fold=None, selectivity=None),
            candidate(spec, "b", breadth=2, fold=None, selectivity=None),
        ]
        self.assertEqual(rank_candidates(spec, rows)["ranked"], ["b", "a"])

    def test_rejected_missing_nonfinite_and_stale_never_rank(self):
        spec = selection_spec()
        rows = [
            candidate(spec, "ok"),
            candidate(spec, "reject", decision="reject"),
            candidate(spec, "held", decision="hold"),
            candidate(spec, "missing", fold=None),
            candidate(spec, "nan", fold=float("nan")),
            candidate(spec, "infinity", breadth=float("inf")),
            candidate(spec, "bool", fold=True),
            candidate(spec, "stale"),
        ]
        rows[-1]["scientific_assessment"]["policy_fingerprint"] = "old-policy"
        result = rank_candidates(spec, rows)
        self.assertEqual(result["ranked"], ["ok"])
        self.assertEqual(result["candidates"][1]["decision"], "reject")
        for row in result["candidates"][2:]:
            self.assertEqual(row["decision"], "hold")
            self.assertIsNone(row["rank"])
            self.assertFalse(row["selected"])

    def test_no_authority_or_diagnostic_only_cannot_shortlist(self):
        for authority in (None, "diagnostic_only"):
            with self.subTest(authority=authority):
                spec = selection_spec(authority=authority)
                result = rank_candidates(spec, [candidate(spec, "a")])
                self.assertEqual(result["ranked"], [])
                self.assertEqual(result["selected"], [])
                self.assertEqual(result["candidates"][0]["decision"], "hold")

    def test_diversity_prioritizes_distinct_backbones_then_fills_remainder(self):
        spec = selection_spec(limit=3)
        rows = [
            candidate(spec, "a", backbone="same", selectivity=9),
            candidate(spec, "b", backbone="same", selectivity=8),
            candidate(spec, "c", backbone="other", selectivity=7),
            candidate(spec, "d", backbone="third", selectivity=6),
        ]
        result = rank_candidates(spec, rows)
        self.assertEqual(result["ranked"], ["a", "b", "c", "d"])
        self.assertEqual(result["selected"], ["a", "c", "d"])
        spec["selection"]["limit"] = 4
        for row in rows:
            row["scientific_assessment"]["policy_fingerprint"] = digest(spec)
        self.assertEqual(rank_candidates(spec, rows)["selected"], ["a", "c", "d", "b"])

    def test_historical_parity_and_no_prospective_historical_shortlist(self):
        spec = selection_spec(
            ["selectivity_desc", "breadth_asc", "id_asc"], "historical_replay"
        )
        rows = [candidate(spec, "a", fold=100), candidate(spec, "b", fold=0.01)]
        result = rank_candidates(spec, rows)
        self.assertEqual(result["authority"], "historical_replay")
        self.assertEqual(result["selected"], [])
        self.assertEqual(result["ranked"], [])
        self.assertTrue(
            all(r["decision"] == "historical" for r in result["candidates"])
        )
        old_rows = [
            dict(
                id=r["id"],
                backbone=r["backbone"],
                eligibility="eligible",
                folding=r["folding"],
                scores={
                    "on": dict(value=2, model_version="fixture"),
                    "off": dict(value=8, model_version="fixture"),
                },
            )
            for r in rows
        ]
        historical = rank_panel(old_rows, intended=["on"], off_targets=["off"], limit=2)
        self.assertEqual(historical["ranked"], ["a", "b"])
        self.assertEqual(historical["selected"], ["a", "b"])
        self.assertEqual(historical["authority"], "historical_replay")

    def test_duplicate_identity_and_missing_backbone(self):
        spec = selection_spec()
        row = candidate(spec, "a")
        with self.assertRaises(ValueError):
            rank_candidates(spec, [row, row])
        row.pop("backbone")
        self.assertEqual(rank_candidates(spec, [row])["selected"], [])

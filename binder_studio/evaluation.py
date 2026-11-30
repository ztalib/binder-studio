"""Complete-panel rank and backbone-diverse selection from the original notebook.

Historical reproduction only: this function does not grant prospective scientific
authority, invent a cutoff, or insert folding into old ranks.
"""

import copy
import math


def rank_panel(candidates, *, intended, off_targets, limit):
    if (not intended or not off_targets or len(set(intended + off_targets)) != len(intended + off_targets)
            or type(limit) is not int or limit < 1):
        raise ValueError("A selectivity rank requires a distinct, nonempty intended and off-target panel.")
    if len({r["id"] for r in candidates}) != len(candidates):
        raise ValueError("Duplicate candidate identity.")
    rows = copy.deepcopy(candidates)
    versions = set()
    for row in rows:
        values = row.get("scores", {})
        missing = [t for t in intended + off_targets if t not in values or values[t].get("value") is None]
        for t in intended + off_targets:
            if t in missing:
                continue
            value = values[t]["value"]
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or not values[t].get("model_version"):
                missing.append(t)
            else:
                versions.add(values[t]["model_version"])
        row.update(rank=None, finalist=False, breadth_angstrom=None, selectivity_angstrom=None, missing=missing)
        if row.get("eligibility") == "reject":
            row.update(decision="reject", reason="Rejected by the declared upstream gate.")
        elif row.get("eligibility") != "eligible" or missing:
            row.update(decision="hold", reason="Complete the required candidate/target evidence.")
        else:
            breadth = max(values[t]["value"] for t in intended)
            row.update(breadth_angstrom=breadth,
                       selectivity_angstrom=min(values[t]["value"] for t in off_targets) - breadth,
                       decision="ranked", reason="Historical exploratory ordering; no binding/selectivity gate applied.")
    if len(versions) > 1:
        for row in rows:
            if row["decision"] == "ranked":
                row.update(decision="hold", reason="Panel scores use different model versions.",
                           breadth_angstrom=None, selectivity_angstrom=None)
    ranked = sorted((r for r in rows if r["decision"] == "ranked"),
                    key=lambda r: (-r["selectivity_angstrom"], r["breadth_angstrom"], r["id"]))
    for index, row in enumerate(ranked, 1):
        row["rank"] = index
    first, remainder, backbones = [], [], set()
    for row in ranked:
        if row["backbone"] not in backbones:
            first.append(row)
            backbones.add(row["backbone"])
        else:
            remainder.append(row)
    selected = (first + remainder)[:limit]
    for row in selected:
        row["finalist"] = True
    return dict(algorithm="historical-selectivity-breadth-diversity-v1", intended=intended,
                off_targets=off_targets, limit=limit, candidates=rows,
                ranked=[r["id"] for r in ranked], selected=[r["id"] for r in selected],
                authority="historical_replay", reason="Exploratory order reproduced; prospective selection requires a frozen authority policy.")


def rank_candidates(spec, candidates):
    """Apply a frozen prospective policy to saved eligible candidate evidence.

    Historical panel calculations remain in ``rank_panel``. A diagnostic or
    historical authority never grants a prospective shortlist here.
    """
    from .case_spec import validate
    from .evidence import digest

    spec = validate(spec)
    policy = spec["selection"]
    authority, order = policy["authority"], policy["rank_order"]
    fingerprint = digest(spec)
    actionable = authority in ("exploratory_selection", "qualified_selection")
    if len({c["id"] for c in candidates}) != len(candidates):
        raise ValueError("Duplicate candidate identity.")
    rows, scores, backbones = [], {}, {}
    for candidate in candidates:
        key = candidate["id"]
        assessment = candidate.get("scientific_assessment") or {}
        row = dict(id=key, decision="hold", reason="", rank=None, selected=False)
        rows.append(row)
        if assessment.get("decision") == "reject":
            row.update(
                decision="reject",
                reason=assessment.get("reason")
                or "Rejected by the saved scientific assessment.",
            )
            continue
        if not actionable:
            row.update(
                decision="historical" if authority == "historical_replay" else "hold",
                reason="Historical replay only; no prospective shortlist."
                if authority == "historical_replay"
                else "No prospective selection authority.",
            )
            continue
        if assessment.get("decision") != "eligible":
            row["reason"] = (
                assessment.get("reason")
                or "A saved eligible scientific assessment is required."
            )
            continue
        if assessment.get("policy_fingerprint") != fingerprint:
            row["reason"] = (
                "Saved assessment does not match the frozen scientific policy."
            )
            continue
        if candidate.get("backbone") is None:
            row["reason"] = "Backbone identity is required for diverse selection."
            continue
        panel = candidate.get("panel_ranking") or {}
        metrics = {
            "selectivity_desc": panel.get("selectivity_angstrom"),
            "breadth_asc": panel.get("breadth_angstrom"),
            "fold_rmsd_asc": (candidate.get("folding") or {}).get(
                "worst_rmsd_angstrom"
            ),
        }
        missing = [
            name
            for name in order
            if name != "id_asc"
            and (
                type(metrics[name]) not in (int, float)
                or not math.isfinite(metrics[name])
            )
        ]
        if missing:
            row["reason"] = (
                "Missing or nonfinite required ranking metric: "
                + ", ".join(missing)
                + "."
            )
            continue
        scores[key] = tuple(
            key
            if name == "id_asc"
            else -metrics[name]
            if name == "selectivity_desc"
            else metrics[name]
            for name in order
        )
        backbones[key] = candidate["backbone"]
        row.update(
            decision="ranked",
            reason="Eligible under the saved "
            + authority
            + " policy; not measured binding.",
        )
    ranked = sorted(
        (r for r in rows if r["decision"] == "ranked"), key=lambda r: scores[r["id"]]
    )
    first, remainder, seen = [], [], set()
    for index, row in enumerate(ranked, 1):
        row["rank"] = index
        backbone = backbones[row["id"]]
        if backbone not in seen:
            first.append(row)
            seen.add(backbone)
        else:
            remainder.append(row)
    selected = (first + remainder)[: policy["limit"]]
    for row in selected:
        row["selected"] = True
    return dict(
        algorithm="case-prospective-rank-diversity-v1",
        authority=authority,
        rank_order=copy.deepcopy(order),
        policy_fingerprint=fingerprint,
        limit=policy["limit"],
        candidates=rows,
        ranked=[r["id"] for r in ranked],
        selected=[r["id"] for r in selected],
        reason="Prospective computational shortlist; not wet-lab validation."
        if actionable
        else "Historical replay only; no prospective shortlist."
        if authority == "historical_replay"
        else "No prospective selection authority.",
    )

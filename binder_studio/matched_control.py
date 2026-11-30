"""Case-defined known-pair setup/scoring; LiveRuns remains the only worker."""

from .environment import require_writable

import copy
import fcntl
import hashlib
import json
import math
import statistics
import time
from uuid import uuid4

from . import case_spec, reference
from .evidence import digest
from .review import save


def create(runs, store, agents, key, parent_id, protocol, authorization):
    """Freeze two matched prediction requests under a fresh explicit bounded grant."""
    require_writable(runs.root.parent)
    if not isinstance(authorization, str) or not authorization.strip():
        raise ValueError("Record authorization for the matched control.")
    seconds, extra = (
        protocol.get("max_seconds"),
        protocol.get("max_additional_cost_usd"),
    )
    criterion = protocol.get("median_dockq_min")
    if type(criterion) not in (int, float) or not 0 < criterion <= 1:
        raise ValueError("Declare the case's reference-pose comparison criterion.")
    if (
        type(seconds) is not int
        or not 60 <= seconds <= 1800
        or type(extra) not in (int, float)
        or not math.isfinite(extra)
        or not 0 < extra <= 10
    ):
        raise ValueError("Bound this control to 30 minutes and at most $10 additional.")
    path = agents.path(key)
    with (
        open(path.with_suffix(".lock"), "a") as agent_lock,
        open(runs.root / "allowance.lock", "a") as lock,
    ):
        fcntl.flock(agent_lock, fcntl.LOCK_EX)
        fcntl.flock(lock, fcntl.LOCK_EX)
        parent = runs.get(parent_id)
        if parent["campaign_id"] != key or not parent.get("science_spec"):
            raise ValueError("Select a scientific round in this campaign.")
        target = (runs.folder(parent_id) / "target.pdb").read_text()
        spec = case_spec.verify_target(parent["science_spec"]["spec"], target)
        if parent["science_spec"] != case_spec.snapshot(spec):
            raise ValueError("Parent scientific protocol fingerprint changed.")
        if len(spec["components"]) != 1:
            raise ValueError(
                "This reference-preparation adapter currently requires one target component."
            )
        fingerprint = digest(
            dict(parent=parent_id, protocol=protocol, science=parent["science_spec"])
        )
        history = runs.list(key)
        previous = next(
            (r for r in history if r.get("protocol_fingerprint") == fingerprint), None
        )
        if previous:
            return previous
        if parent["status"] not in ("completed", "awaiting_review") or any(
            r["status"] in ("running", "blocked") for r in history
        ):
            raise ValueError("Complete or resolve active scientific work first.")
        agent = agents.get(key)
        grants = agent.get("control_authorizations", [])
        grant = next(
            (g for g in grants if g["protocol_fingerprint"] == fingerprint), None
        )
        if any(
            not (runs.folder(g["run_id"]) / "state.json").exists() and g != grant
            for g in grants
        ):
            raise ValueError("Recover the pending control grant first.")
        cap, external = agents.total_allowance(key)
        prior_cost = max(r["reserved_usd"] for r in history)
        prior_requests = max(r["remote_requests"] for r in history)
        available_cap = (
            min(cap, agent["profile"]["max_total_cost_usd"])
            - external
            - agent["profile"]["max_agent_cost_usd"]
        )
        if grant is None:
            grant = dict(
                time=time.time(),
                run_id=uuid4().hex,
                protocol_fingerprint=fingerprint,
                deadline=time.time() + seconds,
                reason=authorization,
                prior_reserved_usd=prior_cost,
                prior_remote_requests=prior_requests,
                scientific_cost_cap_usd=min(prior_cost + extra, available_cap),
                request_limit=max(agent["compute_request_limit"], prior_requests) + 2,
            )
        if grant["deadline"] - time.time() < 60:
            raise ValueError(
                "The matched-control grant expired; retries do not renew it."
            )
        if (
            grant["scientific_cost_cap_usd"] <= prior_cost
            or grant["scientific_cost_cap_usd"] > available_cap + 1e-9
            or grant["prior_remote_requests"] != prior_requests
            or grant["prior_reserved_usd"] != prior_cost
        ):
            raise ValueError("Campaign commitments cannot fit this matched control.")
        campaign = store.get(key)
        if protocol["asset_sha256"] not in {
            a["sha256"] for a in campaign["case"].get("assets", [])
        }:
            raise ValueError("Reference must be a saved asset of this case.")
        reference.check_scorer()
        chains = dict(
            reference=spec["binder_chain"], target=spec["components"][0]["chain"]
        )
        source = store._asset(protocol["asset_sha256"])
        if hashlib.sha256(source.encode()).hexdigest() != protocol["asset_sha256"]:
            raise ValueError("Deposited reference asset fingerprint differs.")
        native, _, mapping = reference.prepare_reference(
            source, protocol, request_chains=chains
        )
        mapped = {m["role"]: m for m in mapping}
        component = spec["components"][0]
        if (
            mapped["target"]["sequence"] != component["sequence"]
            or mapped["target"]["source_residue_ids"] != component["source_residues"]
        ):
            raise ValueError(
                "Control reference does not match the exact campaign target construct."
            )
        folder = runs.folder(grant["run_id"])
        (folder / "reference").mkdir(parents=True, exist_ok=True)
        (folder / "target.pdb").write_text(target)
        (folder / "reference/designed-complex.pdb").write_text(native)
        save(folder / "scientific-case.json", parent["science_spec"])
        save(folder / "control-protocol.json", dict(protocol, kind="matched_science"))
        save(folder / "mapping.json", mapping)
        candidate = dict(
            id="known-reference",
            kind="known_reference",
            sequence=mapped["reference"]["sequence"],
            backbone="reference",
            round=1,
            status="awaiting_prediction",
        )
        state = dict(
            id=grant["run_id"],
            campaign_id=key,
            parent_run_id=parent_id,
            kind="reference_control",
            created_at=time.time(),
            round=1,
            status="running",
            reason="Running the known reference with the saved scientific prediction protocols.",
            protocol=dict(protocol, kind="matched_science"),
            protocol_fingerprint=fingerprint,
            authorization=authorization,
            deadline=grant["deadline"],
            science_spec=copy.deepcopy(parent["science_spec"]),
            fold_protocol=copy.deepcopy(spec["fold"]),
            settings=copy.deepcopy(parent["settings"]),
            policy=copy.deepcopy(parent["policy"]),
            prior_reserved_usd=prior_cost,
            reserved_usd=prior_cost,
            prior_remote_requests=prior_requests,
            remote_requests=prior_requests,
            nvidia_requests=max(r["nvidia_requests"] for r in history),
            boltz_requests=max(r["boltz_requests"] for r in history),
            limits=dict(
                parent["limits"],
                max_cost_usd=grant["scientific_cost_cap_usd"],
                max_remote_requests=grant["request_limit"],
                max_backbones=0,
                max_candidates=1,
                max_rounds=1,
                max_seconds=seconds,
            ),
            candidates=[candidate],
            jobs=[
                dict(
                    id="reference",
                    kind="reference",
                    status="completed",
                    round=1,
                    designed_sha256=digest(native),
                    geometry=dict(binder_chain=spec["binder_chain"]),
                ),
                dict(
                    id="known-reference-fold",
                    candidate_id="known-reference",
                    backbone="reference",
                    kind="fold",
                    status="planned",
                    round=1,
                ),
                dict(
                    id="known-reference",
                    backbone="reference",
                    kind="predict",
                    status="planned",
                    round=1,
                ),
            ],
            recommendations=[],
            events=[],
            evidence_type="actual prediction",
            billing_note="Two matched Boltz requests; all previous science, AI and AF3 commitments retained. No generation or AF3 request.",
        )
        if grant not in grants:
            agent.setdefault("control_authorizations", []).append(grant)
            agent["compute_request_limit"] = grant["request_limit"]
            save(path, agent)
        runs.write(state, state["reason"])
        return state


def complete(runs, state):
    """Compare every retained complex sample; do not invent a selection cutoff."""
    folder = runs.folder(state["id"])
    candidate = state["candidates"][0]
    spec = state["science_spec"]["spec"]
    if json.loads((folder / "control-protocol.json").read_text()) != state["protocol"]:
        raise ValueError("Control comparison criterion changed after acceptance.")
    from .scientific_jobs import retained_artifact

    for sample in candidate.get("complex", {}).get("samples", []):
        retained_artifact(
            folder / candidate["id"], f"sample-{sample['sample']}.cif", lambda: b""
        )
    reference_job = next(j for j in state["jobs"] if j["id"] == "reference")
    if (
        digest((folder / "reference/designed-complex.pdb").read_text())
        != reference_job["designed_sha256"]
    ):
        raise ValueError("Deposited scoring coordinates changed after acceptance.")
    if (
        candidate.get("folding", {}).get("status") != "complete"
        or candidate.get("complex", {}).get("execution") != "complete"
    ):
        raise ValueError("Complete all matched folding and complex samples first.")
    mapping = {c: c for c in [spec["binder_chain"], spec["components"][0]["chain"]]}
    comparisons = [
        dict(
            sample=s["sample"],
            **reference.score_dockq(
                folder / candidate["id"] / f"sample-{s['sample']}.cif",
                folder / "reference/designed-complex.pdb",
                chain_map=mapping,
            ),
        )
        for s in candidate["complex"]["samples"]
    ]
    candidate["reference_comparisons"] = comparisons
    median = statistics.median(s["dockq"] for s in comparisons)
    state.update(
        status="completed",
        median_dockq=median,
        verdict="Reference pose recovered"
        if median >= state["protocol"]["median_dockq_min"]
        else "Reference pose criterion not met",
        reason=f"Matched control complete: {len(comparisons)} complex samples, median DockQ {median:.3f}. All folding samples retained. This checks the deposited pose, not binding strength.",
    )
    save(folder / "reference-comparisons.json", comparisons)
    runs.write(state, state["reason"])

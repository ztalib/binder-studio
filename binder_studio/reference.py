"""Prepare and score a case-defined known-pair control using the shared live runner."""

from .environment import require_writable

import fcntl
import copy
import time
from uuid import uuid4
from importlib.metadata import version

from .evidence import digest
from .review import save


def create_diagnostic_control(runs, store, agents, key, protocol, authorization):
    """Explicitly authorize a small case-defined mutant panel, preserving all usage."""
    require_writable(runs.root.parent)
    if not isinstance(authorization, str) or not authorization.strip():
        raise ValueError("Record the operator's authorization for this control panel.")
    variants = protocol.get("variants", [])
    if protocol.get("kind") != "variant_diagnostic" or not 1 <= len(variants) <= 3:
        raise ValueError("Declare one to three diagnostic variants.")
    if not 60 <= protocol["max_seconds"] <= 1800:
        raise ValueError("Keep the diagnostic window within 30 minutes.")
    path = agents.path(key)
    with (
        open(path.with_suffix(".lock"), "a") as agent_lock,
        open(runs.root / "allowance.lock", "a") as lock,
    ):
        fcntl.flock(agent_lock, fcntl.LOCK_EX)
        fcntl.flock(lock, fcntl.LOCK_EX)
        history = runs.list(key)
        fingerprint = digest(protocol)
        previous = next(
            (r for r in history if r.get("protocol_fingerprint") == fingerprint), None
        )
        if previous:
            return previous
        if not history or any(r["status"] in ("running", "blocked") for r in history):
            raise ValueError(
                "Complete or resolve scientific work before a diagnostic panel."
            )
        parent = history[0]
        agent = agents.get(key)
        reservation = next(
            (
                a
                for a in agent.get("control_authorizations", [])
                if a["protocol_fingerprint"] == fingerprint
            ),
            None,
        )
        unresolved = [
            a
            for a in agent.get("control_authorizations", [])
            if not (runs.folder(a["run_id"]) / "state.json").exists()
        ]
        if unresolved and reservation not in unresolved:
            raise ValueError(
                "Recover the pending control authorization before a different panel."
            )
        deadline = (
            reservation["deadline"]
            if reservation
            else min(agent["deadline"], time.time() + protocol["max_seconds"])
        )
        if deadline - time.time() < 60:
            raise ValueError("Renew the review window before the diagnostic panel.")
        cap = (
            agent["profile"]["max_total_cost_usd"]
            - agent["profile"]["max_agent_cost_usd"]
        )
        if parent["reserved_usd"] >= cap:
            raise ValueError("The original campaign cap cannot fit a diagnostic panel.")
        campaign = store.get(key)
        if protocol["asset_sha256"] not in {
            a["sha256"] for a in campaign["case"].get("assets", [])
        }:
            raise ValueError("Control reference is not an asset of this campaign.")
        check_scorer()
        native, target, mapping = prepare_reference(
            store._asset(protocol["asset_sha256"]), protocol
        )
        ref = next(m for m in mapping if m["role"] == "reference")
        candidates = []
        for index, variant in enumerate(variants):
            if type(variant["seed"]) is not int or not 0 <= variant["seed"] < 2**32:
                raise ValueError("Declare a fixed non-negative seed.")
            position = ref["source_residue_ids"].index(str(variant["residue"]))
            sequence = list(ref["sequence"])
            if (
                sequence[position] != variant["from"]
                or variant["to"] not in "ACDEFGHIKLMNPQRSTVWY"
            ):
                raise ValueError(
                    "Variant does not match the deposited reference residue."
                )
            sequence[position] = variant["to"]
            candidates.append(
                dict(
                    id=f"variant-{index + 1}",
                    kind="mutant_diagnostic",
                    label=variant["label"],
                    mutation=variant,
                    seed=variant["seed"],
                    sequence="".join(sequence),
                    backbone="reference",
                    round=1,
                    status="awaiting_prediction",
                )
            )
        # This is an explicit extension for this named panel, never a reset on retry.
        old_limit = (
            reservation["prior_request_limit"]
            if reservation
            else agent["compute_request_limit"]
        )
        new_limit = (
            reservation["request_limit"]
            if reservation
            else max(old_limit, parent["remote_requests"]) + len(candidates)
        )
        identifier = reservation["run_id"] if reservation else uuid4().hex
        folder = runs.folder(identifier)
        (folder / "reference").mkdir(parents=True, exist_ok=True)
        (folder / "target.pdb").write_text(target)
        (folder / "reference/designed-complex.pdb").write_text(native)
        save(folder / "mapping.json", mapping)
        state = dict(
            id=identifier,
            campaign_id=key,
            kind="reference_control",
            parent_run_id=parent["id"],
            created_at=time.time(),
            round=1,
            status="running",
            reason="Running the explicitly authorized mutant diagnostic panel.",
            protocol=protocol,
            protocol_fingerprint=fingerprint,
            authorization=authorization,
            deadline=deadline,
            prior_reserved_usd=parent["reserved_usd"],
            prior_remote_requests=parent["remote_requests"],
            reserved_usd=parent["reserved_usd"],
            remote_requests=parent["remote_requests"],
            nvidia_requests=parent["nvidia_requests"],
            boltz_requests=parent["boltz_requests"],
            limits=dict(
                parent["limits"],
                max_cost_usd=cap,
                max_remote_requests=new_limit,
                max_rounds=1,
                max_candidates=len(candidates),
                max_seconds=int(deadline - time.time()),
            ),
            settings=copy.deepcopy(parent["settings"]),
            policy=copy.deepcopy(parent["policy"]),
            candidates=candidates,
            jobs=[
                dict(
                    id=c["id"],
                    kind="predict",
                    status="planned",
                    backbone="reference",
                    round=1,
                )
                for c in candidates
            ],
            recommendations=[],
            events=[],
            billing_note="Prior science and agent reservations retained. This explicit panel adds only its named prediction requests; total campaign cap unchanged.",
        )
        # Persist the increased request ceiling before exposing runnable work. A crash
        # after this reservation retains it; no provider request has yet been made.
        if not reservation:
            agent.setdefault("control_authorizations", []).append(
                dict(
                    time=time.time(),
                    protocol_fingerprint=fingerprint,
                    run_id=identifier,
                    prior_request_limit=old_limit,
                    request_limit=new_limit,
                    reason=authorization,
                    deadline=deadline,
                )
            )
            agent["compute_request_limit"] = new_limit
            save(path, agent)
        runs.write(state, state["reason"])
        if parent["status"] == "awaiting_review":
            parent.update(
                status="completed",
                reason="Continued in diagnostic control " + identifier,
            )
            runs.write(parent, parent["reason"])
        return state


def prepare_reference(source, protocol, *, request_chains=None):
    import gemmi
    from .providers import sequence

    original = gemmi.read_pdb_string(source)
    if len(original) != 1:
        raise ValueError("Declare a single-model reference.")
    structure = gemmi.Structure()
    model = gemmi.Model("1")
    mapping = []
    request_chains = request_chains or {"reference": "A", "target": "B"}
    if (
        set(request_chains) != {"reference", "target"}
        or len(set(request_chains.values())) != 2
        or any(
            not isinstance(c, str) or len(c) != 1 or not c.isalnum()
            for c in request_chains.values()
        )
    ):
        raise ValueError("Declare two distinct single-character reference roles.")
    for role in ("reference", "target"):
        output = request_chains[role]
        spec = protocol[role]
        chain = gemmi.Chain(output)
        for residue in original[0][spec["chain"]]:
            if not spec["first"] <= residue.seqid.num <= spec[
                "last"
            ] or not residue.find_atom("CA", "*"):
                continue
            clean = residue.clone()
            for atom in list(clean):
                if (
                    atom.altloc not in ("\x00", "A")
                    or atom.occ <= 0
                    or atom.element.name in ("H", "D")
                ):
                    clean.remove_atom(atom.name, atom.altloc, atom.element)
            if any(not clean.find_atom(name, "*") for name in ("N", "CA", "C", "O")):
                raise ValueError("Reference contains an incomplete backbone residue.")
            chain.add_residue(clean)
        if len(chain) != spec["residues"]:
            raise ValueError(
                "Resolved reference length differs from the declared mapping."
            )
        mapping.append(
            dict(
                role=role,
                source_chain=spec["chain"],
                request_chain=output,
                source_residue_ids=[str(r.seqid) for r in chain],
                sequence=sequence(chain),
            )
        )
        model.add_chain(chain)
    structure.add_model(model)
    target = gemmi.Structure()
    target_model = gemmi.Model("1")
    target_model.add_chain(structure[0][request_chains["target"]].clone())
    target.add_model(target_model)
    return structure.make_pdb_string(), target.make_pdb_string(), mapping


def check_scorer():
    installed = version("DockQ")
    if installed != "2.1.3":
        raise ValueError(
            "Install the pinned DockQ 2.1.3 scorer for this acceptance test."
        )
    return installed


def score_dockq(predicted, native, *, chain_map=None):
    from DockQ.DockQ import load_PDB, run_on_all_native_interfaces

    installed = check_scorer()
    chain_map = chain_map or {"A": "A", "B": "B"}
    results, _ = run_on_all_native_interfaces(
        load_PDB(str(predicted)), load_PDB(str(native)), chain_map=chain_map
    )
    if len(results) != 1:
        raise ValueError("Expected one declared target/reference interface.")
    result = next(iter(results.values()))
    return dict(
        dockq=float(result["DockQ"]),
        dockq_version=installed,
        native_contact_fraction=float(result["fnat"]),
        interface_rmsd_angstrom=float(result["iRMSD"]),
        ligand_rmsd_angstrom=float(result["LRMSD"]),
        chain_map=chain_map,
    )


def create_control(runs, store, parent_id, protocol):
    """A single idempotent child carries forward the parent's approved reservations."""
    require_writable(runs.root.parent)
    with open(runs.root / "allowance.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        parent = runs.get(parent_id)
        children = [s for s in runs.list() if s.get("parent_run_id") == parent_id]
        if children:
            if children[0].get("protocol_fingerprint") == digest(protocol):
                return children[0]
            raise ValueError(
                "A different control already uses this allowance. Review its history first."
            )
        if parent["status"] != "completed":
            raise ValueError(
                "Finish the parent pilot before preparing its control test."
            )
        seeds = protocol["seeds"]
        if (
            len(seeds) != 3
            or len(set(seeds)) != 3
            or any(type(s) is not int or not 0 <= s < 2**53 for s in seeds)
        ):
            raise ValueError("Declare exactly three distinct integer seeds.")
        if not 0 < protocol["median_dockq_min"] <= 1:
            raise ValueError("Declare a DockQ threshold in (0,1].")
        if not 60 <= protocol["max_seconds"] <= 1800:
            raise ValueError("Keep the control test within 30 minutes.")
        deadline = min(parent["deadline"], time.time() + protocol["max_seconds"])
        if deadline - time.time() < 60:
            raise ValueError(
                "The original elapsed-time allowance is exhausted; review a new time allowance."
            )
        if (
            parent["remote_requests"] + len(seeds)
            > parent["limits"]["max_remote_requests"]
        ):
            raise ValueError("The original request allowance cannot fit this control.")
        if parent["reserved_usd"] >= parent["limits"]["max_cost_usd"]:
            raise ValueError("The original cost allowance is exhausted.")
        campaign = store.get(parent["campaign_id"])
        if protocol["asset_sha256"] not in {
            a["sha256"] for a in campaign["case"].get("assets", [])
        }:
            raise ValueError(
                "The control reference is not an asset of the parent campaign."
            )
        check_scorer()
        source = store._asset(protocol["asset_sha256"])
        native, target, mapping = prepare_reference(source, protocol)
        key = uuid4().hex
        folder = runs.folder(key)
        (folder / "reference").mkdir(parents=True)
        (folder / "target.pdb").write_text(target)
        (folder / "reference" / "designed-complex.pdb").write_text(native)
        save(folder / "mapping.json", mapping)
        binder = next(m["sequence"] for m in mapping if m["role"] == "reference")
        state = dict(
            id=key,
            campaign_id=parent["campaign_id"],
            kind="reference_control",
            parent_run_id=parent_id,
            created_at=time.time(),
            round=1,
            status="running",
            reason="Running the accepted known-pair reference control.",
            protocol=protocol,
            protocol_fingerprint=digest(protocol),
            deadline=deadline,
            prior_reserved_usd=parent["reserved_usd"],
            prior_remote_requests=parent["remote_requests"],
            limits=dict(
                parent["limits"],
                max_rounds=1,
                max_backbones=0,
                max_candidates=3,
                max_seconds=int(deadline - time.time()),
            ),
            reserved_usd=parent["reserved_usd"],
            remote_requests=parent["remote_requests"],
            nvidia_requests=parent["nvidia_requests"],
            boltz_requests=parent["boltz_requests"],
            settings=parent["settings"],
            policy=parent["policy"],
            jobs=[],
            candidates=[],
            recommendations=[],
            events=[],
            billing_note="Reservations and request counts include the completed parent pilot. No new NVIDIA or AF3 work. Three sequential, fixed-seed Boltz requests; no template or contact constraints.",
        )
        for seed in seeds:
            identity = f"reference-seed-{seed}"
            state["jobs"].append(
                dict(
                    id=identity,
                    kind="predict",
                    status="planned",
                    backbone="reference",
                    round=1,
                )
            )
            state["candidates"].append(
                dict(
                    id=identity,
                    kind="known_reference",
                    seed=seed,
                    sequence=binder,
                    backbone="reference",
                    round=1,
                    status="awaiting_prediction",
                )
            )
        runs.write(
            state,
            "Accepted control test; carried forward parent usage and capped the deadline by the original allowance.",
        )
        return state

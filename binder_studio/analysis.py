"""Bounded local evidence tools; never submit predictions or change scientific grades."""

from .environment import require_writable

import copy
import hashlib
import json

from .evidence import digest
from .review import save
from .af3_records import records as af3_records

CHECKS = ("geometry", "inputs", "controls")


def af3_evidence(agent, key):
    rows = [
        {k: r[k] for k in ("id", "result", "active", "closed")}
        for r in af3_records(agent.root.parent, key)
    ]
    for path in (agent.root.parent / "af3").glob("*/plan.json"):
        plan = json.loads(path.read_text())
        row = next((r for r in rows if r["id"] == plan["session_id"]), None)
        if row is None:
            continue
        request = json.loads((path.parent / "request.json").read_text())
        job = request["instances"][0]
        row["protocol"] = dict(
            parameters=request.get("parameters"),
            seeds=job["modelSeeds"],
            chains=[
                dict(
                    chain=p["id"],
                    length=len(p["sequence"]),
                    sequence_sha256=digest(p["sequence"]),
                    unpaired_msa="empty" if p.get("unpairedMsa") == "" else "automatic",
                    templates=p.get("templates", "unspecified"),
                )
                for item in job["sequences"]
                for p in [item["protein"]]
            ],
        )
    return rows


def inputs(agent, key):
    rows = []
    for run in agent.live.list(key):
        folder = agent.live.folder(run["id"])
        paths = [folder / "target.pdb"]
        paths += list(folder.glob("*/designed-complex.pdb"))
        paths += list(folder.glob("*/predicted.cif"))
        paths += list(folder.glob("*/request.json"))
        paths += list(folder.glob("*/sample-*.cif"))
        paths += list(folder.glob("*/assessment.json"))
        rows.append(
            dict(
                id=run["id"],
                settings=run["settings"],
                candidates=run["candidates"],
                status=run["status"],
                files={
                    str(p.relative_to(folder)): hashlib.sha256(
                        p.read_bytes()
                    ).hexdigest()
                    for p in paths
                    if p.is_file()
                },
            )
        )
    return dict(runs=rows, af3=af3_evidence(agent, key))


def latest(agent, key):
    folder = agent.root.parent / "analysis" / key
    path = folder / "latest.json"
    if not path.is_file():
        return None
    record = json.loads(path.read_text())
    if record["basis"] != digest(dict(version=2, sources=inputs(agent, key))):
        return None
    return record


def run_checks(agent, key, checks):
    require_writable(agent.root.parent)
    if not checks or not set(checks) <= set(CHECKS) or len(checks) != len(set(checks)):
        raise ValueError("Choose unique saved-data checks: geometry, inputs, controls.")
    source = inputs(agent, key)
    basis = digest(dict(version=2, sources=source))
    previous = latest(agent, key)
    done = previous["checks"] if previous else {}
    requested = sorted(set(done) | set(checks))
    identity = digest(dict(basis=basis, checks=requested))[:24]
    archive = agent.root.parent / "analysis" / key
    cached = archive / (identity + ".json")
    if cached.is_file():
        result = json.loads(cached.read_text())
        save(archive / "latest.json", result)
        return result
    result = dict(
        id="analysis-" + identity,
        basis=basis,
        checks=dict(done),
        evidence_type="Measured analysis of saved artifacts",
        sources=source,
    )
    runs = agent.live.list(key)
    for check in checks:
        if check in result["checks"]:
            continue
        if check == "geometry":
            rows = []
            # Most recent design round; all candidates in that saved run.
            design = next(
                (r for r in runs if r.get("kind") != "reference_control"), None
            )
            if design:
                import gemmi

                for c in design["candidates"]:
                    if design.get("science_spec"):
                        rows.append(
                            dict(
                                run_id=design["id"],
                                candidate_id=c["id"],
                                scientific_stages=copy.deepcopy(
                                    c.get("scientific_assessment")
                                ),
                                prediction=c.get("complex", {}),
                                interpretation="Saved multi-sample measurements; diagnostic and selection roles remain separate.",
                            )
                        )
                        continue
                    path = (
                        agent.live.folder(design["id"])
                        / c["backbone"]
                        / "designed-complex.pdb"
                    )
                    row = dict(
                        run_id=design["id"],
                        candidate_id=c["id"],
                        prediction=c.get("measurements", {}),
                    )
                    if path.is_file():
                        model = gemmi.read_structure(str(path))[0]
                        binder = [
                            a.pos
                            for r in model["A"]
                            for a in r
                            if not a.element.is_hydrogen
                        ]
                        distances = {}
                        for residue in model["B"]:
                            if str(residue.seqid) in design["settings"]["hotspots"]:
                                distances[str(residue.seqid)] = round(
                                    min(
                                        a.pos.dist(b)
                                        for a in residue
                                        if not a.element.is_hydrogen
                                        for b in binder
                                    ),
                                    4,
                                )
                        row["generated_hotspot_distances_angstrom"] = distances
                        row["generated_hotspot_hits"] = [
                            k
                            for k, v in distances.items()
                            if v <= design["policy"]["contact_angstrom"]
                        ]
                    else:
                        row["missing"] = "Generated coordinates unavailable."
                    rows.append(row)
            result["checks"][check] = rows
        elif check == "inputs":
            rows = []
            from .providers import target_sequence

            for r in runs:
                folder = agent.live.folder(r["id"])
                target = folder / "target.pdb"
                seq = None
                row = dict(
                    run_id=r["id"],
                    settings=r["settings"],
                    sampling_temperature=r["settings"].get("sampling_temperature", 0.1),
                )
                if target.is_file():
                    if r.get("science_spec"):
                        from .case_spec import verify_target

                        spec = verify_target(
                            r["science_spec"]["spec"], target.read_text()
                        )
                        row["components"] = [
                            dict(
                                chain=c["chain"],
                                length=len(c["sequence"]),
                                sequence_sha256=digest(c["sequence"]),
                            )
                            for c in spec["components"]
                        ]
                    else:
                        seq = target_sequence(target.read_text())
                        row.update(
                            target_length=len(seq), target_sequence_sha256=digest(seq)
                        )
                row["prediction_inputs"] = []
                for c in r["candidates"]:
                    path = folder / c["id"] / "request.json"
                    if path.is_file():
                        request = json.loads(path.read_text())
                        row["prediction_inputs"].append(
                            dict(
                                candidate_id=c["id"],
                                sequence_sha256=digest(c.get("sequence")),
                                request_sha256=digest(request),
                                chains=[
                                    dict(
                                        chain=e["chain_ids"],
                                        length=len(e["value"]),
                                        sequence_sha256=digest(e["value"]),
                                        msa=e.get("msa", "automatic"),
                                        matches_saved=all(
                                            e["value"]
                                            == (
                                                {
                                                    **{
                                                        part["chain"]: part["sequence"]
                                                        for part in r["science_spec"][
                                                            "spec"
                                                        ]["components"]
                                                    },
                                                    r["science_spec"]["spec"][
                                                        "binder_chain"
                                                    ]: c["sequence"],
                                                }
                                            ).get(chain)
                                            for chain in e["chain_ids"]
                                        )
                                        if r.get("science_spec")
                                        else e["value"]
                                        == (
                                            c.get("sequence")
                                            if "A" in e["chain_ids"]
                                            else seq
                                        ),
                                    )
                                    for e in request.get("input", {}).get(
                                        "entities", []
                                    )
                                ],
                                templates_supplied="templates"
                                in request.get("input", {}),
                            )
                        )
                rows.append(row)
            result["checks"][check] = rows
        else:
            result["checks"][check] = dict(
                boltz=[
                    dict(
                        id=r["id"],
                        protocol=r.get("protocol"),
                        verdict=r.get("verdict"),
                        measurements=[
                            c.get("measurements")
                            or dict(
                                reference_comparisons=c.get("reference_comparisons"),
                                fold_worst_rmsd_angstrom=c.get("folding", {}).get(
                                    "worst_rmsd_angstrom"
                                ),
                                complex_samples=c.get("complex", {}).get(
                                    "completed_samples"
                                ),
                            )
                            for c in r["candidates"]
                        ],
                    )
                    for r in runs
                    if r.get("kind") == "reference_control"
                ],
                af3=source["af3"],
                interpretation="Control pose similarity is not measured binding.",
            )
    archive.mkdir(parents=True, exist_ok=True)
    save(cached, result)
    save(archive / "latest.json", result)
    return result


def context_record(record):
    if not record:
        return None
    value = {k: record[k] for k in ("id", "basis", "evidence_type")}
    checks = copy.deepcopy(record["checks"])
    for row in checks.get("inputs", []):
        # Full hashes remain in the saved receipt; the model needs chain matching,
        # MSA/template choices and one request identity, not repeated sequence hashes.
        row.pop("settings", None)
        for prediction in row["prediction_inputs"]:
            prediction.pop("sequence_sha256", None)
            for chain in prediction["chains"]:
                chain.pop("sequence_sha256", None)
    if "controls" in checks:
        checks["controls"] = dict(
            interpretation=checks["controls"]["interpretation"],
            boltz=[
                dict(
                    id=r["id"],
                    title=(r.get("protocol") or {}).get("title", "Control"),
                    verdict=r["verdict"],
                    scores=[
                        {
                            k: v
                            for k, v in (m or {}).items()
                            if k
                            in (
                                "dockq",
                                "reference_pose_similarity_dockq",
                                "hotspot_hits",
                                "target_aligned_pose_rmsd_angstrom",
                                "reference_comparisons",
                                "fold_worst_rmsd_angstrom",
                                "complex_samples",
                            )
                        }
                        for m in r["measurements"]
                    ],
                )
                for r in checks["controls"]["boltz"]
            ],
            af3="See current af3 evidence and protocol.",
        )
    value["checks"] = checks
    return value

"""Scientific operations dispatched only by LiveRuns, using its locks and limits.

This module has no worker, independent execution loop or spending authority.
"""

import hashlib
from io import BytesIO
import json
from pathlib import Path
import tarfile
import zipfile

from .evidence import digest
from .review import save
from . import assessments, complexes, evaluation, occlusion, screening

SCREEN_URL = "https://api.boltz.bio/compute/v1/protein/library-screen"


def retained_artifact(work, name, fetch):
    """Recover downloads without resubmission; reject corruption of retained files."""
    path, receipt = work / name, work / "artifact-hashes.json"
    hashes = json.loads(receipt.read_text()) if receipt.is_file() else {}
    if path.is_file():
        data = path.read_bytes()
        if name not in hashes or hashlib.sha256(data).hexdigest() != hashes[name]:
            raise ValueError(
                "Retained artifact lacks a matching integrity receipt: " + name
            )
        return data
    data = fetch()
    if not isinstance(data, bytes):
        raise ValueError("Expected artifact bytes.")
    sha = hashlib.sha256(data).hexdigest()
    if name in hashes and hashes[name] != sha:
        raise ValueError("Recovered artifact differs from the retained fingerprint.")
    hashes[name] = sha
    save(
        receipt, hashes
    )  # If interrupted here, recover the same bytes, never a new job.
    temporary = work / (name + ".partial")
    temporary.write_bytes(data)
    temporary.replace(path)
    return data


def refresh_assessments(state):
    spec = state["science_spec"]["spec"]
    panel = spec["panel"]
    if panel["role"] == "rank":
        inputs = []
        for candidate in state["candidates"]:
            trail = assessments.candidate_stages(spec, candidate)
            upstream = [
                r
                for r in trail["stages"]
                if r["stage"] in ("folding", "complex", "site", "occlusion")
            ]
            eligibility = (
                "reject"
                if any(r["decision"] == "reject" for r in upstream)
                else "hold"
                if any(r["decision"] == "hold" for r in upstream)
                else "eligible"
            )
            inputs.append(
                dict(
                    id=candidate["id"],
                    backbone=candidate["backbone"],
                    eligibility=eligibility,
                    scores=candidate.get("screens", {}),
                )
            )
        historical = evaluation.rank_panel(
            inputs,
            intended=panel["intended"],
            off_targets=panel["off_targets"],
            limit=spec["selection"]["limit"],
        )
        # Preserve the calculation independently of permission to act on the rank.
        state["panel_ranking"] = historical
        for candidate in state["candidates"]:
            candidate["panel_ranking"] = next(
                r for r in historical["candidates"] if r["id"] == candidate["id"]
            )
    for candidate in state["candidates"]:
        candidate["scientific_assessment"] = assessments.candidate_stages(
            spec, candidate
        )
    if state.get("kind") != "reference_control":
        ranking = evaluation.rank_candidates(spec, state["candidates"])
        state["selection_ranking"] = ranking
        for candidate in state["candidates"]:
            candidate["selection"] = next(
                r for r in ranking["candidates"] if r["id"] == candidate["id"]
            )
    state["scientific_stages"] = assessments.summarize(state["candidates"])


def complete_complex(live, state, job, work, provider, response, body):
    spec, folder = state["science_spec"]["spec"], live.folder(state["id"])
    candidate = next(c for c in state["candidates"] if c["id"] == job["id"])
    if response.get("id") != job["remote_id"] or response.get("model") != body["model"]:
        raise ValueError(
            "Complex response differs from the frozen prediction identity/model."
        )
    returned = response["output"]["all_sample_results"]
    if len(returned) > spec["complex"]["samples"]:
        raise ValueError("Unexpected extra complex samples.")
    save(work / "provider-result.json", response)
    samples = []
    for index, sample in enumerate(returned, 1):
        data = retained_artifact(
            work,
            f"sample-{index}.cif",
            lambda s=sample: provider.json_request(
                "GET", s["structure"]["url"]
            ).text.encode(),
        )
        samples.append(dict(sample=index, cif=data.decode(), metrics=sample["metrics"]))
    settings = state["settings"]
    hotspots = settings.get("component_hotspots") or [
        dict(chain=settings["chain"], residue=r) for r in settings["hotspots"]
    ]
    result = complexes.assess_complexes(
        (folder / job["backbone"] / "designed-complex.pdb").read_text(),
        (folder / "target.pdb").read_text(),
        candidate["sequence"],
        samples,
        designed_binder=spec["binder_chain"],
        predicted_binder=spec["binder_chain"],
        target_map={c["chain"]: c["chain"] for c in spec["components"]},
        hotspots=hotspots,
        contact_angstrom=spec["site"]["contact_angstrom"],
        expected_samples=spec["complex"]["samples"],
    )
    result.update(
        evidence_type=state.get("evidence_type", "actual prediction"),
        prediction_id=job["remote_id"],
        request_sha256=digest(body),
        model_version=response.get("version"),
        protocol=spec["complex"],
    )
    candidate["complex"] = result
    save(work / "assessment.json", result)
    refresh_assessments(state)
    live.write(state, "Retained every complex sample for " + candidate["id"] + ".")
    if result["execution"] != "complete":
        raise ValueError(result["reason"])
    candidate.update(
        status="predicted",
        prediction_id=job["remote_id"],
        assessment="See scientific stage decisions.",
        unassessed=["Optional AF3 review", "Measured binding", "Developability"],
    )
    assess_id = candidate["id"] + "-assess"
    if state.get("kind") != "reference_control" and not any(
        j["id"] == assess_id for j in state["jobs"]
    ):
        state["jobs"].append(
            dict(
                id=assess_id,
                candidate_id=candidate["id"],
                kind="assess",
                status="planned",
                round=job["round"],
            )
        )
    save(work / "response.json", response)
    job["status"] = "completed"
    live.write(state, "Completed complex prediction for " + candidate["id"] + ".")


def assess_candidate(live, state, job, work):
    spec, folder = state["science_spec"]["spec"], live.folder(state["id"])
    candidate = next(c for c in state["candidates"] if c["id"] == job["candidate_id"])
    for sample in candidate.get("folding", {}).get("samples", []):
        if sample.get("status") == "complete":
            fold_work = folder / (candidate["id"] + "-fold")
            data = retained_artifact(
                fold_work, f"sample-{sample['sample']}.cif", lambda: b""
            )
            if hashlib.sha256(data).hexdigest() != sample["coordinate_sha256"]:
                raise ValueError("Folding measurement refers to different coordinates.")
    rule = spec["occlusion"]
    if rule["role"] == "gate":
        samples = {}
        prediction = folder / candidate["id"]
        for i in range(1, spec["complex"]["samples"] + 1):
            path = prediction / f"sample-{i}.cif"
            if path.is_file():
                samples[str(i)] = retained_artifact(
                    prediction, path.name, lambda: b""
                ).decode()
        refs = [
            dict(
                id=r["id"],
                coordinates=(folder / "assets" / (r["asset"] + ".pdb")).read_text(),
                sequences=r["sequences"],
                sha256=r["asset"],
            )
            for r in rule["references"]
        ]
        seqs = {c["chain"]: c["sequence"] for c in spec["components"]} | {
            spec["binder_chain"]: candidate["sequence"]
        }
        candidate["occlusion"] = occlusion.assess_occlusion(
            samples,
            refs,
            expected_samples=[str(i) for i in range(1, spec["complex"]["samples"] + 1)],
            sequences=seqs,
            recipe=rule["recipe"],
        )
        save(work / "occlusion.json", candidate["occlusion"])
    refresh_assessments(state)
    upstream = [
        r
        for r in candidate["scientific_assessment"]["stages"]
        if r["stage"] in ("folding", "complex", "site", "occlusion")
    ]
    allowed = all(r["decision"] in ("eligible", "not_applicable") for r in upstream)
    for target in spec["panel"].get("targets", []):
        key = candidate["id"] + "-screen-" + digest(target)[:12]
        if not any(j["id"] == key for j in state["jobs"]):
            state["jobs"].append(
                dict(
                    id=key,
                    candidate_id=candidate["id"],
                    kind="screen",
                    target=target["id"],
                    round=job["round"],
                    status="planned" if allowed else "skipped",
                    reason=None
                    if allowed
                    else "Upstream candidate gate rejected or needs evidence.",
                )
            )
    save(work / "assessment.json", candidate["scientific_assessment"])
    job["status"] = "completed"
    live.write(
        state,
        "Assessed candidate stages and accounted for every target-panel comparison.",
    )


def screen_body(target, candidate, binder_chain):
    return dict(
        target=dict(
            type="no_template",
            entities=[
                dict(type="protein", chain_ids=[c], value=s)
                for c, s in sorted(target["sequences"].items())
            ],
        ),
        proteins=[
            dict(
                id=target["id"],
                entities=[
                    dict(
                        type="protein",
                        chain_ids=[binder_chain],
                        value=candidate["sequence"],
                    )
                ],
            )
        ],
    )


def archive_pae(data):
    """Read only the one required PAE member; never extract remote archive paths."""
    if len(data) > 100_000_000:
        raise ValueError("Screen archive exceeds the bounded download size.")
    if zipfile.is_zipfile(BytesIO(data)):
        with zipfile.ZipFile(BytesIO(data)) as archive:
            members = [
                m for m in archive.infolist() if Path(m.filename).name == "pae.npz"
            ]
            if len(members) != 1 or members[0].file_size > 50_000_000:
                raise ValueError("Missing/ambiguous/oversized PAE artifact.")
            return archive.read(members[0])
    with tarfile.open(fileobj=BytesIO(data), mode="r:*") as archive:
        members = [m for m in archive.getmembers() if Path(m.name).name == "pae.npz"]
        if len(members) != 1 or not members[0].isfile() or members[0].size > 50_000_000:
            raise ValueError("Missing/ambiguous/oversized PAE artifact.")
        return archive.extractfile(members[0]).read()


def execute_screen(live, state, job, work, provider):
    import numpy as np

    spec = state["science_spec"]["spec"]
    target = next(t for t in spec["panel"]["targets"] if t["id"] == job["target"])
    candidate = next(c for c in state["candidates"] if c["id"] == job["candidate_id"])
    body = screen_body(target, candidate, spec["binder_chain"])
    path = work / "request.json"
    if job["status"] == "planned":
        quote = provider.json_request(
            "POST", SCREEN_URL + "/estimate-cost", provider="boltz", body=body
        ).json()
        save(work / "quote.json", quote)
        body["idempotency_key"] = digest(
            dict(run=state["id"], job=job["id"], request=body)
        )
        save(path, body)
        live.reserve(state, job, float(quote["estimated_cost_usd"]) * 2)
    frozen = json.loads(path.read_text())
    if {k: v for k, v in frozen.items() if k != "idempotency_key"} != {
        k: v for k, v in body.items() if k != "idempotency_key"
    }:
        raise ValueError("Screen request changed after reservation.")
    if job["status"] == "reserved":
        reply = provider.json_request(
            "POST", SCREEN_URL, provider="boltz", body=frozen
        ).json()
        job.update(status="submitted", remote_id=reply["id"])
        live.write(state, "Submitted the reserved target comparison.")
        return
    retained = work / "provider-result.json"
    response = (
        json.loads(retained.read_text())
        if retained.is_file()
        else provider.json_request(
            "GET", SCREEN_URL + "/" + job["remote_id"], provider="boltz"
        ).json()
    )
    save(work / "job.json", response)
    if response.get("status") in ("pending", "running", "queued"):
        return
    if (
        response.get("status") != "succeeded"
        or response.get("id") != job["remote_id"]
        or response.get("livemode") is not True
        or response.get("synthetic")
    ):
        raise ValueError(
            "Screen did not return a successful real result for the reserved ID."
        )
    version = f"pipeline:{response.get('pipeline')}:{response.get('pipeline_version')}"
    if version != spec["panel"]["model_version"]:
        raise ValueError(
            "Screen pipeline version differs from the frozen case; review before scoring."
        )
    returned_target = response.get("input", {}).get("target", {})
    returned_sequences = {
        c: e["value"]
        for e in returned_target.get("entities", [])
        for c in e["chain_ids"]
    }
    if (
        returned_target.get("type") != "no_template"
        or returned_sequences != target["sequences"]
    ):
        raise ValueError("Screen target differs from the frozen request.")
    save(retained, response)
    index = work / "results.json"
    results = (
        json.loads(index.read_text())
        if index.is_file()
        else provider.json_request(
            "GET", SCREEN_URL + "/" + job["remote_id"] + "/results", provider="boltz"
        ).json()
    )
    if results.get("has_more") or len(results.get("data", [])) != 1:
        raise ValueError("A single-candidate screen must return exactly one result.")
    result = results["data"][0]
    returned_binder = {
        c: e["value"] for e in result["entities"] for c in e["chain_ids"]
    }
    expected = target["sequences"] | {spec["binder_chain"]: candidate["sequence"]}
    if result.get("external_id") != target["id"] or returned_binder not in (
        {spec["binder_chain"]: candidate["sequence"]},
        expected,
    ):
        raise ValueError("Screen result identity or binder differs from request.")
    save(index, results)
    cif = retained_artifact(
        work,
        "predicted.cif",
        lambda: provider.json_request(
            "GET", result["artifacts"]["structure"]["url"]
        ).text.encode(),
    ).decode()
    archive = retained_artifact(
        work,
        "archive.bin",
        lambda: provider.json_request(
            "GET", result["artifacts"]["archive"]["url"]
        ).content,
    )
    pae_bytes = retained_artifact(work, "pae.npz", lambda: archive_pae(archive))
    tokens = screening.structure_tokens(cif, expected)
    with np.load(BytesIO(pae_bytes), allow_pickle=False) as data:
        measured = screening.region_binder_pae(
            cif,
            data["pae"],
            sequences=expected,
            token_order=tokens,
            region=[t for t in tokens if t[0] in target["region_chains"]],
            binder_chains=[spec["binder_chain"]],
        )
    measured.update(
        model_version=version,
        request_sha256=digest(frozen),
        prediction_id=job["remote_id"],
        result_id=result["id"],
        token_convention="coordinate-file chain/residue order; frozen library-screen protocol",
        evidence_type=state.get("evidence_type", "actual prediction"),
    )
    candidate.setdefault("screens", {})[target["id"]] = measured
    save(work / "assessment.json", measured)
    save(work / "response.json", response)
    job["status"] = "completed"
    refresh_assessments(state)
    live.write(
        state,
        "Measured the saved candidate–target result and updated the complete panel.",
    )

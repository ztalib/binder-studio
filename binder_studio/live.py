"""Durable, bounded scientific turns shared by the browser and notebook."""

import fcntl
import json
import math
import os
from pathlib import Path
import time
from uuid import uuid4

from .evidence import digest
from .review import save
from .environment import require_writable


class LiveRuns:
    def __init__(self, workspace):
        self.root = Path(workspace) / "live"
        self.root.mkdir(parents=True, exist_ok=True)

    def folder(self, key):
        if (
            not isinstance(key, str)
            or len(key) != 32
            or any(c not in "0123456789abcdef" for c in key)
        ):
            raise ValueError("Invalid scientific run ID.")
        return self.root / key

    def get(self, key):
        path = self.folder(key) / "state.json"
        if not path.is_file():
            raise ValueError("Unknown scientific run.")
        return json.loads(path.read_text())

    def list(self, campaign_id=None):
        states = [json.loads(p.read_text()) for p in self.root.glob("*/state.json")]
        return sorted(
            [
                s
                for s in states
                if campaign_id is None or s["campaign_id"] == campaign_id
            ],
            key=lambda s: s["created_at"],
            reverse=True,
        )

    def write(self, state, message=None):
        require_writable(self.root.parent)
        if message:
            state["events"].append(dict(time=time.time(), message=message))
        state["updated_at"] = time.time()
        save(self.folder(state["id"]) / "state.json", state)

    def create(
        self,
        store,
        campaign_id,
        preparation_id,
        *,
        max_cost_usd,
        backbones=2,
        sequences=2,
        max_rounds=2,
        max_seconds=7200,
        continuation=None,
        fold_protocol=None,
        science_spec=None,
        reference_assets=None,
    ):
        require_writable(self.root.parent)
        from . import providers
        from .folding import validate_protocol

        fold_protocol = validate_protocol(fold_protocol)

        if continuation is None and self.list(campaign_id):
            raise ValueError(
                "This campaign already has scientific work. Continue its current proposal and cumulative allowance."
            )
        if not math.isfinite(max_cost_usd) or not 0 < max_cost_usd <= 100:
            raise ValueError("Set a positive compute allowance, up to $100.")
        if any(
            type(x) is not int for x in (backbones, sequences, max_rounds, max_seconds)
        ) or not (
            1 <= backbones <= 10
            and 1 <= sequences <= 4
            and 1 <= max_rounds <= 3
            and 60 <= max_seconds <= 14400
        ):
            raise ValueError("Pilot limits exceed the supported range.")
        providers.mpnn_location()
        for name in ("NVIDIA_API_KEY", "BOLTZ_API_KEY"):
            if not os.environ.get(name):
                raise ValueError(f"{name} is required in the environment.")
        campaign = store.get(campaign_id)
        preparation = next(
            p for p in campaign.get("preparations", []) if p["id"] == preparation_id
        )
        target = store.target_input(campaign_id, preparation_id)
        frozen_science = None
        reference_assets = reference_assets or {}
        if science_spec is not None:
            from . import case_spec

            science_spec = case_spec.verify_target(science_spec, target)
            if fold_protocol is not None and fold_protocol != science_spec["fold"]:
                raise ValueError(
                    "Folding protocol differs from the complete scientific case."
                )
            fold_protocol = science_spec["fold"]
            missing = [
                b
                for b in case_spec.readiness(science_spec, reference_assets)["blockers"]
                if not b.startswith("Selection policy")
            ]
            if missing:
                raise ValueError(" ".join(missing))
            frozen_science = case_spec.snapshot(science_spec)
            # Validate provider-supported construct and hotspot mapping before creating jobs.
            providers.generation_body_assembly(
                target,
                preparation["settings"],
                preparation["settings"]["seed"],
                science_spec,
            )
        key = uuid4().hex
        folder = self.folder(key)
        folder.mkdir()
        (folder / "target.pdb").write_text(target)
        state = dict(
            id=key,
            campaign_id=campaign_id,
            preparation_id=preparation_id,
            created_at=time.time(),
            status="running",
            reason="Starting the accepted scientific pilot.",
            round=1,
            limits=dict(
                max_cost_usd=max_cost_usd,
                max_backbones=backbones * max_rounds,
                max_candidates=backbones * sequences * max_rounds,
                max_rounds=max_rounds,
                max_seconds=max_seconds,
                max_remote_requests=backbones
                * max_rounds
                * (sequences * (2 if fold_protocol else 1) + 1),
            ),
            deadline=time.time() + max_seconds,
            reserved_usd=0.0,
            remote_requests=0,
            nvidia_requests=0,
            boltz_requests=0,
            settings=preparation["settings"],
            sequences_per_backbone=sequences,
            initial_backbones=backbones,
            policy=dict(
                contact_angstrom=5.0,
                backbone_rmsd_max=2.0,
                iptm_min=0.6,
                minimum_hotspot_hits=1,
            ),
            jobs=[],
            candidates=[],
            recommendations=[],
            events=[],
            fold_protocol=fold_protocol,
            billing_note="Boltz reservations use twice the quoted estimate. Final provider billing may differ. NVIDIA trial calls are counted separately.",
        )
        if frozen_science:
            from .case_spec import fanout

            state["science_spec"] = frozen_science
            state["science_plan"] = fanout(
                science_spec, backbones * max_rounds, sequences
            )
            state["limits"]["max_remote_requests"] = state["science_plan"][
                "provider_submissions"
            ]
            save(folder / "scientific-case.json", frozen_science)
            (folder / "assets").mkdir()
            for ref in science_spec["occlusion"].get("references", []):
                (folder / "assets" / (ref["asset"] + ".pdb")).write_text(
                    reference_assets[ref["asset"]]
                )
        if continuation:
            parent = continuation.get("parent") or {}
            if parent and (
                parent["campaign_id"] != campaign_id
                or parent["status"] not in ("completed", "awaiting_review", "stopped")
            ):
                raise ValueError(
                    "The previous run must be ready for a reviewed continuation."
                )
            for field in (
                "reserved_usd",
                "remote_requests",
                "nvidia_requests",
                "boltz_requests",
            ):
                state[field] = parent.get(field, 0)
            if state["reserved_usd"] >= max_cost_usd:
                raise ValueError("Cumulative cost allowance exhausted.")
            state.update(
                parent_run_id=parent.get("id"),
                agent_proposal_id=continuation["proposal_id"],
                prior_reserved_usd=state["reserved_usd"],
                prior_remote_requests=state["remote_requests"],
                prior_elapsed_seconds=parent.get("prior_elapsed_seconds", 0)
                + max(0, parent.get("updated_at", 0) - parent.get("created_at", 0)),
                deadline=min(state["deadline"], continuation["deadline"]),
            )
            state["limits"]["max_remote_requests"] = continuation["request_limit"]
            state["reason"] = (
                "Running the explicitly accepted agent recommendation within the continued allowance."
            )
        self.add_backbones(state, backbones)
        self.write(
            state,
            "Accepted real RFdiffusion → ProteinMPNN → Boltz pilot. AF3 remains manual.",
        )
        return state

    def add_backbones(self, state, count):
        require_writable(self.root.parent)
        existing = sum(j["kind"] == "generate" for j in state["jobs"])
        if existing + count > state["limits"]["max_backbones"]:
            raise ValueError("Backbone allowance exhausted.")
        for index in range(existing, existing + count):
            state["jobs"].append(
                dict(
                    id=f"backbone-{index + 1}",
                    kind="generate",
                    status="planned",
                    round=state["round"],
                    seed=state["settings"]["seed"] + index,
                )
            )

    def stop(self, key):
        require_writable(self.root.parent)
        (self.folder(key) / "stop-requested").write_text(
            "Stop further submissions at the next checkpoint.\n"
        )

    def resume(self, key, *, defer_unknown=False):
        """Resume saved work without resetting its budget, identity or deadline."""
        require_writable(self.root.parent)
        with open(self.folder(key) / "worker.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = self.get(key)
            if state["status"] != "blocked":
                raise ValueError("Only a blocked scientific run can resume.")
            if (self.folder(key) / "stop-requested").exists() or time.time() >= state[
                "deadline"
            ]:
                raise ValueError(
                    "The stop request or original deadline prevents resuming."
                )
            job = next(
                j
                for j in state["jobs"]
                if j["status"] not in ("completed", "deferred", "skipped")
            )
            unknown = (
                job["kind"] == "generate"
                and job["status"] == "reserved"
                and not (self.folder(key) / job["id"] / "response.json").exists()
            )
            if unknown:
                if not defer_unknown:
                    raise ValueError(
                        "NVIDIA outcome is unknown. Reconcile it or continue remaining planned work without repeating this submission."
                    )
                job.update(status="deferred", reason=state["reason"])
                self.write(
                    state,
                    "Deferred unresolved "
                    + job["id"]
                    + "; its submission remains counted and will not be repeated.",
                )
            elif defer_unknown:
                raise ValueError(
                    "Only an unresolved NVIDIA submission can be deferred."
                )
            state.update(
                status="running",
                reason="Continuing saved work within the original limits.",
            )
            self.write(state, state["reason"])
            return state

    def adopt_diagnostic(self, key, diagnostic_id):
        """Collect a successful, already-counted diagnostic with identical design inputs."""
        require_writable(self.root.parent)
        from . import providers

        folder = self.folder(key)
        with open(folder / "worker.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = self.get(key)
            if state["status"] != "blocked":
                raise ValueError("Only a blocked run can collect diagnostic recovery.")
            if time.time() >= state["deadline"] or (folder / "stop-requested").exists():
                raise ValueError(
                    "The original deadline or stop request prevents recovery."
                )
            record = next(
                d for d in state.get("diagnostics", []) if d["id"] == diagnostic_id
            )
            if record.get("http_status") != 200 or record.get("curl_exit_code") != 0:
                raise ValueError(
                    "The diagnostic did not return a complete successful response."
                )
            job = next(j for j in state["jobs"] if j["id"] == record["source_job"])
            source = folder / record["id"]
            work = folder / job["id"]
            if json.loads((source / "request.json").read_text()) != json.loads(
                (work / "request.json").read_text()
            ):
                raise ValueError(
                    "Diagnostic inputs differ from the saved design request."
                )
            if (work / "response.json").exists():
                raise ValueError("A response is already saved for this job.")
            response = json.loads((source / "response-body.txt").read_text())
            if state.get("science_spec"):
                providers.prepare_generated_assembly(
                    response["output_pdb"],
                    (folder / "target.pdb").read_text(),
                    source,
                    state["science_spec"]["spec"],
                )
            else:
                providers.prepare_generated(
                    response["output_pdb"], (folder / "target.pdb").read_text(), source
                )
            save(work / "response.json", response)
            job.update(
                status="reserved",
                recovered_from=diagnostic_id,
                prior_remote_id=job.get("remote_id"),
                remote_id=record.get("remote_id"),
            )
            state.update(
                status="running",
                reason="Collected validated NVIDIA recovery; continuing the same scientific run.",
            )
            self.write(state, state["reason"])
            return state

    def recommend(self, key, *, rationale, action, count=1, source="Codex review"):
        require_writable(self.root.parent)
        with open(self.folder(key) / "worker.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = self.get(key)
            if state["status"] != "awaiting_review":
                raise ValueError("Complete the current round before its review.")
            if action not in ("more_backbones", "finish") or not rationale.strip():
                raise ValueError(
                    "Name a supported next action and its evidence-based rationale."
                )
            if (
                type(count) is not int
                or not 1 <= count <= state["limits"]["max_backbones"]
            ):
                raise ValueError("Choose a bounded number of additional backbones.")
            proposal = dict(
                id=uuid4().hex[:12],
                source=source,
                action=action,
                count=count,
                rationale=rationale,
                evidence=[
                    c["id"] for c in state["candidates"] if c["round"] == state["round"]
                ],
                time=time.time(),
                accepted=False,
            )
            state["recommendations"].append(proposal)
            self.write(state, "Saved adviser recommendation for review.")
            return state

    def accept(self, key, proposal_id):
        require_writable(self.root.parent)
        with open(self.folder(key) / "worker.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = self.get(key)
            if state["status"] != "awaiting_review" or not state["recommendations"]:
                raise ValueError("No pending recommendation.")
            proposal = state["recommendations"][-1]
            if proposal["id"] != proposal_id:
                raise ValueError(
                    "The recommendation changed. Review the current proposal."
                )
            if proposal["accepted"]:
                raise ValueError("Recommendation already accepted.")
            if proposal["action"] == "finish":
                state.update(
                    status="completed", reason="Finished after evidence review."
                )
            else:
                if (
                    state["round"] >= state["limits"]["max_rounds"]
                    or time.time() >= state["deadline"]
                ):
                    raise ValueError("Round or elapsed-time allowance exhausted.")
                state["round"] += 1
                self.add_backbones(state, proposal["count"])
                state.update(status="running", reason="Running the accepted follow-up.")
            proposal["accepted"] = True
            self.write(state, "Accepted the recorded recommendation.")
            return state

    def step(self, key):
        require_writable(self.root.parent)
        from . import providers

        folder = self.folder(key)
        with open(folder / "worker.lock", "a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
            state = self.get(key)
            if state["status"] != "running":
                return
            if (folder / "stop-requested").exists() or time.time() >= state["deadline"]:
                state.update(
                    status="stopped",
                    reason="Stopped at the next checkpoint; existing remote jobs may continue.",
                )
                self.write(state, state["reason"])
                return
            job = next(
                (
                    j
                    for j in state["jobs"]
                    if j["status"] not in ("completed", "deferred", "skipped")
                ),
                None,
            )
            if job is None and state.get("kind") == "reference_control":
                if state["protocol"].get("kind") == "matched_science":
                    from .matched_control import complete

                    try:
                        return complete(self, state)
                    except Exception as exc:
                        state.update(status="blocked", reason=str(exc)[:700])
                        self.write(
                            state, "Reference comparison paused: " + state["reason"]
                        )
                        return
                if state["protocol"].get("kind") == "variant_diagnostic":
                    state.update(
                        status="completed",
                        verdict="Diagnostic predictions complete; binding discrimination unproven",
                        reason="Mutant poses and confidence saved against the wild-type reference. This is not a mutant native structure or a binding measurement.",
                    )
                    self.write(state, state["reason"])
                    return
                import statistics

                scores = [c["measurements"]["dockq"] for c in state["candidates"]]
                median = statistics.median(scores)
                passed = (
                    len(scores) == len(state["protocol"]["seeds"])
                    and median >= state["protocol"]["median_dockq_min"]
                )
                state.update(
                    status="completed",
                    median_dockq=median,
                    verdict="Reference pose recovered"
                    if passed
                    else "Reference pose criterion not met",
                    reason=f"Known-pair control complete: {len(scores)} predictions, median DockQ {median:.3f}. No new binding measurement.",
                )
                self.write(state, state["reason"])
                return
            if job is None:
                if state.get("science_spec"):
                    from .scientific_jobs import refresh_assessments

                    refresh_assessments(state)
                state.update(
                    status="awaiting_review",
                    reason=(
                        "Round ended with unresolved submissions. Review partial evidence and provider receipts."
                        if any(j["status"] == "deferred" for j in state["jobs"])
                        else "Scientific round complete. Review predictions and record the next action."
                    ),
                )
                self.write(state, state["reason"])
                return
            work = folder / job["id"]
            work.mkdir(exist_ok=True)
            try:
                self.execute(state, job, work, providers)
            except Exception as exc:
                if isinstance(exc, providers.ProviderError):
                    save(work / ("error-" + str(time.time_ns()) + ".json"), exc.receipt)
                    if (
                        job["kind"] == "generate"
                        and job["status"] == "reserved"
                        and exc.request_id
                    ):
                        job.update(status="submitted", remote_id=exc.request_id)
                state.update(status="blocked", reason=str(exc)[:700])
                self.write(state, "Execution paused: " + state["reason"])

    def reserve(self, state, job, cost):
        require_writable(self.root.parent)
        if type(cost) not in (int, float) or not math.isfinite(cost) or cost < 0:
            raise ValueError("Provider cost must be a finite nonnegative amount.")
        if (
            state["remote_requests"] >= state["limits"]["max_remote_requests"]
            or state["reserved_usd"] + cost > state["limits"]["max_cost_usd"]
        ):
            raise ValueError("Cumulative compute allowance would be exceeded.")
        if time.time() >= state["deadline"]:
            raise ValueError("Elapsed-time allowance exhausted.")
        state["remote_requests"] += 1
        state["reserved_usd"] = round(state["reserved_usd"] + cost, 6)
        state["nvidia_requests" if job["kind"] == "generate" else "boltz_requests"] += 1
        job.update(status="reserved", reserved_usd=cost)
        self.write(state, "Reserved " + job["id"] + " before submission.")

    def execute(self, state, job, work, provider):
        require_writable(self.root.parent)
        folder = self.folder(state["id"])
        target = (folder / "target.pdb").read_text()
        response_file = work / "response.json"
        spec = state.get("science_spec", {}).get("spec")
        if spec:
            from . import case_spec, scientific_jobs

            if json.loads(
                (folder / "scientific-case.json").read_text()
            ) != case_spec.snapshot(spec) or state[
                "science_spec"
            ] != case_spec.snapshot(spec):
                raise ValueError("Scientific case changed after acceptance.")
            case_spec.verify_target(spec, target)
            if state["fold_protocol"] != spec["fold"]:
                raise ValueError(
                    "Fold protocol changed after scientific-case acceptance."
                )
            candidate = next(
                (
                    c
                    for c in state["candidates"]
                    if c["id"] == job.get("candidate_id", job["id"])
                ),
                None,
            )
            backbone_id = job.get("backbone") or (candidate or {}).get("backbone")
            if backbone_id:
                backbone = next(j for j in state["jobs"] if j["id"] == backbone_id)
                if digest(
                    (folder / backbone_id / "designed-complex.pdb").read_text()
                ) != backbone.get("designed_sha256"):
                    raise ValueError(
                        "Designed backbone changed after generation validation."
                    )
            if job["kind"] == "assess":
                return scientific_jobs.assess_candidate(self, state, job, work)
            if job["kind"] == "screen":
                return scientific_jobs.execute_screen(self, state, job, work, provider)
        if job["kind"] == "generate":
            if response_file.exists():
                response = json.loads(response_file.read_text())
            elif job["status"] == "planned":
                body = (
                    provider.generation_body_assembly(
                        target, state["settings"], job["seed"], spec
                    )
                    if spec
                    else provider.generation_body(
                        target, state["settings"], job["seed"]
                    )
                )
                (work / "request.json").write_text(json.dumps(body, indent=2))
                self.reserve(state, job, 0)
                timeout = min(330, int(state["deadline"] - time.time()))
                if timeout <= 5:
                    raise ValueError("Insufficient time remains for NVIDIA submission.")
                reply = provider.json_request(
                    "POST",
                    provider.NVIDIA_URL,
                    provider="nvidia",
                    body=body,
                    timeout=timeout,
                    poll_seconds=min(300, timeout - 5),
                )
                if reply.status_code == 202:
                    request_id = reply.headers.get("NVCF-REQID")
                    if not request_id:
                        raise ValueError(
                            "NVIDIA accepted work without a recoverable request ID."
                        )
                    job.update(status="submitted", remote_id=request_id)
                    self.write(state, "NVIDIA is generating " + job["id"] + ".")
                    return
                response = reply.json()
                save(response_file, response)
            elif job["status"] == "submitted":
                reply = provider.json_request(
                    "GET",
                    "https://health.api.nvidia.com/v1/status/" + job["remote_id"],
                    provider="nvidia",
                    timeout=60,
                )
                if reply.status_code == 202:
                    return
                response = reply.json()
                save(response_file, response)
            else:
                raise ValueError(
                    "NVIDIA submission outcome is unknown. Reconcile the saved request before retrying."
                )
            output = response.get("output_pdb")
            if not isinstance(output, str):
                raise ValueError("RFdiffusion returned no coordinate output.")
            (work / "backbone.pdb").write_text(output)
            if spec and any(
                j.get("output_sha256") == digest(output)
                for j in state["jobs"]
                if j["id"] != job["id"]
            ):
                raise ValueError(
                    "Generated backbone duplicates a previous backbone in this run."
                )
            job["geometry"] = (
                provider.prepare_generated_assembly(output, target, work, spec)
                if spec
                else provider.prepare_generated(output, target, work)
            )
            if spec:
                if (
                    not state["settings"]["binder_min_length"]
                    <= job["geometry"]["binder_length"]
                    <= state["settings"]["binder_max_length"]
                ):
                    raise ValueError(
                        "Generated binder length is outside the approved panel; no downstream jobs started."
                    )
                job["output_sha256"] = digest(output)
                job["designed_sha256"] = digest(
                    (work / "designed-complex.pdb").read_text()
                )
            next_id = job["id"] + "-sequences"
            if not any(j["id"] == next_id for j in state["jobs"]):
                state["jobs"].append(
                    dict(
                        id=next_id,
                        kind="sequence",
                        status="planned",
                        backbone=job["id"],
                        round=job["round"],
                        seed=job["seed"],
                    )
                )
            job["status"] = "completed"
            self.write(state, "Generated and checked " + job["id"] + ".")
        elif job["kind"] == "sequence":
            if response_file.exists():
                rows = json.loads(response_file.read_text())
            else:
                rows = provider.design_sequences(
                    folder / job["backbone"] / "designed-complex.pdb",
                    work,
                    state["sequences_per_backbone"],
                    job["seed"],
                    **(
                        {"temperature": state["settings"]["sampling_temperature"]}
                        if "sampling_temperature" in state["settings"]
                        else {}
                    ),
                    **({"binder_chain": spec["binder_chain"]} if spec else {}),
                )
                save(response_file, rows)
            if spec:
                expected_length = next(
                    j for j in state["jobs"] if j["id"] == job["backbone"]
                )["geometry"]["binder_length"]
                if (
                    len(rows) != state["sequences_per_backbone"]
                    or len({r["sequence"] for r in rows}) != len(rows)
                    or any(
                        len(r["sequence"]) != expected_length
                        or set(r["sequence"]) - set("ADEFGHIKLMNPQRSTVWY")
                        for r in rows
                    )
                    or any(
                        r["sequence"] == c["sequence"]
                        for r in rows
                        for c in state["candidates"]
                        if c["backbone"] != job["backbone"]
                    )
                ):
                    raise ValueError(
                        "Sequence output count, identity or uniqueness differs from the declared cohort."
                    )
            for i, row in enumerate(rows):
                identity = job["backbone"] + f"-candidate-{i + 1}"
                if not any(c["id"] == identity for c in state["candidates"]):
                    state["candidates"].append(
                        dict(
                            id=identity,
                            backbone=job["backbone"],
                            round=job["round"],
                            sequence=row["sequence"],
                            status="awaiting_prediction",
                        )
                    )
                    if state.get("fold_protocol"):
                        state["jobs"].append(
                            dict(
                                id=identity + "-fold",
                                candidate_id=identity,
                                kind="fold",
                                status="planned",
                                backbone=job["backbone"],
                                round=job["round"],
                            )
                        )
                    state["jobs"].append(
                        dict(
                            id=identity,
                            kind="predict",
                            status="planned",
                            backbone=job["backbone"],
                            round=job["round"],
                        )
                    )
            job["status"] = "completed"
            if spec:
                scientific_jobs.refresh_assessments(state)
            self.write(
                state,
                "Designed "
                + str(len(rows))
                + " sequences for "
                + job["backbone"]
                + ".",
            )
        else:
            if job["kind"] not in ("predict", "fold"):
                raise ValueError("Unknown scientific operation.")
            candidate = next(
                c
                for c in state["candidates"]
                if c["id"] == job.get("candidate_id", job["id"])
            )
            if job["kind"] == "fold":
                from .folding import prediction_body

                body = prediction_body(candidate["sequence"], state["fold_protocol"])
            elif spec:
                from .complexes import prediction_body

                body = prediction_body(
                    {c["chain"]: c["sequence"] for c in spec["components"]},
                    candidate["sequence"],
                    binder_chain=spec["binder_chain"],
                    protocol=spec["complex"],
                )
            else:
                body = provider.prediction_body(
                    provider.target_sequence(target), candidate["sequence"]
                )
            if state.get("kind") == "reference_control" and not spec:
                body["input"]["model_options"] = {"seed": candidate["seed"]}
            if (job["kind"] == "fold" or spec) and job["status"] != "planned":
                frozen = json.loads((work / "request.json").read_text())
                frozen.pop("idempotency_key", None)
                if frozen != body:
                    raise ValueError(
                        "Folding or complex protocol changed after reservation; keep the original request."
                    )
            if job["status"] == "planned":
                quote = provider.json_request(
                    "POST",
                    provider.BOLTZ_URL + "/estimate-cost",
                    provider="boltz",
                    body=body,
                ).json()
                save(work / "estimate.json", quote)
                cost = float(quote["estimated_cost_usd"]) * 2
                if not math.isfinite(cost) or cost < 0:
                    raise ValueError("Invalid provider cost estimate.")
                body["idempotency_key"] = "studio-" + digest(body)
                (work / "request.json").write_text(json.dumps(body, indent=2))
                self.reserve(state, job, cost)
            if job["status"] == "reserved":
                body = json.loads((work / "request.json").read_text())
                response = provider.json_request(
                    "POST", provider.BOLTZ_URL, provider="boltz", body=body
                ).json()
                save(work / "job.json", response)
                job.update(status="submitted", remote_id=response["id"])
                self.write(state, "Boltz accepted " + job["id"] + ".")
                return
            retained = work / "provider-result.json"
            response = (
                json.loads(retained.read_text())
                if retained.is_file()
                else provider.json_request(
                    "GET", provider.BOLTZ_URL + "/" + job["remote_id"], provider="boltz"
                ).json()
            )
            save(work / "job.json", response)
            if response["status"] in ("pending", "running"):
                return
            if response["status"] != "succeeded":
                raise ValueError(
                    "Boltz prediction failed; inspect its saved job receipt."
                )
            if response.get("livemode") is not True:
                raise ValueError(
                    "Expected a real prediction; received a test-mode response."
                )
            samples = response["output"]["all_sample_results"]
            if spec and job["kind"] == "predict":
                return scientific_jobs.complete_complex(
                    self, state, job, work, provider, response, body
                )
            if job["kind"] == "fold":
                from .folding import assess_folds

                if (
                    response.get("model") != body["model"]
                    or response.get("id") != job["remote_id"]
                ):
                    raise ValueError(
                        "Folding response identity/model differs from the frozen request."
                    )
                if len(samples) > state["fold_protocol"]["samples"]:
                    raise ValueError("Folding returned unexpected extra samples.")
                save(retained, response)
                inputs = []
                for i, sample in enumerate(samples, 1):
                    cif = work / f"sample-{i}.cif"
                    if spec:
                        scientific_jobs.retained_artifact(
                            work,
                            cif.name,
                            lambda s=sample: provider.json_request(
                                "GET", s["structure"]["url"]
                            ).text.encode(),
                        )
                    elif not cif.is_file():
                        cif.write_text(
                            provider.json_request(
                                "GET", sample["structure"]["url"]
                            ).text
                        )
                    inputs.append(
                        dict(sample=i, cif=cif.read_text(), metrics=sample["metrics"])
                    )
                backbone = next(j for j in state["jobs"] if j["id"] == job["backbone"])
                assessment = assess_folds(
                    (folder / job["backbone"] / "designed-complex.pdb").read_text(),
                    candidate["sequence"],
                    inputs,
                    reference_chain=backbone["geometry"]["binder_chain"],
                    predicted_chain=state["fold_protocol"]["chain_id"],
                    expected_samples=state["fold_protocol"]["samples"],
                )
                assessment.update(
                    evidence_type=state.get("evidence_type", "actual prediction"),
                    prediction_id=job["remote_id"],
                    request_sha256=digest(body),
                    protocol=state["fold_protocol"],
                    model_version=response.get("version"),
                )
                candidate["folding"] = assessment
                if spec:
                    scientific_jobs.refresh_assessments(state)
                save(work / "assessment.json", assessment)
                self.write(
                    state,
                    "Retained all binder-alone samples for " + candidate["id"] + ".",
                )
                if assessment["status"] != "complete":
                    raise ValueError(assessment["reason"])
                save(response_file, response)
                job["status"] = "completed"
                if spec and state.get("kind") != "reference_control":
                    fold_stage = next(
                        s
                        for s in candidate["scientific_assessment"]["stages"]
                        if s["stage"] == "folding"
                    )
                    if fold_stage["decision"] == "reject":
                        candidate.update(
                            status="rejected",
                            downstream_skip_reason=fold_stage["reason"],
                        )
                        for later in state["jobs"]:
                            if (
                                later["id"] == candidate["id"]
                                and later["status"] == "planned"
                            ):
                                later.update(
                                    status="skipped", reason=fold_stage["reason"]
                                )
                        scientific_jobs.refresh_assessments(state)
                self.write(
                    state, "Completed independent folding for " + candidate["id"] + "."
                )
                return
            if len(samples) != 1:
                raise ValueError("Expected exactly one declared prediction sample.")
            cif = work / "predicted.cif"
            if not cif.exists():
                reply = provider.json_request("GET", samples[0]["structure"]["url"])
                cif.write_text(reply.text)
            measurements = provider.score_prediction(
                cif,
                folder / job["backbone"] / "designed-complex.pdb",
                target,
                state["settings"]["hotspots"],
                state["policy"],
                candidate["sequence"],
            )
            if state.get("kind") == "reference_control":
                from .reference import score_dockq

                comparison = score_dockq(
                    cif, folder / "reference" / "designed-complex.pdb"
                )
                if state["protocol"].get("kind") == "variant_diagnostic":
                    measurements["reference_pose_similarity_dockq"] = comparison[
                        "dockq"
                    ]
                    measurements["comparison_note"] = (
                        "Similarity to wild-type coordinates; mutant native pose and binding are unmeasured."
                    )
                else:
                    measurements.update(comparison)
            metrics = samples[0]["metrics"]
            candidate.update(
                status="predicted",
                measurements=measurements,
                confidence=metrics,
                binding_metrics=response["output"].get("binding_metrics"),
                prediction_id=response["id"],
            )
            passes = (
                measurements["binder_backbone_rmsd_angstrom"]
                <= state["policy"]["backbone_rmsd_max"]
                and len(measurements["hotspot_hits"])
                >= state["policy"]["minimum_hotspot_hits"]
                and metrics.get("iptm", 0) >= state["policy"]["iptm_min"]
            )
            candidate["assessment"] = (
                "passes exploratory checks" if passes else "misses exploratory checks"
            )
            if state.get("kind") == "reference_control":
                candidate["assessment"] = (
                    "Diagnostic only; not a binding verdict"
                    if state["protocol"].get("kind") == "variant_diagnostic"
                    else (
                        "meets per-sample pose threshold"
                        if measurements["dockq"]
                        >= state["protocol"]["median_dockq_min"]
                        else "misses per-sample pose threshold"
                    )
                )
            candidate["unassessed"] = [
                *(
                    []
                    if candidate.get("folding", {}).get("status") == "complete"
                    else ["Independent monomer refolding"]
                ),
                "Independent AF3 review",
                "Measured binding",
                "Specificity and developability",
            ]
            save(response_file, response)
            job["status"] = "completed"
            self.write(
                state,
                "Saved actual predicted structure and assessment for "
                + job["id"]
                + ".",
            )

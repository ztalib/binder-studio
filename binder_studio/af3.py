"""One explicitly authorized Vertex AF3 smoke test with an independent local guard.

No cloud work on import. The guard is a shutdown requester, not a billing guarantee.
Request receipts are write-once: an interrupted/unknown request is never resubmitted.
"""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from .review import save


def read(path):
    return json.loads(Path(path).read_text())


def once(path, value):
    with Path(path).open("x") as handle:
        json.dump(value, handle, indent=2)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def load(folder):
    plan = read(folder / "plan.json")
    signature = plan.pop("sha256")
    if fingerprint(plan) != signature:
        raise ValueError("The frozen AF3 plan changed.")
    plan["sha256"] = signature
    endpoint_id = plan["endpoint"].rsplit("/", 1)[-1]
    if not re.fullmatch(
        r"(?:[1-9][0-9]{0,9}|[a-z][a-z0-9-]{0,61}[a-z0-9])", endpoint_id
    ):
        raise ValueError(
            "Endpoint ID must meet the Google endpoint naming constraints."
        )
    if not re.fullmatch(
        r"projects/[a-z0-9-]+/locations/[a-z0-9-]+/models/[a-zA-Z0-9_-]+@1",
        plan["model"],
    ):
        raise ValueError("Use an explicit version-1 entitled model resource.")
    auth, price = read(folder / "authorization.json"), read(folder / "pricing.json")
    if (
        fingerprint(auth) != plan["authorization_sha256"]
        or fingerprint(price) != plan["pricing_sha256"]
    ):
        raise ValueError("Authorization or pricing changed after preparation.")
    if (
        not auth["approved"]
        or auth["max_deployments"] != 1
        or auth["max_predictions"] != 1
    ):
        raise ValueError(
            "This entry point permits exactly one deployment and prediction."
        )
    if (
        not 0 < plan["shutdown_after_seconds"] <= 1800
        or plan["operating_window_seconds"] > 3600
    ):
        raise ValueError("The supervised smoke-test window was enlarged.")
    reserved = price["total_hourly_usd"] * plan["operating_window_seconds"] / 3600
    if (
        reserved > auth["af3_allowance_usd"]
        or reserved + auth["prior_reserved_usd"] > auth["campaign_total_cap_usd"]
    ):
        raise ValueError("The deployment envelope exceeds the cumulative allowance.")
    if fingerprint(read(folder / "request.json")) != plan["request_sha256"]:
        raise ValueError("The frozen AF3 request changed.")
    for name, sha in plan["input_sha256"].items():
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != sha:
            raise ValueError("The frozen structural reference changed.")
    return plan


def cloud():
    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    return AuthorizedSession(credentials)


def endpoint_url(plan):
    region = plan["model"].split("/")[3]
    return f"https://{region}-aiplatform.googleapis.com/v1/{plan['endpoint']}"


def response_json(response):
    try:
        return response.json()
    except ValueError:
        return {"non_json_body": response.text[:1000]}


def dispatch(session, folder, label, url, body, timeout):
    """Reserve before sending. No retries, including after unknown outcomes."""
    once(folder / (label + "-request.json"), dict(time=time.time(), url=url, body=body))
    response = session.post(url, json=body, timeout=timeout)
    result = dict(
        time=time.time(),
        http_status=response.status_code,
        response=response_json(response),
    )
    once(folder / (label + "-response.json"), result)
    response.raise_for_status()
    return result["response"]


def poll(session, plan, operation, deadline, receipt=None):
    region = plan["model"].split("/")[3]
    while not operation.get("done"):
        if time.time() >= deadline:
            raise TimeoutError(
                "Operation exceeded its planned window; request shutdown."
            )
        time.sleep(5)
        response = session.get(
            f"https://{region}-aiplatform.googleapis.com/v1/{operation['name']}",
            timeout=30,
        )
        response.raise_for_status()
        operation = response.json()
    # Endpoint deletion can remove its scoped operation URLs. Preserve terminal
    # evidence before teardown so a later 404 never has to mean "finished".
    if receipt is not None:
        once(receipt, operation)
    if operation.get("error"):
        raise ValueError(
            "Cloud operation failed: " + json.dumps(operation["error"])[:500]
        )
    return operation


def inspect_endpoint(session, plan):
    response = session.get(endpoint_url(plan), timeout=30)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    endpoint = response.json()
    if endpoint.get("labels", {}).get("binder-studio-session") != plan["session_id"]:
        raise ValueError(
            "Endpoint ownership label differs. Refusing shutdown of another resource."
        )
    return endpoint


def outstanding_dispatches(session, folder, plan):
    """An absent endpoint is insufficient while creation/deployment outcome is unknown."""
    region = plan["model"].split("/")[3]
    for label in ("create", "deploy"):
        if not (folder / (label + "-request.json")).exists():
            continue
        response = folder / (label + "-response.json")
        if not response.exists():
            return True
        record = read(response)
        if not 200 <= record["http_status"] < 300:
            if 400 <= record["http_status"] < 500 and record["http_status"] not in (408, 429):
                continue
            return True
        operation = record["response"]
        terminal = folder / (label + "-operation-final.json")
        if terminal.exists():
            saved = read(terminal)
            if saved.get("name") == operation["name"] and saved.get("done"):
                continue
        r = session.get(
            f"https://{region}-aiplatform.googleapis.com/v1/{operation['name']}",
            timeout=30,
        )
        r.raise_for_status()
        if not r.json().get("done"):
            return True
    return False


def shutdown_step(session, folder, plan):
    """Act only on the owned endpoint; retain every shutdown attempt."""
    endpoint = inspect_endpoint(session, plan)
    if endpoint is None:
        return not outstanding_dispatches(session, folder, plan)
    root = folder / "shutdown"
    root.mkdir(exist_ok=True)
    stamp = str(time.time_ns())
    models = endpoint.get("deployedModels") or []
    if models:
        for model in models:
            response = session.post(
                endpoint_url(plan) + ":undeployModel",
                json={"deployedModelId": model["id"], "trafficSplit": {}},
                timeout=30,
            )
            once(
                root / (stamp + "-undeploy-" + model["id"] + ".json"),
                dict(
                    time=time.time(),
                    http_status=response.status_code,
                    response=response_json(response),
                ),
            )
    else:
        # No force: never delete a registered model or another endpoint.
        response = session.delete(endpoint_url(plan), timeout=30)
        once(
            root / (stamp + "-delete.json"),
            dict(
                time=time.time(),
                http_status=response.status_code,
                response=response_json(response),
            ),
        )
        # A stuck deployment can reject deletion; cancellation is only best effort.
        if response.status_code == 409 and (folder / "deploy-response.json").exists():
            operation = read(folder / "deploy-response.json")["response"]
            if operation.get("name"):
                region = plan["model"].split("/")[3]
                r = session.post(
                    f"https://{region}-aiplatform.googleapis.com/v1/{operation['name']}:cancel",
                    json={},
                    timeout=30,
                )
                once(
                    root / (stamp + "-cancel.json"),
                    dict(
                        time=time.time(),
                        http_status=r.status_code,
                        response=response_json(r),
                    ),
                )
    return False


def guard(folder):
    plan = load(folder)
    with (folder / "guard.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        launch = read(folder / "launch.json")
        session = cloud()
        while not (folder / "closed.json").exists():
            closing = (
                time.time() >= launch["shutdown_at"]
                or (folder / "stop-requested.json").exists()
            )
            record = dict(
                pid=os.getpid(),
                time=time.time(),
                shutdown_at=launch["shutdown_at"],
                closing=closing,
            )
            save(folder / "guard.json", record)
            if closing:
                try:
                    if shutdown_step(session, folder, plan):
                        elapsed = time.time() - launch["started_at"]
                        once(
                            folder / "closed.json",
                            dict(
                                time=time.time(),
                                endpoint_absent=True,
                                operations_finished=True,
                                elapsed_seconds=elapsed,
                                estimated_cost_usd=elapsed
                                / 3600
                                * read(folder / "pricing.json")["total_hourly_usd"],
                                invoice_verified=False,
                            ),
                        )
                        return
                except Exception as exc:
                    record["error"] = str(exc)[:500]
                    save(folder / "guard.json", record)
            time.sleep(10)


def score(folder):
    import gemmi
    from .providers import score_prediction
    from .reference import score_dockq

    plan = load(folder)
    response = read(folder / "predict-response.json")["response"]
    if str(response.get("modelVersionId")) != "1":
        raise ValueError("Returned model version differs from the frozen version.")
    models = response.get("predictions", [])
    if len(models) != 1 or not isinstance(models[0].get("structure_cif"), str):
        raise ValueError(
            "Expected exactly one retained structure; raw response preserved."
        )
    model = models[0]
    path = folder / "predicted.cif"
    if path.exists() and path.read_text() != model["structure_cif"]:
        raise ValueError("Refusing to replace a different prediction.")
    path.write_text(model["structure_cif"])
    request = read(folder / "request.json")["instances"][0]
    ref = next(
        s["protein"]["sequence"]
        for s in request["sequences"]
        if s["protein"]["id"] == "A"
    )
    metrics = score_prediction(
        path,
        folder / "reference.pdb",
        (folder / "target.pdb").read_text(),
        plan["hotspots"],
        {"contact_angstrom": 5},
        ref,
    )
    structure = gemmi.read_structure(str(path))
    structure.write_pdb(str(folder / "predicted.pdb"))
    metrics.update(score_dockq(folder / "predicted.pdb", folder / "reference.pdb"))
    result = dict(
        evidence_type="Actual AF3 prediction",
        seed=request["modelSeeds"][0],
        samples=1,
        measurements=metrics,
        reported_confidence={k: v for k, v in model.items() if k != "structure_cif"},
        criterion=dict(
            dockq_min=plan["dockq_min"], passed=metrics["dockq"] >= plan["dockq_min"]
        ),
        interpretation="Single-seed known-pair pose recovery, not de novo binder success or measured binding.",
    )
    save(folder / "result.json", result)
    return result


def run(folder):
    plan = load(folder)
    if time.time() - read(folder / "pricing.json")["checked_at"] > 86400:
        raise ValueError("Refresh pricing and prepare again before launch.")
    session = cloud()
    if inspect_endpoint(session, plan) is not None:
        raise ValueError("Endpoint already exists. Reconcile instead of redeploying.")
    # A known pre-deployment validation repair cannot renew the original clock.
    started = min(time.time(), plan.get("first_start_at", time.time()))
    launch = dict(
        started_at=started,
        shutdown_at=started + plan["shutdown_after_seconds"],
        operating_deadline=started + plan["operating_window_seconds"],
        plan_sha256=plan["sha256"],
        deployments_reserved=1,
        reserved_usd=read(folder / "pricing.json")["total_hourly_usd"]
        * plan["operating_window_seconds"]
        / 3600,
    )
    once(folder / "launch.json", launch)
    with (folder / "guard.log").open("a") as log:
        process = subprocess.Popen(
            [
                "caffeinate",
                "-i",
                sys.executable,
                "-m",
                "binder_studio.af3",
                "guard",
                str(folder.resolve()),
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    save(folder / "guard-process.json", {"pid": process.pid})
    try:
        for _ in range(30):
            if (folder / "guard.json").exists():
                break
            if process.poll() is not None:
                raise RuntimeError("Shutdown guard exited before deployment.")
            time.sleep(0.2)
        else:
            raise RuntimeError("Shutdown guard did not become ready.")
        parent = plan["endpoint"].rsplit("/endpoints/", 1)[0]
        base = endpoint_url(plan).split("/v1/")[0] + "/v1/"
        body = dict(
            displayName="binder-studio-af3-" + plan["session_id"],
            labels={"binder-studio-session": plan["session_id"]},
            dedicatedEndpointEnabled=True,
            clientConnectionConfig={"inferenceTimeout": "600s"},
        )
        operation = dispatch(
            session,
            folder,
            "create",
            base
            + parent
            + "/endpoints?endpointId="
            + plan["endpoint"].rsplit("/", 1)[1],
            body,
            60,
        )
        poll(session, plan, operation, started + 180, folder / "create-operation-final.json")
        body = dict(
            deployedModel=dict(
                model=plan["model"],
                displayName="binder-studio-af3",
                dedicatedResources=dict(
                    machineSpec=dict(
                        machineType="a3-highgpu-1g",
                        acceleratorType="NVIDIA_H100_80GB",
                        acceleratorCount=1,
                        reservationAffinity={
                            "reservationAffinityType": "NO_RESERVATION"
                        },
                    ),
                    minReplicaCount=1,
                    maxReplicaCount=1,
                ),
            ),
            trafficSplit={"0": 100},
        )
        operation = dispatch(
            session, folder, "deploy", endpoint_url(plan) + ":deployModel", body, 60
        )
        poll(session, plan, operation, started + 1080, folder / "deploy-operation-final.json")
        endpoint = inspect_endpoint(session, plan)
        dns = endpoint.get("dedicatedEndpointDns", "")
        if not dns.endswith(".prediction.vertexai.goog") or "/" in dns:
            raise ValueError("Missing or unexpected dedicated prediction hostname.")
        if time.time() + 660 >= launch["shutdown_at"]:
            raise ValueError("Insufficient time for one request before shutdown.")
        if (
            process.poll() is not None
            or time.time() - read(folder / "guard.json")["time"] > 60
        ):
            raise ValueError("Shutdown guard is not healthy.")
        url = f"https://{dns}/v1/{plan['endpoint']}:predict"
        request = read(folder / "request.json")
        check = {**request, "parameters": {**request["parameters"], "dry_run": True}}
        dispatch(session, folder, "schema", url, check, 60)
        if time.time() + 610 >= launch["shutdown_at"]:
            raise ValueError("Insufficient remaining prediction window.")
        dispatch(session, folder, "predict", url, request, 600)
    except BaseException as exc:
        save(
            folder / "execution-error.json",
            dict(time=time.time(), error=str(exc)[:700], no_retry=True),
        )
        raise
    finally:
        save(
            folder / "stop-requested.json",
            dict(
                time=time.time(),
                reason="Test returned or failed; request teardown immediately.",
            ),
        )
        save(folder / "execution-finished.json", dict(time=time.time()))
        print(
            "Prediction execution ended; independent guard is verifying cloud shutdown.",
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["run", "guard", "score", "status", "stop"])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    if args.action == "run":
        run(args.folder)
    elif args.action == "guard":
        guard(args.folder)
    elif args.action == "score":
        print(json.dumps(score(args.folder), indent=2))
    elif args.action == "stop":
        save(
            args.folder / "stop-requested.json",
            dict(time=time.time(), reason="Explicit stop request"),
        )
    else:
        print(
            json.dumps(
                {
                    p.name: read(p)
                    for p in [
                        args.folder / n
                        for n in (
                            "launch.json",
                            "guard.json",
                            "execution-error.json",
                            "closed.json",
                        )
                    ]
                    if p.exists()
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()

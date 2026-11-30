"""Read-only AF3 cloud inventory. No deploy, prediction, deletion or API enablement."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import time

REGIONS = "us-west1 us-west2 us-west4 us-central1 us-east1 us-east4 us-east5 us-south1 northamerica-northeast1 northamerica-northeast2 southamerica-east1 europe-west1 europe-west2 europe-west3 europe-west4 europe-west6 europe-west8 europe-west9 europe-central2 asia-east1 asia-east2 asia-northeast1 asia-northeast3 asia-south1 asia-southeast1 asia-southeast2 australia-southeast1".split()


def main():
    import google.auth
    from google.auth.transport.requests import AuthorizedSession, Request

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    credentials.refresh(Request())

    def read(region):
        session = AuthorizedSession(credentials)
        result = {
            "region": region,
            "endpoints": [],
            "active_jobs": [],
            "active_operations": [],
            "errors": [],
        }
        try:
            for resource in [
                "endpoints",
                "customJobs",
                "batchPredictionJobs",
                "operations",
            ]:
                url = f"https://{region}-aiplatform.googleapis.com/v1/projects/{args.project}/locations/{region}/{resource}"
                params = {"pageSize": 100}
                while True:
                    response = session.get(url, params=params, timeout=20)
                    if not response.ok:
                        result["errors"].append(
                            {
                                "resource": resource,
                                "status": response.status_code,
                                "message": response.json()
                                .get("error", {})
                                .get("message", "")[:300],
                            }
                        )
                        break
                    body = response.json()
                    for item in body.get(resource, []):
                        if resource == "endpoints":
                            result["endpoints"].append(
                                {
                                    k: item.get(k)
                                    for k in [
                                        "name",
                                        "displayName",
                                        "deployedModels",
                                        "clientConnectionConfig",
                                    ]
                                }
                            )
                        elif resource == "operations" and not item.get("done", False):
                            result["active_operations"].append(
                                {
                                    "name": item["name"],
                                    "metadata_type": item.get("metadata", {}).get(
                                        "@type"
                                    ),
                                }
                            )
                        elif item.get("state") in [
                            "JOB_STATE_QUEUED",
                            "JOB_STATE_PENDING",
                            "JOB_STATE_RUNNING",
                            "JOB_STATE_CANCELLING",
                        ]:
                            result["active_jobs"].append(
                                {
                                    k: item.get(k)
                                    for k in ["name", "displayName", "state"]
                                }
                            )
                    if not body.get("nextPageToken"):
                        break
                    params["pageToken"] = body["nextPageToken"]
        except Exception as exc:
            result["errors"].append({"message": str(exc)[:300]})
        finally:
            session.close()
        return result

    with ThreadPoolExecutor(max_workers=6) as pool:
        regions = list(pool.map(read, REGIONS))
    with AuthorizedSession(credentials) as session:
        response = session.get(
            f"https://compute.googleapis.com/compute/v1/projects/{args.project}/aggregated/instances",
            timeout=30,
        )
        compute = {"status": response.status_code, "instances": []}
        if response.ok:
            for zone, items in response.json().get("items", {}).items():
                compute["instances"].extend(
                    {
                        "name": v["name"],
                        "zone": zone,
                        "status": v["status"],
                        "scheduling": v.get("scheduling"),
                    }
                    for v in items.get("instances", [])
                )
            if response.json().get("nextPageToken"):
                compute["incomplete"] = "Additional instance pages require review"
        else:
            compute["error"] = response.json().get("error", {}).get("message", "")[:300]
    record = dict(
        time=time.time(),
        project=args.project,
        regions=regions,
        compute=compute,
        conclusion="Point-in-time cloud inventory only. Consult saved session receipts for historical deployments, predictions and lifecycle limits.",
        limitations="Read-only inventory, not a billing statement. Storage and other services may have existing charges; failed queries are unknown, not OFF.",
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(record, indent=2) + "\n")
    print(
        json.dumps(
            dict(
                regions_checked=len(regions),
                deployed_models=sum(
                    len(e.get("deployedModels") or [])
                    for r in regions
                    for e in r["endpoints"]
                ),
                active_jobs=sum(len(r["active_jobs"]) for r in regions),
                active_operations=sum(len(r["active_operations"]) for r in regions),
                failed_queries=sum(len(r["errors"]) for r in regions),
                compute=compute,
            )
        )
    )


if __name__ == "__main__":
    main()

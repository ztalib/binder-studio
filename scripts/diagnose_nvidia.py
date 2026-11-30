"""One operator-requested NVIDIA probe, charged to an existing scientific run's limits."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from binder_studio.live import LiveRuns
from binder_studio.review import save


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("--workspace", default=".studio")
    parser.add_argument("--job", required=True)
    parser.add_argument("--poll-seconds", type=int, choices=(30, 300), default=300)
    parser.add_argument(
        "--function-id",
        help="Use the official direct NVCF route instead of the health gateway.",
    )
    args = parser.parse_args()
    runs = LiveRuns(args.workspace)
    folder = runs.folder(args.run)
    with open(folder / "worker.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = runs.get(args.run)
        if state["status"] != "blocked":
            raise ValueError("Pause the run before a diagnostic submission.")
        job = next(
            j for j in state["jobs"] if j["id"] == args.job and j["kind"] == "generate"
        )
        body = json.loads((folder / job["id"] / "request.json").read_text())
        diagnostics = state.setdefault("diagnostics", [])
        if len(diagnostics) >= 3:
            raise ValueError(
                "Three diagnostic submissions already used. Stop and review."
            )
        if args.function_id:
            from uuid import UUID

            function_id = str(UUID(args.function_id))
            url = "https://api.nvcf.nvidia.com/v2/nvcf/pexec/functions/" + function_id
        else:
            url = "https://health.api.nvidia.com/v1/biology/ipd/rfdiffusion/generate"
        timeout = min(args.poll_seconds + 30, int(state["deadline"] - time.time()))
        if timeout < args.poll_seconds + 5:
            raise ValueError("Insufficient time remains in the original allowance.")
        key = os.environ.get("NVIDIA_API_KEY", "").strip()
        if not key or any(c in key for c in '\r\n"'):
            raise ValueError("Configure a valid NVIDIA_API_KEY.")
        record = dict(
            id="diagnostic-" + str(len(diagnostics) + 1),
            kind="generate",
            url=url,
            poll_seconds=args.poll_seconds,
            source_job=job["id"],
            status="planned",
            started_at=time.time(),
        )
        diagnostics.append(record)
        work = folder / record["id"]
        work.mkdir()
        save(work / "request.json", body)
        runs.reserve(state, record, 0)
        state["reason"] = (
            "Testing NVIDIA with a bounded curl request; prior attempts retained."
        )
        runs.write(state, state["reason"])
        # Credential arrives on stdin, never in process arguments or saved headers.
        config = 'header = "Authorization: Bearer ' + key + '"\n'
        command = [
            "curl",
            "--silent",
            "--show-error",
            "--config",
            "-",
            "--request",
            "POST",
            url,
            "--header",
            "Content-Type: application/json",
            "--header",
            "Accept: application/json",
            "--header",
            "NVCF-POLL-SECONDS: " + str(args.poll_seconds),
            "--data-binary",
            "@" + str(work / "request.json"),
            "--dump-header",
            str(work / "response-headers.txt"),
            "--output",
            str(work / "response-body.txt"),
            "--max-time",
            str(timeout),
            "--write-out",
            "%{http_code}",
        ]
        result = subprocess.run(
            command, input=config, text=True, capture_output=True, timeout=timeout + 5
        )
        record.update(
            status="returned",
            http_status=int(result.stdout or "0"),
            curl_exit_code=result.returncode,
            elapsed_seconds=round(time.time() - record["started_at"], 3),
        )
        (work / "stderr.txt").write_text(result.stderr)
        headers = (work / "response-headers.txt").read_text()
        for line in headers.splitlines():
            if line.lower().startswith("nvcf-reqid:"):
                record["remote_id"] = line.split(":", 1)[1].strip()
        save(work / "receipt.json", record)
        state["reason"] = (
            "NVIDIA curl diagnostic returned HTTP "
            + str(record["http_status"])
            + "; review its saved receipt."
        )
        runs.write(state, state["reason"])
        print(json.dumps(record, indent=2))


if __name__ == "__main__":
    main()

"""Serve the local control panel and advance authorized fixture work."""

import argparse
import json
import logging
import os
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from .campaign import Campaigns, Conflict
from .environment import (
    load_environment,
    resources,
    workspace_path,
    is_demo,
    require_writable,
)
from .evidence import digest, load_case
from .live import LiveRuns
from .review import review_rows, sign_off


class LocalServer(ThreadingHTTPServer):
    # Browsers fetch scripts and start polling together. Keep those short bursts
    # queued instead of resetting connections with the default five-slot backlog.
    request_queue_size = 64


def handler(store, workspace, example, cases_dir=None):
    live = LiveRuns(workspace)
    from .agents import Agents

    agents = Agents(workspace, store, live)
    catalogue = {}
    for path in (
        sorted(Path(cases_dir or "examples").glob("*/case.json"))
        if cases_dir is not None
        else []
    ):
        case, _ = load_case(path)
        catalogue[path.parent.name] = (path, case)

    def protocols(filename="reference-test.json"):
        return {
            key: json.loads((path.parent / filename).read_text())
            for key, (path, _) in catalogue.items()
            if (path.parent / filename).is_file()
        }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, data, mime="application/json"):
            body = json.dumps(data).encode() if mime == "application/json" else data
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def local(self):
            host = self.headers.get("Host")
            return host == f"127.0.0.1:{self.server.server_port}" and self.headers.get(
                "Origin"
            ) in (None, "http://" + host)

        def do_GET(self):
            if not self.local():
                return self.send(403, {"error": "Open the local Studio address."})
            route = urlsplit(self.path).path
            if route == "/":
                return self.send(
                    200,
                    Path(__file__).with_name("studio.html").read_bytes(),
                    "text/html; charset=utf-8",
                )
            if route in (
                "/studio.js",
                "/demo-mode.js",
                "/studio.css",
                "/structure.js",
                "/workspace.js",
                "/workspace.css",
                "/agents.js",
                "/onboarding.js",
            ):
                mime = "text/javascript" if route.endswith(".js") else "text/css"
                return self.send(
                    200, Path(__file__).with_name(route[1:]).read_bytes(), mime
                )
            if route == "/api/workspace":
                return self.send(
                    200,
                    {
                        "read_only": is_demo(workspace),
                        "mode": "saved-demo" if is_demo(workspace) else "live",
                    },
                )
            if route == "/api/cases":
                return self.send(
                    200,
                    [
                        {"id": key, "case": case, "revision": digest(case)}
                        for key, (_, case) in catalogue.items()
                    ],
                )
            if route == "/api/example":
                return self.send(
                    200, json.loads(example.read_text()) if example.is_file() else None
                )
            if route == "/api/reviews":
                return self.send(200, review_rows(workspace / "reviews"))
            if route == "/api/agent-config":
                try:
                    return self.send(
                        200,
                        {
                            "profile": agents.config(),
                            "configured": bool(os.environ.get("OPENAI_API_KEY")),
                        },
                    )
                except ValueError as exc:
                    return self.send(200, {"configured": False, "error": str(exc)})
            if route.startswith("/api/analysis/"):
                from .analysis import latest

                key = route.rsplit("/", 1)[1]
                try:
                    store.get(key)
                    return self.send(200, latest(agents, key))
                except ValueError as exc:
                    return self.send(404, {"error": str(exc)})
            if route.startswith("/api/agents/"):
                try:
                    state = agents.view(route.rsplit("/", 1)[1])
                    return self.send(200, state)
                except ValueError as exc:
                    return self.send(404, {"error": str(exc)})
            if route == "/api/readiness":
                from .readiness import status

                return self.send(200, status())
            if route == "/api/connections":
                check = workspace / "connection-check.json"
                return self.send(
                    200,
                    {
                        "configured": {
                            key: bool(os.environ.get(key))
                            for key in (
                                "NVIDIA_API_KEY",
                                "BOLTZ_API_KEY",
                                "OPENAI_API_KEY",
                            )
                        },
                        "check": json.loads(check.read_text())
                        if check.exists()
                        else None,
                    },
                )
            if route.startswith("/api/live/"):
                return self.send(200, live.list(route.rsplit("/", 1)[1]))
            if route.startswith("/api/af3/"):
                from .af3_records import records

                key = route.rsplit("/", 1)[1]
                try:
                    store.get(key)
                    return self.send(200, records(workspace, key))
                except ValueError as exc:
                    return self.send(404, {"error": str(exc)})
            if route.startswith("/api/af3-file/"):
                from .af3_records import artifact

                try:
                    _, _, _, identifier, name = route.split("/")
                    return self.send(
                        200,
                        artifact(workspace, identifier, name).read_bytes(),
                        {
                            "protein-comparison.png": "image/png",
                            "protein-comparison.pdf": "application/pdf",
                        }.get(name, "text/plain; charset=utf-8"),
                    )
                except ValueError as exc:
                    return self.send(404, {"error": str(exc)})
            if route.startswith("/api/protein/"):
                from .structures import candidate_view

                try:
                    _, _, _, key, candidate = route.split("/")
                    return self.send(
                        200,
                        candidate_view(
                            live,
                            key,
                            candidate,
                            int(
                                parse_qs(urlsplit(self.path).query).get(
                                    "sample", ["1"]
                                )[0]
                            ),
                        ),
                    )
                except (ValueError, RuntimeError, IndexError) as exc:
                    return self.send(404, {"error": str(exc)})
            if route in ("/api/control-protocols", "/api/diagnostic-protocols"):
                return self.send(
                    200,
                    [
                        {"id": k, "protocol": p, "revision": digest(p)}
                        for k, p in protocols(
                            "variant-test.json"
                            if route == "/api/diagnostic-protocols"
                            else "reference-test.json"
                        ).items()
                    ],
                )
            if route.startswith("/api/scientific-file/"):
                try:
                    _, _, _, key, job, name = route.split("/")
                    state = live.get(key)
                    allowed_jobs = {j["id"] for j in state["jobs"]} | {
                        j.get("backbone", "") for j in state["jobs"]
                    }
                    allowed_names = {
                        "predicted.cif",
                        "request.json",
                        "response.json",
                        "designed-complex.pdb",
                        "assessment.json",
                    } | {f"sample-{i}.cif" for i in range(1, 11)}
                    if job not in allowed_jobs or name not in allowed_names:
                        raise ValueError("Unknown scientific artifact.")
                    path = live.folder(key) / job / name
                    if not path.is_file():
                        raise ValueError("Artifact is not available yet.")
                    return self.send(
                        200, path.read_bytes(), "text/plain; charset=utf-8"
                    )
                except ValueError as exc:
                    return self.send(404, {"error": str(exc)})
            if route == "/api/project":
                from .af3_records import records

                return self.send(
                    200,
                    {
                        "runs": live.list(),
                        "af3": [
                            dict(r, campaign_id=key)
                            for key in store.ids()
                            for r in records(workspace, key)
                        ],
                    },
                )
            if route == "/api/campaign-labels":
                return self.send(
                    200,
                    [{"id": key, **store.get(key)["display"]} for key in store.ids()],
                )
            if route == "/api/campaigns":
                return self.send(200, store.ids())
            if route.startswith("/api/target/"):
                try:
                    _, _, _, key, plan = route.split("/")
                    return self.send(
                        200, store.target_input(key, plan).encode(), "chemical/x-pdb"
                    )
                except ValueError as exc:
                    return self.send(400, {"error": str(exc)})
            if route.startswith("/api/campaigns/"):
                try:
                    return self.send(200, store.get(route.rsplit("/", 1)[1]))
                except ValueError as exc:
                    return self.send(404, {"error": str(exc)})
            self.send(404, {"error": "Unknown page."})

        def do_POST(self):
            if (
                not self.local()
                or self.headers.get_content_type() != "application/json"
            ):
                return self.send(403, {"error": "Use the local Studio controls."})
            try:
                require_writable(workspace)
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 128000:
                    raise ValueError("Request size is outside the accepted range.")
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError("Expected a JSON object.")
                if self.path == "/api/campaigns":
                    if data.get("case_id"):
                        if data["case_id"] not in catalogue:
                            raise ValueError("Unknown case selection.")
                        case, assets = load_case(catalogue[data["case_id"]][0])
                        if data.get("case_revision") != digest(case):
                            raise Conflict(
                                "The case changed after preview. Reopen setup on the refreshed server."
                            )
                        case["objective"] = data["case"]["objective"]
                        case["rounds"] = data["case"]["rounds"]
                        return self.send(
                            201,
                            store.create(
                                case,
                                data["limits"],
                                assets,
                                name=data.get("name"),
                                timezone=data.get("timezone"),
                            ),
                        )
                    return self.send(
                        201,
                        store.create(
                            data["case"],
                            data["limits"],
                            name=data.get("name"),
                            timezone=data.get("timezone"),
                        ),
                    )
                if self.path == "/api/target/import":
                    from .target_import import import_target

                    return self.send(
                        200,
                        import_target(
                            store,
                            data["id"],
                            data["version"],
                            data["accession"],
                            data.get("chain", ""),
                        ),
                    )
                if self.path == "/api/campaigns/rename":
                    return self.send(
                        200, store.rename(data["id"], data["version"], data["name"])
                    )
                if self.path == "/api/agents/recommend":
                    from .decisions import recommend

                    return self.send(
                        200,
                        recommend(
                            agents,
                            data["campaign_id"],
                            data["request_id"],
                            data.get("preferred", "auto"),
                            data.get("phase", "review"),
                        ),
                    )
                if self.path == "/api/agents/package":
                    from .decisions import prepare_package

                    return self.send(
                        200,
                        prepare_package(agents, data["campaign_id"], data["entry_id"]),
                    )
                if self.path == "/api/analysis/run":
                    from .analysis import run_checks, CHECKS

                    return self.send(
                        200, run_checks(agents, data["campaign_id"], list(CHECKS))
                    )
                if self.path == "/api/agents/ask":
                    return self.send(
                        200,
                        agents.ask(
                            data["campaign_id"],
                            data["mode"],
                            data["message"],
                            data["request_id"],
                            fresh=data.get("fresh") is True,
                        ),
                    )
                if self.path == "/api/agents/renew":
                    return self.send(
                        200,
                        agents.renew(
                            data["campaign_id"],
                            seconds=data["seconds"],
                            additional_calls=data["additional_calls"],
                            max_agent_cost_usd=data["max_agent_cost_usd"],
                        ),
                    )
                if self.path == "/api/agents/budget":
                    return self.send(
                        200,
                        agents.update_budget(
                            data["campaign_id"],
                            request_id=data["request_id"],
                            expected_cap_usd=data["expected_cap_usd"],
                            total_cap_usd=data["total_cap_usd"],
                        ),
                    )
                if self.path == "/api/agents/authorize-review":
                    return self.send(
                        200,
                        agents.authorize_review(
                            data["campaign_id"],
                            request_id=data["request_id"],
                            expected_cap_usd=data["expected_cap_usd"],
                            total_cap_usd=data["total_cap_usd"],
                            review_reservation_usd=data["review_reservation_usd"],
                        ),
                    )
                if self.path == "/api/agents/accept":
                    return self.send(
                        200,
                        agents.accept(
                            data["campaign_id"],
                            data["entry_id"],
                            save_only=data.get("save_only") is True,
                        ),
                    )
                if self.path == "/api/agents/execute":
                    from .readiness import require_ready

                    require_ready()
                    if "allowance" in data:
                        agents.authorize_run(
                            data["campaign_id"],
                            data["entry_id"],
                            seconds=data["allowance"]["seconds"],
                            expected_cap_usd=data["allowance"]["expected_cap_usd"],
                            fold_protocol=data["allowance"].get("fold_protocol"),
                            science_spec=data["allowance"].get("science_spec"),
                        )
                    return self.send(
                        200,
                        agents.accept(
                            data["campaign_id"], data["entry_id"], execute=True
                        ),
                    )
                if self.path == "/api/agents/revise":
                    return self.send(
                        200,
                        agents.revise(
                            data["campaign_id"], data["entry_id"], data["changes"]
                        ),
                    )
                if self.path == "/api/connections":
                    if set(data) - {
                        "NVIDIA_API_KEY",
                        "BOLTZ_API_KEY",
                        "OPENAI_API_KEY",
                    }:
                        raise ValueError("Unsupported connection.")
                    for key, value in data.items():
                        if (
                            not isinstance(value, str)
                            or not 1 <= len(value.strip()) <= 4096
                        ):
                            raise ValueError("Enter a valid credential.")
                    os.environ.update(
                        {key: value.strip() for key, value in data.items()}
                    )
                    return self.send(200, {"saved": "Updated for this server session."})
                if self.path == "/api/live/preflight":
                    from . import providers
                    from .review import save

                    target = store.target_input(
                        data["campaign_id"], data["preparation_id"]
                    )
                    result = {"time": time.time(), "gpu_submissions": 0}
                    try:
                        quote = providers.json_request(
                            "POST",
                            providers.BOLTZ_URL + "/estimate-cost",
                            provider="boltz",
                            body=providers.prediction_body(
                                providers.target_sequence(target), "A" * 60
                            ),
                        ).json()
                        result.update(status="ready", estimate=quote)
                    except Exception as exc:
                        result.update(status="blocked", reason=str(exc)[:700])
                    save(workspace / "connection-check.json", result)
                    return self.send(200, result)
                if self.path == "/api/control/diagnostic":
                    from .reference import create_diagnostic_control

                    protocol = protocols("variant-test.json").get(data["protocol_id"])
                    if not protocol or digest(protocol) != data["protocol_revision"]:
                        raise ValueError(
                            "Reopen the current diagnostic protocol before running."
                        )
                    return self.send(
                        200,
                        create_diagnostic_control(
                            live,
                            store,
                            agents,
                            data["campaign_id"],
                            protocol,
                            data["authorization"],
                        ),
                    )
                if self.path == "/api/control/start":
                    from .reference import create_control

                    protocol = protocols().get(data["protocol_id"])
                    if not protocol or digest(protocol) != data["protocol_revision"]:
                        raise Conflict(
                            "The control protocol changed. Review its current version."
                        )
                    return self.send(
                        201,
                        create_control(live, store, data["parent_run_id"], protocol),
                    )
                if self.path == "/api/live/start":
                    if live.list(data["campaign_id"]):
                        raise ValueError(
                            "This campaign already has scientific work. Use the current recommendation to continue its cumulative allowance."
                        )
                    return self.send(
                        201,
                        live.create(
                            store,
                            data["campaign_id"],
                            data["preparation_id"],
                            max_cost_usd=data["max_cost_usd"],
                            backbones=data["backbones"],
                            sequences=data["sequences"],
                            fold_protocol=data.get("fold_protocol"),
                            science_spec=data.get("science_spec"),
                            reference_assets=agents.scientific_inputs(
                                data["campaign_id"],
                                next(
                                    p["settings"]
                                    for p in store.get(data["campaign_id"])[
                                        "preparations"
                                    ]
                                    if p["id"] == data["preparation_id"]
                                ),
                                data["science_spec"],
                            )
                            if data.get("science_spec")
                            else None,
                        ),
                    )
                if self.path == "/api/live/resume":
                    return self.send(
                        200,
                        live.resume(
                            data["id"], defer_unknown=data.get("defer_unknown") is True
                        ),
                    )
                if self.path == "/api/live/accept":
                    return self.send(200, live.accept(data["id"], data["proposal_id"]))
                if self.path == "/api/live/stop":
                    live.stop(data["id"])
                    return self.send(200, {"requested": True})
                if self.path == "/api/prepare":
                    return self.send(
                        201,
                        store.prepare(data["id"], data["version"], data["settings"]),
                    )
                if self.path == "/api/walkthrough":
                    sign_off(
                        workspace / "reviews", data["turn"], data["head"], data["note"]
                    )
                    return self.send(201, {"saved": True})
                if self.path == "/api/command":
                    return self.send(
                        200, store.command(data["id"], data["version"], data["action"])
                    )
                return self.send(404, {"error": "Unknown command."})
            except Conflict as exc:
                self.send(409, {"error": str(exc)})
            except (TypeError, ValueError, KeyError) as exc:
                self.send(400, {"error": str(exc)})

    return Handler


def main():
    load_environment()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--workspace", type=Path, default=workspace_path())
    parser.add_argument("--cases", type=Path, default=resources() / "examples")
    parser.add_argument(
        "--example", type=Path, default=resources() / "examples/synthetic.json"
    )
    args = parser.parse_args()
    store = Campaigns(args.workspace / "campaigns.sqlite")
    server = LocalServer(
        ("127.0.0.1", args.port),
        handler(store, args.workspace, args.example, args.cases),
    )
    stop = threading.Event()

    def worker():
        while not stop.wait(0.75):
            if is_demo(args.workspace):
                continue
            for key in store.ids(running=True):
                try:
                    store.step(key)
                except Exception:
                    logging.exception("Local checkpoint failed for %s.", key)
                    store.pause_on_error(
                        key,
                        "Checkpoint failed. Inspect the local server log before resuming.",
                    )

    def scientific_worker():
        live = LiveRuns(args.workspace)
        from .agents import Agents
        from .decisions import advance

        adviser = Agents(args.workspace, store, live)
        while not stop.wait(5):
            if is_demo(args.workspace):
                continue
            for state in live.list():
                if state["status"] == "running" or (
                    state["status"] == "awaiting_review"
                    and state.get("auto_review_request_id")
                ):
                    try:
                        advance(adviser, state["id"])
                    except Exception:
                        logging.exception(
                            "Scientific checkpoint failed for %s", state["id"]
                        )

    scientific = threading.Thread(target=scientific_worker, daemon=True)
    scientific.start()
    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    print(f"Open http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        thread.join()
        server.server_close()


if __name__ == "__main__":
    main()

"""Execute the shipped MBP notebook and real browser against one clean demo workspace."""

import os
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import nbformat
from nbclient import NotebookClient
from playwright.sync_api import sync_playwright
from binder_studio.demo import import_demo
from binder_studio.workspace import open_workspace
from binder_studio.review_data import stage_report

ROOT = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp) / "demo"
        manifest = import_demo(workspace)
        env = {k: v for k, v in os.environ.items() if not k.endswith("API_KEY")}
        env["STUDIO_DEMO_WORKSPACE"] = str(workspace)
        notebook = nbformat.read(ROOT / "notebooks/mbp_demo.ipynb", as_version=4)
        # No requests from a demo kernel, even if another local process holds keys.
        notebook.cells.insert(
            0,
            nbformat.v4.new_code_cell(
                "import socket\ndef forbidden(*args, **kwargs): raise AssertionError('Demo attempted network access')\nsocket.create_connection=forbidden\nsocket.socket.connect=forbidden\n"
            ),
        )
        old = os.environ.get("STUDIO_DEMO_WORKSPACE")
        os.environ["STUDIO_DEMO_WORKSPACE"] = str(workspace)
        try:
            NotebookClient(
                notebook,
                timeout=120,
                kernel_name=os.environ.get("STUDIO_TEST_KERNEL", "binder-studio"),
            ).execute(cwd=str(ROOT))
        finally:
            if old is None:
                os.environ.pop("STUDIO_DEMO_WORKSPACE", None)
            else:
                os.environ["STUDIO_DEMO_WORKSPACE"] = old
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "binder_studio.web",
                "--workspace",
                str(workspace),
                "--port",
                "0",
            ],
            cwd=ROOT,
            env=env,
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            line = server.stdout.readline().strip()
            if not line.startswith("Open http://"):
                raise AssertionError("Server failed to start")
            url = line.split()[-1]
            with sync_playwright() as pw:
                options = (
                    {"executable_path": os.environ["STUDIO_CHROMIUM"]}
                    if os.environ.get("STUDIO_CHROMIUM")
                    else {}
                )
                browser = pw.chromium.launch(**options)
                page = browser.new_page()
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(url)
                page.locator("#demoBanner").wait_for(state="visible")
                # Imported historical target evidence stays complete even when its next proposal is stale.
                page.locator(
                    '#workflowNav > button[data-step="discover"][data-state="complete"]'
                ).wait_for()
                runs = page.evaluate(
                    "async key => (await fetch('/api/live/'+key)).json()",
                    manifest["campaign_id"],
                )
                store, live, agents = open_workspace(workspace)
                assert runs == live.list(manifest["campaign_id"])
                reports = [
                    stage_report(r, n)
                    for r in reversed(runs)
                    if r.get("kind") != "reference_control"
                    for n in range(1, r["round"] + 1)
                ]
                texts = "".join(
                    o.get("text", "")
                    for c in notebook.cells
                    for o in c.get("outputs", [])
                )
                # Browser JSON normalizes 3.0 to 3; compare records, not their spelling.
                records_line = next(
                    line
                    for line in texts.splitlines()
                    if line.startswith("STAGE_RECORDS ")
                )
                observed = json.loads(records_line.removeprefix("STAGE_RECORDS "))
                assert observed == reports
                latest = next(r for r in runs if r.get("kind") != "reference_control")
                candidate = next(
                    c
                    for c in latest["candidates"]
                    if c.get("selection", {}).get("selected")
                )
                response = page.request.get(
                    url + "/api/protein/" + latest["id"] + "/" + candidate["id"]
                )
                assert response.ok, response.text()
                rejected = page.request.post(
                    url + "/api/agents/recommend",
                    data={
                        "campaign_id": manifest["campaign_id"],
                        "request_id": "a" * 32,
                    },
                )
                assert rejected.status == 400 and "read-only" in rejected.text()
                assert not errors, errors
                browser.close()
            print(
                "Release demo: six rounds; notebook/API agreement; actual saved structure; read-only browser; no provider calls."
            )
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()

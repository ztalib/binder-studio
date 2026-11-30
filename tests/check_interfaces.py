"""Walk the real browser and notebook through one interrupted offline campaign."""

import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile

import nbformat
from nbclient import NotebookClient
from playwright.sync_api import sync_playwright
import json

ROOT = Path(__file__).resolve().parents[1]


def serve(workspace):
    child = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "binder_studio.web",
            "--port",
            "0",
            "--workspace",
            str(workspace),
        ],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        text=True,
    )
    line = child.stdout.readline().strip()
    assert line.startswith("Open http://127.0.0.1:"), line
    return child, line.split()[-1]


def stop(child):
    child.kill()
    child.wait(timeout=5)
    child.stdout.close()


def main():
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        workspace = Path(tmp) / "state"
        options = (
            {"channel": "chrome"}
            if not os.environ.get("STUDIO_CHROMIUM")
            else {"executable_path": os.environ["STUDIO_CHROMIUM"]}
        )
        browser = pw.chromium.launch(**options)
        page = browser.new_page(viewport={"width": 1060, "height": 820})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        server, url = serve(workspace)
        try:
            page.goto(url)
            page.get_by_role("button", name="New campaign").click()
            page.get_by_label("Starting point", exact=True).select_option("mbp")
            page.get_by_text("off7 wild type", exact=True).wait_for()
            page.get_by_role("button", name="Save and choose target").click()
            page.get_by_text("More", exact=True).click()
            page.get_by_role("button", name="Reference history", exact=True).click()
            page.get_by_role("button", name="Import next source step").click()
            # Observe the committed reservation over the API before the worker's next tick.
            page.wait_for_function(
                """async () => {
              const ids=await (await fetch('/api/campaigns')).json();
              const s=await (await fetch('/api/campaigns/'+ids[0])).json();
              return s.stage === 'collect'; }""",
                polling=40,
            )
        finally:
            stop(server)
        server, url = serve(workspace)
        try:
            page.goto(url)
            page.get_by_text("More", exact=True).click()
            page.get_by_role("button", name="Reference history", exact=True).click()
            page.wait_for_function(
                "document.querySelectorAll('#results tbody tr').length === 1"
            )
            assert page.locator("#results tbody tr").count() == 1
            page.get_by_role("button", name="Back to campaign", exact=True).click()
            page.get_by_role("button", name=re.compile(r"^2 · Target\b")).click()
            page.locator("#targetEvidence").evaluate("el => el.open = true")
            page.get_by_text(
                "17 target residues contact the reference across 42 residue pairs.",
                exact=True,
            ).wait_for()
            page.get_by_role("button", name=re.compile(r"^3 · Design plan\b")).click()
            page.get_by_text("Manual preparation", exact=True).click()
            page.get_by_text(
                "Construct, hotspots and batch settings", exact=True
            ).click()
            page.get_by_role("button", name="Save design draft").click()
            page.get_by_text(
                "Prepared draft · 40 sequence slots", exact=True
            ).wait_for()
            with page.expect_download() as target_download:
                page.get_by_role(
                    "link", name="Download target-only coordinates"
                ).click()
            target_bytes = Path(target_download.value.path()).read_bytes()
            assert set(
                line[21:22]
                for line in target_bytes.splitlines()
                if line.startswith(b"ATOM")
            ) == {b"B"}
            first = page.request.get(url + "/api/campaigns").json()[0]
            evidence_before = page.request.get(url + "/api/campaigns/" + first).json()[
                "evidence"
            ]
            assert len(evidence_before["1svx-interface"]["patch"]) == 17
            page.get_by_role("button", name=re.compile(r"^2 · Target\b")).click()
            page.locator("#targetEvidence").evaluate("el => el.open = true")
            page.locator("#structure").screenshot(path=str(workspace / "structure.png"))
        finally:
            stop(server)

        # Exercise the notebook's documented manual switch in a disposable copy.
        book = nbformat.read(ROOT / "notebooks/manual.ipynb", as_version=4)
        cell = next(c for c in book.cells if "RUN_ONE_ROUND = False" in c.source)
        cell.source = cell.source.replace(
            "RUN_ONE_ROUND = False", "RUN_ONE_ROUND = True"
        )
        preparation_cell = next(
            c for c in book.cells if "PREPARE_DESIGN = False" in c.source
        )
        preparation_cell.source = preparation_cell.source.replace(
            "PREPARE_DESIGN = False", "PREPARE_DESIGN = True"
        )
        env = dict(os.environ, STUDIO_WORKSPACE=str(workspace))
        NotebookClient(
            book,
            timeout=30,
            kernel_name=os.environ.get("STUDIO_TEST_KERNEL", "python3"),
        ).execute(cwd=str(ROOT), env=env)
        nbformat.write(book, workspace / "manual.executed.ipynb")
        notebook_report = "".join(
            o.get("text", "")
            for c in book.cells
            if c.cell_type == "code"
            for o in c.outputs
        )
        assert (
            "Round limit reached." in notebook_report and "reused 1" in notebook_report
        ), notebook_report

        assert first in notebook_report
        assert evidence_before["1svx-interface"]["fingerprint"] in notebook_report
        assert "1614 ± 280 nM" in notebook_report
        server, url = serve(workspace)
        try:
            page.goto(url)
            page.get_by_text("More", exact=True).click()
            page.get_by_role("button", name="Reference history", exact=True).click()
            page.wait_for_function(
                "document.querySelectorAll('#results tbody tr').length === 2"
            )
            rows = page.locator("#results tbody tr")
            assert rows.count() == 2
            result = page.request.get(url + "/api/campaigns/" + first).json()
            assert result["reason"] == "Round limit reached."
            assert (
                result["evidence"]["1svx-interface"]
                == evidence_before["1svx-interface"]
            )
            assert (
                result["case_fingerprint"]
                and result["advice"]["kind"] == "Rule-based evidence review"
            )
            page.reload()
            assert page.request.get(url + "/api/campaigns/" + first).json() == result
            page.get_by_text("More", exact=True).click()
            page.get_by_role("button", name="Reference history", exact=True).click()
            with page.expect_download() as exported:
                page.get_by_role("button", name="Export reference record").click()
            assert json.loads(Path(exported.value.path()).read_text()) == result
            assert rows.nth(1).locator("td").last.inner_text() == "1"
            assert page.get_by_role("button", name="Run within limits").count() == 0
            page.set_viewport_size({"width": 390, "height": 840})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.get_by_text("More", exact=True).click()
            page.get_by_role("button", name="Build review", exact=True).click()
            page.get_by_text("No coding turn has been recorded", exact=False).wait_for()
            assert not errors, errors
        finally:
            stop(server)
            browser.close()
        print(
            "Browser reserve → process killed → resume → notebook follow-up → browser readback. Public case recovery checks passed. Two MBP evidence rounds, three reads, one reused; exact fingerprints and evidence survive notebook execution and browser replay. Mobile width checked."
        )


if __name__ == "__main__":
    main()
    from check_workflow import main as check_workflow

    check_workflow()
    from check_scientific_interfaces import main as check_scientific

    check_scientific()

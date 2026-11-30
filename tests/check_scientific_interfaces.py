"""Read identical full-stage results in browser → real notebook → restarted browser."""

import json
import os
from pathlib import Path
import tempfile
import shutil

import nbformat
from nbclient import NotebookClient
from playwright.sync_api import sync_playwright

from check_interfaces import ROOT, serve, stop
from serve_scientific_fixture import prepare
from test_matched_control import MatchedControlTests
from test_stage_cutoffs import StageCutoffTests
from binder_studio.live import LiveRuns
from binder_studio.folding import summary as fold_summary
from binder_studio.review_data import scientific_projection


def main():
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        workspace = Path(tmp)
        campaign, run = prepare(workspace)
        options = (
            {"executable_path": os.environ["STUDIO_CHROMIUM"]}
            if os.environ.get("STUDIO_CHROMIUM")
            else {"channel": "chrome"}
        )
        browser = pw.chromium.launch(**options)
        page = browser.new_page(viewport={"width": 1100, "height": 850})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        server, url = serve(workspace)
        try:
            page.goto(url)
            page.locator("#visibleCandidates .stage-matrix").wait_for()
            report = page.request.get(url + "/api/agents/" + campaign).json()[
                "stage_reports"
            ][run + ":1"]
            assert (
                page.locator("#visibleCandidates .stage-matrix")
                .inner_text()
                .count("Measured")
                >= 3
            )
            page.locator("#visibleCandidates .candidate-evidence > summary").click()
            page.locator('#visibleCandidates [data-protein-sample="3"]').click()
            page.locator("#proteinEvidence").get_by_text(
                "fixture data", exact=False
            ).wait_for()
            page.get_by_role("button", name="Close structure", exact=True).click()
            page.set_viewport_size({"width": 390, "height": 840})
            assert page.evaluate(
                "document.documentElement.scrollWidth <= innerWidth"
            ), page.evaluate(
                "[...document.querySelectorAll('body *')].filter(e => e.getBoundingClientRect().right > innerWidth && !e.closest('.table-scroll')).map(e => [e.tagName, e.id, e.className, e.getBoundingClientRect().right]).slice(0,20)"
            )
            assert not errors, errors
        finally:
            stop(server)
        book = nbformat.read(ROOT / "notebooks/manual.ipynb", as_version=4)
        NotebookClient(book, timeout=30, kernel_name=os.environ.get("STUDIO_TEST_KERNEL", "python3")).execute(
            cwd=str(ROOT), env=dict(os.environ, STUDIO_WORKSPACE=str(workspace))
        )
        outputs = "".join(
            o.get("text", "")
            for c in book.cells
            if c.cell_type == "code"
            for o in c.outputs
        )
        observed = next(
            json.loads(line.split("STAGE_RECORD ", 1)[1])
            for line in outputs.splitlines()
            if line.startswith("STAGE_RECORD ")
        )
        assert observed == report
        fixture = MatchedControlTests()
        fixture.setUp()
        try:
            matched = fixture.create()
            for _ in range(8):
                matched = fixture.step(matched["id"])
                if matched["status"] != "running":
                    break
            assert matched["status"] == "completed", matched["reason"]
            destination = LiveRuns(workspace)
            shutil.copytree(
                fixture.live.folder(matched["id"]), destination.folder(matched["id"])
            )
            matched.update(campaign_id=campaign, evidence_type="fixture data")
            for candidate in matched["candidates"]:
                candidate["folding"]["evidence_type"] = "fixture data"
                candidate["complex"]["evidence_type"] = "fixture data"
            destination.write(matched)
        finally:
            fixture.doCleanups()
        server, url = serve(workspace)
        try:
            page.goto(url)
            page.locator("#visibleCandidates .stage-matrix").wait_for()
            page.locator('button[data-step="discover"]').first.click()
            page.locator("#targetEvidence > summary").click()
            page.locator(".matched-control-samples").wait_for()
            assert page.locator(".matched-control-samples tbody tr").count() == 3
            assert (
                "Pending" not in page.locator(".matched-control-samples").inner_text()
            )
            browser_control = next(
                r
                for r in page.request.get(url + "/api/project").json()["runs"]
                if r["id"] == matched["id"]
            )
            page.locator('#controlPanel [data-protein-sample="3"]').click()
            page.locator("#proteinEvidence").get_by_text(
                "fixture data", exact=False
            ).wait_for()
            page.get_by_role("button", name="Close structure", exact=True).click()
            assert (
                page.request.get(url + "/api/agents/" + campaign).json()[
                    "stage_reports"
                ][run + ":1"]
                == report
            )
            assert not errors, errors
        finally:
            stop(server)
        cutoff_test = StageCutoffTests()
        try:
            cutoff_fixture = cutoff_test.fixture(True)
            rejected = cutoff_fixture.finish()
            shutil.copytree(
                cutoff_fixture.live.folder(rejected["id"]),
                destination.folder(rejected["id"]),
            )
            rejected["campaign_id"] = campaign
            destination.write(rejected)
        finally:
            cutoff_test.doCleanups()
        server, url = serve(workspace)
        try:
            page.goto(url)
            page.locator("#visibleCandidates .stage-matrix").wait_for()
            assert (
                "Skipped"
                in page.locator("#visibleCandidates .stage-matrix").inner_text()
            )
            assert (
                "Rejected"
                in page.locator("#visibleCandidates .stage-matrix").inner_text()
            )
            rejected_report = page.request.get(url + "/api/agents/" + campaign).json()[
                "stage_reports"
            ][rejected["id"] + ":1"]
            assert not errors, errors
        finally:
            stop(server)
            browser.close()
        book = nbformat.read(ROOT / "notebooks/manual.ipynb", as_version=4)
        NotebookClient(book, timeout=30, kernel_name=os.environ.get("STUDIO_TEST_KERNEL", "python3")).execute(
            cwd=str(ROOT), env=dict(os.environ, STUDIO_WORKSPACE=str(workspace))
        )
        stage_records = [
            json.loads(line.split("STAGE_RECORD ", 1)[1])
            for cell in book.cells
            if cell.cell_type == "code"
            for output in cell.outputs
            for line in output.get("text", "").splitlines()
            if line.startswith("STAGE_RECORD ")
        ]
        assert (
            next(r for r in stage_records if r["run_id"] == rejected["id"])
            == rejected_report
        )
        controls = [
            json.loads(line.split("MATCHED_CONTROL_RECORD ", 1)[1])
            for cell in book.cells
            if cell.cell_type == "code"
            for output in cell.outputs
            for line in output.get("text", "").splitlines()
            if line.startswith("MATCHED_CONTROL_RECORD ")
        ]
        c = browser_control["candidates"][0]
        assert controls == [
            dict(
                run_id=matched["id"],
                folding=fold_summary(c["folding"]),
                complex=scientific_projection(c["complex"]),
                reference_comparisons=c["reference_comparisons"],
            )
        ]
        print(
            "Full scientific fixture: all nine stages, all samples, exact browser/notebook/restart stage records; optional AF3 and fixture provenance preserved. No paid services."
        )


if __name__ == "__main__":
    main()

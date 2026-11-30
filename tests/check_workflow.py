"""Regression for the operator's saved-plan → discussion → execution handoff."""

import os
import re
from pathlib import Path
import subprocess
import sys
import uuid
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def main():
    env = dict(os.environ, PYTHONPATH=str(ROOT), STUDIO_TEST_PORT="0")
    server = subprocess.Popen(
        [sys.executable, "tests/serve_workflow_fixture.py"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert server.stdout.readline().startswith("FIXTURE_WORKSPACE=")
    url = server.stdout.readline().strip().split()[-1]
    try:
        with sync_playwright() as pw:
            options = (
                {"channel": "chrome"}
                if not os.environ.get("STUDIO_CHROMIUM")
                else {"executable_path": os.environ["STUDIO_CHROMIUM"]}
            )
            browser = pw.chromium.launch(**options)
            page = browser.new_page(viewport={"width": 1080, "height": 900})
            errors = []
            page.on(
                "pageerror",
                lambda e: (
                    errors.append(str(e)),
                    print("JS ERROR", str(e), flush=True),
                ),
            )
            page.on(
                "console",
                lambda m: (
                    print("BROWSER", m.type, m.text, flush=True)
                    if m.type == "error"
                    else None
                ),
            )
            page.on(
                "requestfailed",
                lambda r: print("FAILED REQUEST", r.url, r.failure, flush=True),
            )
            page.goto(url)
            page.get_by_text("More", exact=True).click()
            page.get_by_role("button", name="Settings", exact=True).click()
            page.get_by_role("heading", name="AI adviser", exact=True).wait_for()
            page.get_by_role(
                "heading", name="Prediction services", exact=True
            ).wait_for()
            page.get_by_role("heading", name="Campaign budget", exact=True).wait_for()
            assert "key configured" not in page.locator("#connectionView").inner_text()
            page.locator("#aiSettings").get_by_role(
                "button", name="Update", exact=True
            ).click()
            page.locator("#OPENAI_API_KEY").fill("fixture-ui-key")
            page.locator("#aiSettings").get_by_role(
                "button", name="Save key", exact=True
            ).click()
            page.locator("#OPENAI_API_KEY").wait_for(state="hidden")
            page.get_by_role("button", name="Back to campaign", exact=True).click()
            key = page.request.get(url + "/api/campaigns").json()[0]
            initial = page.request.post(
                url + "/api/agents/ask",
                data={
                    "campaign_id": key,
                    "request_id": uuid.uuid4().hex,
                    "mode": "adviser",
                    "message": "Fixture budget setup discussion",
                },
            ).json()
            assert page.request.post(
                url + "/api/agents/renew",
                data={
                    "campaign_id": key,
                    "seconds": 60,
                    "additional_calls": 2,
                    "max_agent_cost_usd": initial["reserved_usd"],
                },
            ).ok
            page.reload()
            page.get_by_role("button", name=re.compile(r"^5 · Results\b")).click()
            page.get_by_role(
                "button", name="Renew AI review permission", exact=True
            ).click()
            page.get_by_label("Campaign cap ($)", exact=True).fill("15")
            page.get_by_role("button", name="Close budget", exact=True).click()
            unchanged = page.request.get(url + "/api/agents/" + key).json()
            assert unchanged["review_limits"]["total_cap_usd"] == 10
            assert unchanged["model_requests"] == initial["model_requests"]
            page.get_by_role(
                "button", name="Renew AI review permission", exact=True
            ).click()
            page.get_by_label("Campaign cap ($)", exact=True).fill("15")
            page.get_by_role(
                "button", name="Approve and prepare design panel", exact=True
            ).click()
            page.locator("#overallActivity").get_by_text(
                "Agent", exact=False
            ).wait_for()
            page.get_by_role("button", name="Review panel", exact=True).wait_for()
            funded = page.request.get(url + "/api/agents/" + key).json()
            assert funded["review_limits"]["total_cap_usd"] == 15
            assert funded["model_requests"] == initial["model_requests"] + 2
            assert funded["compute_request_limit"] == initial["compute_request_limit"]
            assert len(funded["budget_history"]) == 1
            assert page.request.get(url + "/api/live/" + key).json() == []
            # Give the remaining disposable walkthrough its original-sized allowance.
            assert page.request.post(
                url + "/api/agents/renew",
                data={
                    "campaign_id": key,
                    "seconds": 300,
                    "additional_calls": 20,
                    "max_agent_cost_usd": 3,
                },
            ).ok
            page.get_by_role("button", name=re.compile(r"^2 · Target\b")).click()
            page.get_by_role("button", name="Prepare design plan", exact=True).click()
            page.get_by_role(
                "button", name="Continue to Design plan", exact=True
            ).wait_for()
            assert page.locator("#panel-discover").is_visible()
            assert not page.locator("#panel-review").is_visible()
            page.get_by_role(
                "button", name="Continue to Design plan", exact=True
            ).click()
            page.get_by_role("heading", name="Proposed experiment").wait_for()
            key = page.request.get(url + "/api/campaigns").json()[0]
            # Check the revised Run layout with a real saved fixture proposal.
            page.get_by_role("button", name=re.compile(r"^4 · Run\b")).click()
            page.get_by_role(
                "heading", name="Your design plan is ready", exact=True
            ).wait_for()
            assert page.locator(".workflow-content > #stageProgress").is_visible()
            assert page.locator("#workflowNav #stageProgress").count() == 0
            assert page.locator('#workflowNav > button[data-state="next"]').count() == 1
            assert page.locator(".workflow-heading").evaluate(
                "el => getComputedStyle(el).backgroundColor === 'rgba(0, 0, 0, 0)' && getComputedStyle(el).borderBottomWidth === '0px'"
            )
            assert page.locator("#innerLoop").evaluate(
                "el => getComputedStyle(el).display === 'flex'"
            )
            page.get_by_role("button", name="Review plan →", exact=True).wait_for()
            for width in (390, 320):
                page.set_viewport_size({"width": width, "height": 844})
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                ), page.evaluate("""() => ({
                    viewport: innerWidth,
                    document: document.documentElement.scrollWidth,
                    overflowing: [...document.querySelectorAll('body *')]
                        .filter(el => el.getBoundingClientRect().right > innerWidth)
                        .map(el => ({tag: el.tagName, id: el.id,
                            className: el.className,
                            right: el.getBoundingClientRect().right}))
                })""")
            page.set_viewport_size({"width": 1080, "height": 900})
            if os.environ.get("STUDIO_TEST_ARTIFACTS"):
                artifacts = Path(os.environ["STUDIO_TEST_ARTIFACTS"])
                artifacts.mkdir(parents=True, exist_ok=True)
                page.screenshot(
                    path=str(artifacts / "workflow-run-layout.png"), full_page=True
                )
            page.get_by_role("button", name="Review plan →", exact=True).click()
            page.get_by_role("button", name="Edit", exact=True).click()
            page.get_by_label("Seed", exact=True).fill("91")
            page.get_by_role("button", name="Save changes").click()
            page.locator("#planPreview").get_by_text("91", exact=True).wait_for()
            page.get_by_role("button", name="Save only").click()
            page.get_by_role("button", name="Saved", exact=True).wait_for()
            a = page.request.get(url + "/api/agents/" + key).json()
            proposal = a["messages"][-1]
            assert proposal["accepted"] and not proposal.get("run_id")
            assert page.request.get(url + "/api/live/" + key).json() == []
            page.reload()
            page.get_by_role("button", name=re.compile(r"^3 · Design plan\b")).click()
            page.get_by_role("button", name="Review and start", exact=True).wait_for()
            assert page.get_by_role(
                "button", name="Review and start", exact=True
            ).is_enabled()
            page.get_by_role("button", name=re.compile(r"^5 · Results\b")).click()
            page.get_by_role("button", name="Discuss", exact=True).click()
            page.get_by_label("Your question", exact=True).fill(
                "Explain the batch without changing the plan."
            )
            page.get_by_role("button", name="Send", exact=True).click()
            page.locator("#agentActivity").get_by_text(
                "Fixture discussion:", exact=False
            ).wait_for()
            page.get_by_role("button", name="Close discussion").click()
            page.get_by_role("button", name="Review panel", exact=True).click()
            before = page.request.get(url + "/api/agents/" + key).json()
            page.get_by_role("button", name="Review and start", exact=True).click()
            page.get_by_role("heading", name="Start one design round").wait_for()
            assert page.request.get(url + "/api/live/" + key).json() == []
            page.get_by_role(
                "button", name="Approve and start round", exact=True
            ).click()
            try:
                page.get_by_role("button", name="View results", exact=True).wait_for(
                    timeout=45000
                )
            except Exception:
                print("WORKFLOW FAILURE:", page.locator("body").inner_text()[-7000:])
                print(
                    "RUNS:",
                    [
                        (r["id"], r["status"], r["reason"])
                        for r in page.request.get(url + "/api/live/" + key).json()
                    ],
                )
                print("JS ERRORS:", errors)
                raise
            runs = page.request.get(url + "/api/live/" + key).json()
            assert len(runs) == 1 and runs[0]["settings"]["seed"] == 91
            assert runs[0]["remote_requests"] == 3
            after = page.request.get(url + "/api/agents/" + key).json()
            # Completion automatically runs the bounded proposal and audit.
            page.wait_for_function(
                """() => {const s=window.agentState;return s?.messages.at(-1)?.id===%s && ['completed','blocked'].includes(s.messages.at(-1).status)}"""
                % repr(runs[0]["auto_review_request_id"])
            )
            after = page.request.get(url + "/api/agents/" + key).json()
            assert after["model_requests"] == before["model_requests"] + 2, {
                "before_calls": before["model_requests"],
                "after_calls": after["model_requests"],
                "last_status": after["messages"][-1]["status"],
                "error": after["messages"][-1].get("error"),
                "steps": [
                    (x.get("kind"), x.get("status"))
                    for x in after["messages"][-1].get("steps", [])
                ],
            }
            assert after["messages"][-1]["status"] == "completed", after["messages"][
                -1
            ].get("error")
            duplicate = page.request.post(
                url + "/api/agents/execute",
                data={"campaign_id": key, "entry_id": proposal["id"]},
            )
            assert duplicate.ok
            assert page.request.get(url + "/api/live/" + key).json() == runs
            page.get_by_role("button", name="View results", exact=True).click()
            page.get_by_role("heading", name="Round 1 · Results ready").wait_for()
            page.get_by_role("button", name="Review panel", exact=True).wait_for()
            page.get_by_role("button", name="Discuss", exact=True).click()
            assert page.locator("#agentActivity").inner_text() == ""
            assert not page.locator("#decisionReason details").get_attribute("open")
            page.get_by_role("button", name="Close discussion", exact=True).click()
            assert page.locator("#panel-review > section").count() == 4
            assert page.locator("#roundSummary tbody tr").count() == 1
            assert page.locator("#visibleCandidates tbody tr").count() == 2
            assert not page.locator("#candidateDisclosure").get_attribute("open")
            page.locator("#candidateDisclosure > summary").click()
            assert page.locator("#visibleCandidates table").is_visible()
            assert (
                "2 Boltz predictions in this round"
                in page.locator("#visibleCandidates").inner_text()
            )
            assert (
                "Fold agreement: backbone RMSD ≤ 2 Å"
                in page.locator("#roundKey").inner_text()
            )
            page.locator("#candidateDisclosure > summary").click()
            before_preview = page.request.get(url + "/api/agents/" + key).json()
            page.get_by_role("button", name="Accept & run", exact=True).click()
            page.get_by_role("heading", name="Start one design round").wait_for()
            page.get_by_role("button", name="Close run approval", exact=True).click()
            assert page.request.get(url + "/api/agents/" + key).json() == before_preview
            assert page.request.get(url + "/api/live/" + key).json() == runs
            assert "latest" in page.locator("#roundSummary").inner_text()
            assert page.locator("#panel-review button.primary").count() == 1
            assert page.locator("#workflowNav").count() == 1
            page.get_by_role("button", name="Inspect Saved-file analysis").click()
            page.get_by_role("heading", name="Saved-file analysis").wait_for()
            page.get_by_role("button", name="Close evidence").click()
            page.get_by_label("Next action", exact=True).select_option("manual_af3")
            page.get_by_role("button", name="Prepare AF3 panel").wait_for()
            page.get_by_label("Next action", exact=True).select_option("prepare_wetlab")
            page.get_by_role("button", name="Not ready", exact=True).wait_for()
            assert page.request.get(url + "/api/live/" + key).json() == runs
            # A real failed HTTP request must not replace the saved design panel.
            cap = after["reserved_usd"]
            pause = page.request.post(
                url + "/api/agents/renew",
                data={
                    "campaign_id": key,
                    "seconds": 60,
                    "additional_calls": 2,
                    "max_agent_cost_usd": cap,
                },
            )
            assert pause.ok
            failed = page.request.post(
                url + "/api/agents/recommend",
                data={
                    "campaign_id": key,
                    "preferred": "manual_af3",
                    "request_id": uuid.uuid4().hex,
                },
            ).json()
            assert failed["messages"][-1]["status"] == "blocked"
            page.reload()
            page.get_by_role("button", name="Review panel", exact=True).wait_for()
            page.get_by_label("Next action", exact=True).select_option("manual_af3")
            page.get_by_role(
                "button", name="Renew AI review permission", exact=True
            ).wait_for()
            page.wait_for_function(
                "document.querySelector('#decisionType').value === 'manual_af3'"
            )
            page.get_by_label("Next action", exact=True).select_option("run_design")
            page.get_by_role("button", name="Review panel", exact=True).wait_for()
            assert (
                page.request.get(url + "/api/agents/" + key).json()["model_requests"]
                == after["model_requests"]
            )
            page.get_by_role("button", name=re.compile(r"^2 · Target\b")).click()
            assert not page.get_by_role(
                "button", name="Prepare design plan", exact=True
            ).is_enabled()
            assert page.locator("#panel-discover").is_visible()
            page.get_by_role("button", name=re.compile(r"^5 · Results\b")).click()
            assert not page.get_by_role(
                "button", name="Rename", exact=True
            ).is_visible()
            for label, view in [
                ("Settings", "connectionView"),
                ("Reference history", "referenceView"),
                ("Round history", "roundsView"),
                ("Project overview", "projectView"),
                ("Build review", "reviewView"),
                ("Loops", "loopsView"),
            ]:
                page.get_by_text("More", exact=True).click()
                page.get_by_role("button", name=label, exact=True).click()
                assert page.locator("#" + view).is_visible()
                assert not page.locator("#campaignView").is_visible()
            page.get_by_role("button", name="Rename", exact=True).click()
            page.locator("#campaignMenu").get_by_label("Loop name", exact=True).fill(
                "Renamed fixture"
            )
            page.get_by_role("button", name="Save name", exact=True).click()
            page.wait_for_function(
                "document.querySelector('#history').selectedOptions[0].textContent.includes('Renamed fixture')"
            )
            assert (
                page.locator("#history option").last.inner_text() == "＋ New campaign"
            )
            page.locator("#loopsList").get_by_role(
                "heading", name="Renamed fixture", exact=True
            ).wait_for()
            for width in (390, 320):
                page.set_viewport_size({"width": width, "height": 844})
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                ), width
            page.get_by_role("button", name="Open loop", exact=True).click()
            page.locator("#campaignView").wait_for(state="visible")
            assert page.request.get(url + "/api/live/" + key).json() == runs
            for width in (390, 320):
                page.set_viewport_size({"width": width, "height": 844})
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                ), width
            assert not errors, errors
            browser.close()
        print(
            "Fixture UI: edit → save → reload → discuss → preview → run → validated post-run decision; one child, exact settings, one automatic bounded review after execution, duplicate execution reused, 390/320px fit."
        )
    finally:
        server.terminate()
        server.wait(timeout=5)
        server.stdout.close()


if __name__ == "__main__":
    main()

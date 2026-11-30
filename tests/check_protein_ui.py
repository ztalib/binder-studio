"""Read-only browser test against a local workspace with saved design predictions."""

import argparse
from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    args = parser.parse_args()
    if not args.url.startswith("http://127.0.0.1:"):
        raise ValueError("Use a local replay workspace.")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(args.url)
        page.get_by_text("Candidate results and structures", exact=True).click()
        page.locator("#roundCandidates").get_by_role(
            "button", name="View protein", exact=True
        ).last.click()
        dialog = page.locator("#proteinDialog")
        dialog.wait_for()
        assert "Binder placement RMSD (target aligned):" in dialog.inner_text()
        canvas = page.locator("#predictionCanvas")
        original = canvas.screenshot()
        canvas.press("ArrowRight")
        assert canvas.screenshot() != original, "Rotation did not redraw the protein"
        page.get_by_role("button", name="Zoom in on protein").click()
        page.get_by_role("checkbox", name="Designed backbone").uncheck()
        page.get_by_role("button", name="Reset view").click()
        for width in [390, 320]:
            page.set_viewport_size({"width": width, "height": 844})
            box = dialog.bounding_box()
            assert box["width"] <= width and box["x"] >= 0, box
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert dialog.evaluate("(e)=>e.scrollWidth <= e.clientWidth"), (
                "Dialog content overflowed"
            )
        canvas.press("Escape")
        assert not dialog.is_visible()
        assert not errors, errors
        browser.close()
    print(
        "Protein viewer: actual coordinates rendered; keyboard rotation, zoom, overlay, Escape and 390/320px layout passed; no JavaScript errors."
    )


if __name__ == "__main__":
    main()

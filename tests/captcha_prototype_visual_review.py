"""Actual Chrome interaction/geometry evidence; fixed dummy challenge only."""
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "captcha-prototype-evidence"
MOCK = ROOT / "prototypes" / "captcha-waiting.html"


def exercise(browser, width, height):
    context = browser.new_context(viewport={"width": width, "height": height})
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.route("**/*", lambda route: route.continue_()
               if route.request.url.startswith(("file:", "about:")) or
               urlsplit(route.request.url).netloc == "cdn.tailwindcss.com" else route.abort())
    label = "desktop" if width > 768 else "mobile"
    def shot(name):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
        for selector in ("#balloon", "#solve-dialog"):
            elem = page.locator(selector)
            if elem.is_visible():
                bounds = elem.bounding_box()
                assert bounds["x"] >= -1 and bounds["x"] + bounds["width"] <= width + 1
        page.screenshot(path=str(OUT / (label + "-" + name + ".png")), full_page=True)

    try:
        page.goto(MOCK.as_uri(), wait_until="load")
        page.wait_for_function("getComputedStyle(document.querySelector('main')).maxWidth !== 'none'")
        expect(page.locator("#attention-count")).to_be_visible()
        expect(page.locator("#job-status")).to_contain_text("Waiting for verification")
        page.locator("#indicator").click()
        expect(page.locator("#waiting-balloon")).to_be_visible()
        shot("attention")
        page.get_by_role("button", name="Open verification", exact=True).click()
        expect(page.locator("#answer")).to_be_focused()
        shot("image")
        page.locator("#answer").fill("wrong")
        page.get_by_role("button", name="Verify and resume").click()
        expect(page.locator("#feedback")).to_contain_text("not accepted")
        page.locator("#answer").fill("DEMO")
        page.get_by_role("button", name="Verify and resume").click()
        expect(page.locator("#solve-dialog")).to_be_hidden()
        expect(page.locator("#job-status")).to_contain_text("resumed")
        expect(page.locator("#attention-count")).to_be_hidden()
        page.locator("#indicator").click()
        expect(page.locator("#ordinary-balloon")).to_be_visible()
        page.locator("#indicator").click()
        page.locator("#scenario").select_option("interactive")
        page.locator("#notification").click()
        expect(page.locator("#interactive-form")).to_be_visible()
        shot("interactive")
        with page.expect_popup() as popup_info:
            page.locator("#open-interactive").click()
        popup = popup_info.value
        popup.get_by_role("button", name="Complete example verification").click()
        expect(page.locator("#job-status")).to_contain_text("resumed")
        page.locator("#scenario").select_option("expired")
        expect(page.locator("#row-solve")).to_be_hidden()
        expect(page.locator("#job-status")).to_have_text("Verification expired")
        page.locator("#scenario").select_option("image")
        page.locator("#theme").click()
        page.locator("#dir").click()
        page.locator("#notification").click()
        shot("dark-rtl")
        page.keyboard.press("Escape")
        expect(page.locator("#solve-dialog")).to_be_hidden()
        expect(page.locator("#job-status")).to_contain_text("Waiting for verification")
        expect(page.get_by_text("Downloading · 64%")).to_be_visible()
        assert not errors, errors
        print(f"Captcha waiting prototype {width}x{height}: attention balloon, notification entry, image retry, popup resume, expiry, RTL and ordinary download PASS")
    finally:
        context.close()


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
        try:
            for width, height in ((1360, 900), (390, 844)):
                exercise(browser, width, height)
        finally:
            browser.close()

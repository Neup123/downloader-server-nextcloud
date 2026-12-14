"""Actual Chrome review of the dummy-only verification settings UI; no provider calls."""
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "captcha-settings-prototype-evidence"
MOCK = ROOT / "prototypes" / "captcha-solver-settings.html"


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
        for selector in ("#role", "#demo-key", "#disconnect", "#theme", "#dir", "#paid-setup summary"):
            element = page.locator(selector)
            if element.is_visible():
                bounds = element.bounding_box()
                assert bounds["height"] >= 44 and bounds["x"] >= -1
                assert bounds["x"] + bounds["width"] <= width + 1
        page.screenshot(path=str(OUT / (label + "-" + name + ".png")), full_page=True)

    def connect():
        page.locator("#demo-key").fill("DEMO-KEY")
        page.locator("#demo-key").press("Enter")
        expect(page.locator("#connected")).to_be_visible()
        expect(page.locator("#demo-key")).to_have_value("")
        expect(page.locator("#disconnect")).to_be_focused()

    try:
        page.goto(MOCK.as_uri(), wait_until="load")
        page.wait_for_function("getComputedStyle(document.querySelector('main')).maxWidth !== 'none'")
        free = page.locator("#free-verification")
        paid = page.locator("#paid-verification")
        expect(free.locator("legend")).to_have_text("Free · Built-in verification")
        expect(paid.locator("legend")).to_have_text("Optional · Paid service")
        expect(free).to_contain_text("No paid service is required.")
        expect(free.locator("input,button,#provider-link")).to_have_count(0)
        expect(paid.locator("#demo-key")).to_be_hidden()
        assert free.bounding_box()["y"] + free.bounding_box()["height"] + 8 <= paid.bounding_box()["y"]
        assert page.evaluate("document.querySelector('#free-verification').parentElement === document.querySelector('#paid-verification').parentElement")
        expect(page.locator("#provider-link")).to_have_attribute("href", "https://2captcha.com/enterpage")
        expect(page.locator("#provider-link")).to_have_attribute("target", "_blank")
        expect(page.locator("#credential-guide")).to_be_hidden()
        expect(page.get_by_text("per solved challenge", exact=False)).to_be_visible()
        expect(page.get_by_text("Manual verification remains available.", exact=False)).to_be_visible()
        expect(page.locator("#admin-explanation")).to_be_hidden()
        expect(page.locator("#connected")).to_be_hidden()
        shot("personal-collapsed")
        page.locator("#paid-setup summary").press("Enter")
        expect(paid.locator("#demo-key")).to_be_visible()
        expect(page.locator("#credential-guide")).to_contain_text("API key")
        expect(page.get_by_text("Saving a key does not verify a provider connection.")).to_be_visible()
        shot("personal-empty")
        page.locator("#demo-key").fill("invalid-example")
        page.locator("#demo-key").press("Enter")
        expect(page.locator("#feedback")).to_contain_text("Nothing was saved")
        expect(page.locator("#demo-key")).to_have_value("")
        connect()
        expect(page.locator("#masked")).to_have_text("••••••••")
        expect(page.locator("#paid-status")).to_have_text("Manage saved example key")
        expect(page.locator("#connected")).to_contain_text("Key saved (example)")
        shot("personal-connected")
        page.locator("#paid-setup summary").click()
        expect(page.locator("#connected")).to_be_hidden()
        expect(page.locator("#paid-status")).to_have_text("Manage saved example key")
        page.locator("#paid-setup summary").click()
        expect(page.locator("#connected")).to_be_visible()
        page.locator("#role").select_option("admin")
        expect(page.locator("#admin-explanation")).to_be_visible()
        expect(page.locator("#connected")).to_be_hidden()
        shot("admin-empty")
        connect()
        shot("admin-connected")
        page.locator("#role").select_option("personal")
        expect(page.locator("#connected")).to_be_visible()
        page.locator("#disconnect").click()
        expect(page.locator("#connected")).to_be_hidden()
        expect(page.locator("#demo-key")).to_be_focused()
        expect(page.locator("#paid-status")).to_have_text("Set up example key")
        expect(page.locator("#admin-explanation")).to_be_hidden()
        page.locator("#role").select_option("admin")
        expect(page.locator("#connected")).to_be_visible()
        page.locator("#theme").click()
        page.locator("#dir").click()
        shot("admin-dark-rtl")
        page.locator("#disconnect").click()
        expect(page.locator("#connected")).to_be_hidden()
        page.locator("#role").select_option("personal")
        expect(page.locator("#connected")).to_be_hidden()
        expect(page.locator("#admin-explanation")).to_be_hidden()
        shot("personal-dark-rtl")
        assert not errors, errors
        print(f"Verification settings prototype {width}x{height}: role scope, collapsed paid setup, stored-not-verified key, masking, removal, keyboard, dark/RTL PASS")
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

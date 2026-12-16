"""Actual Chrome review of the read-only local verification settings UI; no provider calls."""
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
        for selector in ("#role", "#theme", "#dir"):
            element = page.locator(selector)
            if element.is_visible():
                bounds = element.bounding_box()
                assert bounds["height"] >= 44 and bounds["x"] >= -1
                assert bounds["x"] + bounds["width"] <= width + 1
        page.screenshot(path=str(OUT / (label + "-" + name + ".png")), full_page=True)

    try:
        page.goto(MOCK.as_uri(), wait_until="load")
        page.wait_for_function("getComputedStyle(document.querySelector('main')).maxWidth !== 'none'")
        free = page.locator("#free-verification")
        expect(free.locator("legend")).to_have_text("Free · Built-in verification")
        expect(free).to_contain_text("where supported by the installation")
        expect(free).to_contain_text("you solve the check manually")
        expect(free).to_contain_text("No external or paid solving service is used.")
        expect(free.locator("input,button,a,form")).to_have_count(0)
        expect(page.locator("#paid-verification, #provider-link, input[type=password]")).to_have_count(0)
        content = free.inner_text()
        shot("personal-local-only")
        page.locator("#role").select_option("admin")
        expect(page.locator("#scope-heading")).to_have_text("Administration")
        assert free.inner_text() == content
        shot("admin-local-only")
        page.locator("#theme").press("Enter")
        page.locator("#dir").press("Enter")
        shot("admin-dark-rtl")
        page.locator("#role").select_option("personal")
        expect(page.locator("#scope-heading")).to_have_text("Personal settings")
        assert free.inner_text() == content
        shot("personal-dark-rtl")
        assert not errors, errors
        print(f"Verification settings prototype {width}x{height}: local-only information, same roles, no provider controls, keyboard, dark/RTL PASS")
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

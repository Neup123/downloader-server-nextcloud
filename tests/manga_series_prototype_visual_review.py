"""Chrome design review only: fixed synthetic chapters, no download API."""
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "manga-prototype-evidence"
MOCK = ROOT / "prototypes" / "manga-series-picker.html"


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
        for selector in ("main", "#download"):
            if page.locator(selector).is_visible():
                bounds = page.locator(selector).bounding_box()
                assert bounds["x"] >= -1 and bounds["x"] + bounds["width"] <= width + 1
                assert bounds["y"] + bounds["height"] <= height + 1
        page.screenshot(path=str(OUT / (label + "-" + name + ".png")), full_page=True)

    try:
        page.goto(MOCK.as_uri(), wait_until="load")
        page.wait_for_function("getComputedStyle(document.querySelector('header')).maxWidth !== 'none'")
        download = page.get_by_role("button", name="Download", exact=True)
        expect(download).to_be_disabled()
        expect(page.locator("#grid input:checked")).to_have_count(0)
        expect(page.locator("#grid input")).to_have_count(6)
        shot("empty-selection")
        first = page.get_by_role("checkbox", name="Chapter 12 English")
        second = page.get_by_role("checkbox", name="Chapter 11 French")
        first.focus()
        page.keyboard.press("Space")
        expect(first).to_be_checked()
        second.check()
        expect(page.locator("#summary")).to_have_text("2 chapters · 9 pages · size unknown")
        expect(download).to_be_enabled()
        page.locator("#advanced summary").click()
        expect(page.locator("#pack")).to_be_checked()
        page.locator("#chapter").select_option("12")
        page.get_by_role("checkbox", name="Page 2", exact=True).uncheck()
        expect(page.locator("#summary")).to_have_text("2 chapters · 8 pages · size unknown")
        page.locator("#chapter").select_option("11")
        expect(page.get_by_role("checkbox", name="Page 2", exact=True)).to_be_checked()
        page.locator("#chapter").select_option("12")
        expect(page.get_by_role("checkbox", name="Page 2", exact=True)).not_to_be_checked()
        page.locator("#filter").select_option("French")
        expect(second).to_be_visible()
        expect(first).to_have_count(0)
        expect(page.locator("#summary")).to_have_text("2 chapters · 8 pages · size unknown")
        page.locator("#filter").select_option("")
        expect(first).to_be_checked()
        page.locator("#chapter").select_option("12")
        for box in page.locator("#pages input").all():
            box.uncheck()
        expect(download).to_be_disabled()
        page.get_by_role("checkbox", name="Page 1", exact=True).check()
        expect(download).to_be_enabled()
        page.locator("#pack").uncheck()
        shot("partial-pages")
        download.click()
        expect(page.locator("#status")).to_contain_text("Nothing downloaded")
        page.locator("#advanced summary").click()
        page.locator("#grid").evaluate("(el) => { el.scrollTop=el.scrollHeight; }")
        page.wait_for_function("document.querySelectorAll('#grid input').length > 6")
        page.locator("#theme").click()
        page.locator("#dir").click()
        shot("dark-rtl")
        page.locator("#source").fill("https://example.test/not-supported")
        expect(download).to_be_hidden()
        page.locator("#source").fill("https://mangadex.org/title/01234567-89ab-cdef-0123-456789abcdef")
        expect(download).to_be_disabled()
        expect(page.locator("#grid input:checked")).to_have_count(0)
        assert not errors, errors
        print(f"Manga prototype {width}x{height}: selected chapters, partial-page persistence, filter isolation, batch scroll, reset, RTL PASS")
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

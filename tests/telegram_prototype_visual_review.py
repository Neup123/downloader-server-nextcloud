"""Actual Chrome interaction and geometry review of the dummy-only Telegram mock."""
import json
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
MOCK = ROOT / "prototypes" / "telegram-connection.html"
OUT = ROOT / "telegram-prototype-evidence"
RESULTS = []


def screenshot(page, name, width):
    dimensions = page.evaluate("""() => ({
        width: innerWidth,
        scroll: document.documentElement.scrollWidth,
        mainWidth: document.querySelector('main').getBoundingClientRect().width,
        mainMax: getComputedStyle(document.querySelector('main')).maxWidth,
        direction: document.documentElement.dir,
        theme: document.documentElement.dataset.theme || 'light',
        controls: [...document.querySelectorAll('button,input,select')]
          .filter(e=>e.getBoundingClientRect().width>0)
          .map(e=>{const r=e.getBoundingClientRect();return {id:e.id||e.textContent.trim(),left:r.left,right:r.right,height:r.height};})
    })""")
    assert dimensions["width"] == width and dimensions["scroll"] <= width + 1
    assert dimensions["mainMax"] != "none" and dimensions["mainWidth"] <= 900
    for control in dimensions["controls"]:
        assert control["left"] >= -1 and control["right"] <= width + 1, control
    RESULTS.append({"case": name, "geometry": dimensions})
    page.screenshot(path=str(OUT / (name + ".png")), full_page=True, animations="disabled")


def exercise(browser, width, height):
    context = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
    page = context.new_page()
    errors, blocked, cdn = [], [], []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def is_cdn(url):
        parts = urlsplit(url)
        return parts.scheme == "https" and parts.netloc == "cdn.tailwindcss.com"

    def route(request):
        url = request.request.url
        if url.startswith("file:") or is_cdn(url):
            request.continue_()
        else:
            blocked.append(urlsplit(url).netloc)
            request.abort()

    page.route("**/*", route)
    page.on("response", lambda r: cdn.append(r.status) if is_cdn(r.url) else None)
    label = "desktop" if width >= 768 else "mobile"
    try:
        page.goto(MOCK.as_uri(), wait_until="load", timeout=60000)
        page.wait_for_function("getComputedStyle(document.querySelector('main')).maxWidth !== 'none'")
        assert any(200 <= code < 400 for code in cdn), "Actual Tailwind CDN not loaded"
        expect(page.locator("#subtitle")).to_contain_text("Optional for other downloads")
        expect(page.locator("#telegram-portal")).to_have_attribute("href", "https://my.telegram.org/")
        expect(page.locator("#telegram-portal")).to_have_attribute("target", "_blank")
        expect(page.locator("#credential-guide")).to_contain_text("API ID and API hash")
        expect(page.locator("#credential-guide")).to_be_visible()
        # The download simulation is review-only and not part of settings.
        expect(page.locator("#review-tools")).not_to_have_attribute("open", "")
        expect(page.locator("#link-kind")).to_be_hidden()
        assert page.evaluate("!document.querySelector('main').contains(document.querySelector('#review-tools'))")
        screenshot(page, label + "-personal-empty", width)
        page.locator("#review-tools summary").click()
        expect(page.locator("#link-kind")).to_be_visible()
        expect(page.locator("#hint")).to_contain_text("need a connected account")
        expect(page.locator("#hint a")).to_have_attribute("href", "#connection")
        expect(page.locator("#download")).to_be_hidden()
        page.locator("#link-kind").select_option("ordinary")
        expect(page.locator("#hint")).to_have_text("Ready to download the example.")
        expect(page.locator("#download")).to_be_visible()
        page.locator("#link-kind").select_option("public")
        page.get_by_role("button", name="Request login code").click()
        expect(page.locator("#code")).to_be_focused()
        page.locator("#code").fill("11111")
        page.get_by_role("button", name="Verify code").click()
        expect(page.locator("#feedback")).to_contain_text("not accepted")
        page.get_by_role("button", name="Request login code").click()
        expect(page.locator("#code")).to_be_visible()
        page.locator("#code").fill("00000")
        screenshot(page, label + "-code", width)
        page.get_by_role("button", name="Verify code").click()
        expect(page.locator("#password-step")).to_be_visible()
        screenshot(page, label + "-two-step", width)
        page.get_by_role("button", name="Connect account").click()
        expect(page.locator("#connected")).to_be_visible()
        expect(page.locator("#download")).to_be_visible()
        page.get_by_role("button", name="Disconnect account").click()
        page.get_by_role("button", name="Keep connection").click()
        expect(page.locator("#connected")).to_be_visible()
        page.get_by_role("button", name="Disconnect account").click()
        page.locator("#confirm-remove").click()
        expect(page.locator("#download")).to_be_hidden()
        page.locator("#role").select_option("admin")
        expect(page.locator("#admin-warning")).to_be_visible()
        expect(page.locator("#heading")).to_have_text("Provide Telegram for all users")
        screenshot(page, label + "-admin-empty", width)
        page.locator("#require-2fa").uncheck()
        page.get_by_role("button", name="Request login code").click()
        expect(page.locator("#code")).to_be_visible()
        page.locator("#code").fill("00000")
        page.get_by_role("button", name="Verify code").click()
        expect(page.locator("#connected")).to_be_visible()
        page.locator("#role").select_option("user")
        expect(page.locator("#admin-warning")).to_be_hidden()
        expect(page.locator("#credentials")).to_be_visible()
        expect(page.locator("#hint")).to_have_text("Ready to download the example.")
        expect(page.locator("#download")).to_be_visible()
        page.locator("#link-kind").select_option("private")
        expect(page.locator("#hint")).to_contain_text("need your own connection")
        expect(page.locator("#download")).to_be_hidden()
        page.locator("#theme").click()
        page.locator("#direction").click()
        screenshot(page, label + "-private-dark-rtl", width)
        page.locator("#role").select_option("admin")
        page.get_by_role("button", name="Disconnect account").click()
        page.locator("#confirm-remove").click()
        page.locator("#role").select_option("user")
        page.locator("#link-kind").select_option("public")
        expect(page.locator("#download")).to_be_hidden()
        page.reload(wait_until="load")
        expect(page.locator("#feedback")).to_have_text("Not connected")
        expect(page.locator("#link-kind")).to_be_hidden()
        assert not errors, errors
        assert not blocked, blocked
        print(f"Telegram prototype {width}x{height}: mock code/2FA, error recovery, role isolation, silent public coverage, private boundary, disconnect and RTL PASS")
    finally:
        context.close()


def main():
    OUT.mkdir(exist_ok=True)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
            try:
                for width, height in ((1360, 900), (390, 844)):
                    exercise(browser, width, height)
            finally:
                browser.close()
    finally:
        (OUT / "geometry.json").write_text(json.dumps(RESULTS, indent=2))
    print("Mock visual and interaction evidence only; owner review remains required.")


if __name__ == "__main__":
    main()

"""Visual and functional review of the exact standalone entitlement mock.

No Nextcloud deployment, authentication, API, persistent data or approval.
Requires the actual prototype Tailwind CDN script to load; not a CSS substitute.
Screenshots are retained for human review, never interpreted as owner approval.
"""
import json
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
MOCK = ROOT / "prototypes" / "nextcloud-admin-entitlements.html"
OUT = ROOT / "prototype-visual-evidence"
CDN = "https://cdn.tailwindcss.com"


def is_cdn(url):
    p = urlsplit(url)
    return p.scheme == "https" and p.netloc == "cdn.tailwindcss.com"
RESULTS = []


def screenshot(page, name):
    page.screenshot(path=str(OUT / (name + ".png")), full_page=True, animations="disabled")


def geometry(page, name, width, direction, dark):
    data = page.evaluate("""() => {
        const rect = el => {
            const r = el.getBoundingClientRect();
            return {left:r.left,right:r.right,width:r.width,height:r.height,top:r.top};
        };
        const box = document.querySelector('main');
        const grid = document.querySelector('.md\\\\:grid-cols-2');
        const targets = [...document.querySelectorAll('button:not([disabled]), #search, .choice')];
        return {
            viewport:innerWidth, scrollWidth:document.documentElement.scrollWidth,
            main:rect(box), grid:getComputedStyle(grid).gridTemplateColumns,
            display:getComputedStyle(grid).display,
            direction:getComputedStyle(document.documentElement).direction,
            lang:document.documentElement.lang,
            directionToggle:document.querySelector("#language").textContent,
            filterButtons:[...document.querySelectorAll("#filter button")].map(b=>({pressed:b.getAttribute("aria-pressed"),background:getComputedStyle(b).backgroundColor,border:getComputedStyle(b).borderColor,weight:getComputedStyle(b).fontWeight,shadow:getComputedStyle(b).boxShadow})),
            theme:document.documentElement.dataset.theme || 'light',
            bodyBackground:getComputedStyle(document.body).backgroundColor,
            bodyColor:getComputedStyle(document.body).color,
            targets:targets.filter(e => e.getBoundingClientRect().width > 0).map(e => ({
                label:e.getAttribute('aria-label') || e.id || e.textContent.trim(),
                ...rect(e)
            })),
            search:rect(document.querySelector('#search')),
            fieldset:rect(document.querySelector('fieldset.max-w-3xl')),
            noticeBorderStart:getComputedStyle(document.querySelector('.notice')).borderInlineStartWidth
        };
    }""")
    assert data["viewport"] == width
    assert data["display"] == "grid", "Tailwind utilities not applied"
    assert len(data["grid"].split()) == (2 if width >= 768 else 1), data
    assert data["main"]["width"] <= 1025, data["main"]
    assert data["direction"] == direction and data["theme"] == ("dark" if dark else "light")
    assert data["noticeBorderStart"] == "4px"
    assert data["lang"] == "en" and data["directionToggle"] == direction.upper()
    active = [b for b in data["filterButtons"] if b["pressed"] == "true"]
    inactive = [b for b in data["filterButtons"] if b["pressed"] == "false"]
    assert len(active) == 1 and len(inactive) == 2
    for other in inactive:
        assert active[0]["shadow"] != other["shadow"] and active[0]["weight"] != other["weight"], "Active category has no non-color distinction"
    # Record real measured defects without pretending the prototype passed them.
    findings = []
    if data["scrollWidth"] > width + 1:
        findings.append("horizontal page overflow")
    if data["search"]["left"] < data["fieldset"]["left"] - 1 or data["search"]["right"] > data["fieldset"]["right"] + 1:
        findings.append("search extends beyond fieldset")
    for item in data["targets"]:
        if item["left"] < -1 or item["right"] > width + 1:
            findings.append("control outside viewport: " + item["label"])
    small = [item["label"] for item in data["targets"] if item["height"] < 24 or item["width"] < 24]
    if small:
        findings.append("target smaller than 24 CSS px: " + ", ".join(small))
    RESULTS.append({"case":name, "geometry":data, "findings":findings})
    screenshot(page, name)
    print("Prototype visual case", name, "findings:", json.dumps(findings), flush=True)


def exercise(browser, width, height):
    context = browser.new_context(viewport={"width":width,"height":height}, device_scale_factor=1)
    page = context.new_page()
    errors, blocked, cdn_responses = [], [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    def restrict(route):
        url = route.request.url
        if url.startswith("file:") or is_cdn(url):
            route.continue_()
        else:
            blocked.append(url.split(":", 1)[0])
            route.abort()
    page.route("**/*", restrict)
    page.on("response", lambda r: cdn_responses.append(r.status)
            if is_cdn(r.url) else None)
    page.on("requestfailed", lambda req: print("CDN request failure:", req.failure, flush=True)
            if is_cdn(req.url) else None)
    try:
        page.goto(MOCK.as_uri(), wait_until="load", timeout=60000)
        print("CDN response status:", cdn_responses, "blocked requests:", blocked, flush=True)
        page.wait_for_function("""() => {
            const main = document.querySelector('main');
            return getComputedStyle(main).maxWidth !== 'none' &&
                   getComputedStyle(document.querySelector('.md\\\\:grid-cols-2')).display === 'grid';
        }""", timeout=20000)
        assert any(200 <= code < 400 for code in cdn_responses), "Actual CDN load not proven"
        label = "desktop" if width >= 768 else "mobile"
        geometry(page, label + "-light-ltr", width, "ltr", False)
        search = page.locator("#search")
        expect(page.locator("#save")).to_be_disabled()
        search.fill("David")
        choice = page.get_by_role("checkbox", name="Grant access to David Sample")
        expect(choice).to_have_count(1)
        choice.focus()
        page.keyboard.press("Space")
        expect(choice).to_be_checked()
        expect(choice).to_be_focused()
        expect(page.locator("#state")).to_have_text("Unsaved changes")
        expect(page.locator("#selected-users")).to_contain_text("David Sample")
        page.locator("[data-filter=groups]").click()
        expect(page.locator("[data-filter=groups]")).to_have_attribute("aria-pressed", "true")
        expect(page.locator("[data-filter=all]")).to_have_attribute("aria-pressed", "false")
        search.fill("Operations")
        page.get_by_role("checkbox", name="Grant access to Operations").check()
        expect(page.locator("#selected-groups")).to_contain_text("Operations")
        geometry(page, label + "-pending", width, "ltr", False)
        page.get_by_role("button", name="Remove David Sample").click()
        expect(search).to_be_focused()
        expect(page.locator("#selected-users")).not_to_contain_text("David Sample")
        page.locator("#discard").click()
        expect(page.locator("#selected-groups")).not_to_contain_text("Operations")
        expect(page.locator("#save")).to_be_disabled()
        page.get_by_role("checkbox", name="Grant access to Operations").check()
        page.locator("#save").click()
        expect(page.locator("#state")).to_have_text("Saved in demo only")
        expect(page.locator("#save")).to_be_disabled()
        search.fill("no-match-xyz")
        expect(page.locator("#search-state")).to_contain_text("No matches")
        screenshot(page, label + "-no-results")
        search.fill("")
        page.locator("[data-filter=all]").click()
        page.locator("#theme").click()
        geometry(page, label + "-dark-ltr", width, "ltr", True)
        page.locator("#language").click()
        expect(page.locator("#language")).to_have_attribute("aria-pressed", "true")
        geometry(page, label + "-dark-rtl", width, "rtl", True)
        page.locator("#theme").click()
        geometry(page, label + "-light-rtl", width, "rtl", False)
        page.reload(wait_until="load")
        expect(page.locator("#selected-groups")).not_to_contain_text("Operations")
        expect(page.locator("#state")).to_have_text("No changes")
        assert not errors, "Browser JS errors: " + repr(errors)
        assert not blocked, "Unexpected external requests: " + repr(blocked)
        print(f"Prototype {width}x{height}: functional interactions, fresh reset and CDN styling PASS", flush=True)
    finally:
        context.close()


def main():
    OUT.mkdir(exist_ok=True)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
            try:
                for width, height in ((1360,900),(390,844)):
                    exercise(browser,width,height)
            finally:
                browser.close()
    finally:
        (OUT / "geometry.json").write_text(json.dumps(RESULTS, indent=2), encoding="utf-8")
    print("Prototype review: 2 viewport interaction runs, 10 measured visual states; owner review remains required", flush=True)


if __name__ == "__main__":
    main()

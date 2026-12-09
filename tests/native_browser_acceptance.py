"""Real Chromium acceptance against disposable Nextcloud 35 + installed native PHP bridge.

Runs after the AppAPI signed gateway fixture has provisioned/entitled Alice and
completed one download. The Core is a deterministic mock; no live remote media
or production Nextcloud is contacted. Failures retain redacted page screenshots.
"""
from __future__ import annotations

import os
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

BASE = os.environ.get("BROWSER_ACCEPTANCE_BASE", "http://127.0.0.1:8099").rstrip("/")
ARTIFACTS = Path(os.environ.get("BROWSER_ACCEPTANCE_ARTIFACTS", "browser-evidence"))
ARTIFACTS.mkdir(parents=True, exist_ok=True)


def capture(page, name: str) -> None:
    page.screenshot(path=str(ARTIFACTS / name), full_page=True, animations="disabled")


def in_viewport(page, selector: str) -> None:
    box = page.locator(selector).first.bounding_box()
    assert box is not None, f"{selector} has no rendered bounding box"
    size = page.viewport_size
    assert size
    assert box["width"] > 10 and box["height"] > 10, (selector, box)
    assert box["x"] >= -1 and box["y"] >= -1, (selector, box)
    assert box["x"] + box["width"] <= size["width"] + 1, (selector, box, size)


def login(page) -> None:
    page.goto(BASE + "/login", wait_until="domcontentloaded")
    page.locator("input#user, input[name='user']").first.fill("alice")
    page.locator("input#password, input[name='password']").first.fill(
        os.environ["NEXTCLOUD_APP_PASSWORD"]
    )
    page.locator("button[type='submit'], input[type='submit']").first.click()
    page.wait_for_url(lambda url: "/login" not in url, timeout=45_000)
    assert "login" not in page.url, "Browser did not authenticate into disposable Nextcloud"
    # The disposable Docker default has no pretty-URL rewrite rules. Use the
    # server's normal index.php router for Files, settings and custom apps.
    page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
    assert "/login" not in page.url, "Browser session did not survive the first page navigation"
    dismiss_initial_welcome(page)



def dismiss_initial_welcome(page) -> None:
    """Nextcloud shows a first-login introduction once per disposable user."""
    welcome = page.get_by_text("A collaboration platform that puts you in control", exact=True)
    if not welcome.count() or not welcome.is_visible():
        return
    selectors = (
        "button[aria-label='Close']",
        "button[title='Close']",
        ".modal-container button.close",
        ".modal-container .modal__close",
    )
    for selector in selectors:
        item = page.locator(selector)
        if item.count() and item.first.is_visible():
            item.first.click()
            break
    if welcome.is_visible():
        page.keyboard.press("Escape")
    assert not welcome.is_visible(), "First-login welcome dialog blocks native UI click testing"


def check_library(page) -> None:
    response = page.goto(BASE + "/index.php/apps/downloader_bridge/library", wait_until="domcontentloaded")
    assert response and response.status < 400, f"Native Library HTTP {response.status if response else 'no response'}"
    root = page.locator("#downloader-library-app")
    expect(root).to_be_visible(timeout=25_000)
    # Real signed ExApp API and delivery fixture already verified a terminal job.
    expect(root.locator(".library-controls")).to_be_visible(timeout=25_000)
    expect(root.locator(".library-list")).to_be_visible()
    expect(root.get_by_role("link", name="My settings")).to_be_visible()
    in_viewport(page, "#downloader-library-app h1")
    capture(page, "01-library-desktop.png")
    name = root.locator(".library-controls input")
    if name.count():
        name.first.focus()
        assert name.first.evaluate("(el) => document.activeElement === el")
        name.first.fill("fixture")
        name.first.fill("")
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement !== document.body")


def check_cookie_failure_remedy(page) -> None:
    """Synthetic typed failure renders a link to the real signed settings page."""
    import re
    job = {"id": "fixture-cookie-remedy", "url": "https://example.test/video.m3u8",
           "status": "failed", "engine": "n-m3u8dl-re", "output_files": [],
           "failure_reason": "cookie_auth_required", "error": "Check your cookie settings."}
    pattern = re.compile(r"/user/api/library\?")
    def fixture(route):
        assert route.request.method == "GET"
        route.fulfill(json={"jobs": [job], "next_offset": None})
    page.route(pattern, fixture)
    try:
        page.goto(BASE + "/index.php/apps/downloader_bridge/library", wait_until="domcontentloaded")
        row = page.locator('#downloader-library-app .library-row[data-job-id="fixture-cookie-remedy"]')
        expect(row).to_be_visible(timeout=25_000)
        row.locator('.library-title').click()
        dialog = page.locator('dialog.downloader-library-modal')
        link = dialog.get_by_role('link', name='Site cookies')
        expect(link).to_have_attribute('href', re.compile(r'/settings/user/downloader\?cookie_site=example\.test#downloader-site-cookies$'))
        link.click()
        vault = page.locator('#downloader-settings-app #downloader-site-cookies')
        expect(vault).to_be_visible(timeout=30_000)
        assert page.locator('details.downloader-advanced').evaluate('(node) => node.open')
        expect(vault.get_by_placeholder('example.com')).to_have_value('example.test')
        print('Real Chromium: typed cookie failure links to open vault PASS', flush=True)
    finally:
        page.unroute(pattern, fixture)


def check_settings(page) -> None:
    page.goto(BASE + "/index.php/settings/user/downloader", wait_until="domcontentloaded")
    root = page.locator("#downloader-settings-app")
    expect(root).to_be_visible(timeout=30_000)
    expect(root.locator(".downloader-settings-grid")).to_be_visible(timeout=30_000)
    expect(root.get_by_text("Destination routing by content type")).to_be_visible()
    assert root.locator("input, select, button").count() >= 4
    # #162: one content-hugging routing group, default folder first, each
    # field followed by adjacent browse/reset icons rather than stacked buttons.
    routing = root.locator(".downloader-routing-list")
    expect(routing).to_be_visible()
    rows = routing.locator(".downloader-route-item")
    expect(rows).to_have_count(7)
    expect(rows.first.locator(".downloader-route-label")).to_have_text("Default Files folder")
    for row in rows.all():
        field = row.locator("input.downloader-route-field")
        actions = row.locator(".downloader-route-controls")
        choose = actions.get_by_role("button", name="Choose folder")
        reset = actions.get_by_role("button", name="Use default")
        expect(field).to_be_visible()
        expect(choose).to_have_attribute("title", "Choose folder")
        expect(reset).to_have_attribute("title", "Use default")
        field_box, action_box = field.bounding_box(), actions.bounding_box()
        assert field_box and action_box, "Folder input or compact toolbar not rendered"
        assert action_box["x"] >= field_box["x"] + field_box["width"] - 1, "Folder actions fell under the field"
        assert abs(action_box["y"] - field_box["y"]) <= 8, "Folder actions are not aligned to their field"
    capture(page, "02-personal-settings.png")

    # #154: inspect the real Advanced cookie-vault list/toolbar layout.
    advanced = root.locator("details.downloader-advanced")
    expect(advanced).to_be_visible()
    advanced.locator("summary").click()
    vault = root.locator("#downloader-site-cookies")
    expect(vault).to_be_visible()
    expect(vault.get_by_role("listbox", name="Saved site cookies")).to_be_visible()
    for name in ("Add site cookies", "Remove selected site cookies",
                 "Move selected site cookies up", "Move selected site cookies down"):
        expect(vault.get_by_role("button", name=name)).to_be_visible()
    expect(vault.get_by_role("button", name="Reset cookies to default")).to_be_visible()
    expect(vault.get_by_role("link", name="Get cookies.txt LOCALLY")).to_be_visible()
    vault.get_by_role("button", name="Add site cookies").click()
    expect(vault.get_by_placeholder("example.com")).to_be_focused()
    # Exercise the full existing UI with harmless synthetic cookie data;
    # the real signed AppAPI gateway forwards to the isolated metadata-only
    # mock Core. No real session, browser export or external site is used.
    site = vault.get_by_placeholder("example.com")
    paste = vault.get_by_placeholder("# Netscape HTTP Cookie File")
    save = vault.get_by_role("button", name="Save site cookies")
    for domain in ("alpha.example", "beta.example"):
        vault.get_by_role("button", name="Add site cookies").click()
        site.fill(domain)
        paste.fill("# Netscape HTTP Cookie File\n" + domain +
                   "\tFALSE\t/\tFALSE\t0\tfixture\tSYNTHETIC_ONLY")
        with page.expect_response(
            lambda response: "/user/api/cookies/" in response.url
            and response.request.method == "PUT", timeout=30_000
        ) as saved_cookie:
            save.click()
        assert saved_cookie.value.status == 200
        expect(vault.get_by_role("option", name="Select site cookies for " + domain)).to_be_visible()
        expect(paste).to_have_value("")
    rows = vault.get_by_role("option")
    expect(rows).to_have_count(2)
    expect(rows.nth(0)).to_contain_text("alpha.example")
    expect(rows.nth(1)).to_contain_text("beta.example")
    expect(rows.nth(0)).to_contain_text("Saved · validity not tested")
    expect(rows.nth(1)).to_contain_text("Saved · validity not tested")
    rows.nth(1).click()
    expect(site).to_have_value("beta.example")
    expect(paste).to_have_value("")
    vault.get_by_role("button", name="Move selected site cookies up").click()
    expect(rows.nth(0)).to_contain_text("beta.example")
    vault.get_by_role("button", name="Move selected site cookies down").click()
    expect(rows.nth(0)).to_contain_text("alpha.example")
    capture(page, "10-cookie-vault-settings.png")
    with page.expect_response(
        lambda response: "/user/api/cookies/" in response.url
        and response.request.method == "DELETE", timeout=30_000
    ) as removed_cookie:
        vault.get_by_role("button", name="Remove selected site cookies").click()
    assert removed_cookie.value.status == 200
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text("alpha.example")
    with page.expect_response(
        lambda response: "/user/api/cookies/" in response.url
        and response.request.method == "DELETE", timeout=30_000
    ) as reset_cookie:
        vault.get_by_role("button", name="Reset cookies to default").click()
    assert reset_cookie.value.status == 200
    expect(rows).to_have_count(0)
    expect(vault.get_by_text("Not set — no site cookies saved.", exact=True)).to_be_visible()
    print("Real Chromium: signed cookie vault add/select/reorder/remove/reset PASS", flush=True)
    # A real signed autosave must survive a fresh page load. Source-pattern
    # assertions and a mock fetch promise do not establish persistence.
    failure_notice = root.get_by_label("Notify me if a download fails")
    expect(failure_notice).to_be_visible()
    originally_checked = failure_notice.is_checked()
    with page.expect_response(
        lambda response: response.url.endswith("/user/api/settings")
        and response.request.method == "PUT", timeout=30_000
    ) as saved:
        if originally_checked:
            failure_notice.uncheck()
        else:
            failure_notice.check()
    assert saved.value.status == 200, "Native settings autosave was rejected"
    expect(root.locator(".downloader-save-status")).to_contain_text("Saved", timeout=20_000)
    page.reload(wait_until="domcontentloaded")
    root = page.locator("#downloader-settings-app")
    expect(root).to_be_visible(timeout=30_000)
    expect(root.get_by_label("Notify me if a download fails")).to_be_checked() if not originally_checked else expect(
        root.get_by_label("Notify me if a download fails")
    ).not_to_be_checked()
    capture(page, "13-personal-settings-persisted.png")
    # Restore the disposable user's original preference so later browser
    # journeys do not depend on the test order.
    restored = root.get_by_label("Notify me if a download fails")
    with page.expect_response(
        lambda response: response.url.endswith("/user/api/settings")
        and response.request.method == "PUT", timeout=30_000
    ) as restored_save:
        if originally_checked:
            restored.check()
        else:
            restored.uncheck()
    assert restored_save.value.status == 200
    print("Real Chromium: signed autosave persisted across full Nextcloud reload PASS", flush=True)



def check_header_and_dialog(page) -> None:
    page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
    header = page.locator("#downloader-topbar-progress")
    expect(header).to_be_attached(timeout=30_000)
    trigger = header.locator("button.dl-trigger")
    expect(trigger).to_be_visible(timeout=20_000)
    trigger.focus()
    assert trigger.evaluate("(el) => document.activeElement === el")
    page.keyboard.press("Enter")
    popover = page.locator("#downloader-header-popover")
    expect(popover).to_be_visible()
    expect(trigger).to_have_attribute("aria-expanded", "true")
    capture(page, "03-files-native-progress-popover.png")
    popover.get_by_role("button", name="Add a download").click()
    modal = page.locator("dialog.dl-link-dialog")
    expect(modal).to_be_visible()
    source = modal.get_by_role("textbox", name="Source link")
    expect(source).to_be_focused()
    source.fill("not a URL")
    expect(modal.locator(".dl-detect-status")).to_be_visible(timeout=15_000)
    capture(page, "04-invalid-link-explanation.png")
    page.keyboard.press("Escape")
    expect(modal).to_have_count(0)
    # Header interaction is keyboard-operable without a mouse.
    trigger.focus()
    page.keyboard.press("Enter")
    expect(popover).to_be_visible()
    page.keyboard.press("Escape")
    expect(popover).to_be_hidden()
    expect(trigger).to_be_focused()



def check_subtitle_layout(page) -> None:
    """#166: use an intercepted deterministic media preview, real native DOM/CSS."""
    import json

    # No actual download or untrusted network call: only media preview metadata
    # is mocked. The native dialog itself is loaded from disposable Nextcloud.
    fixture = {
        "kind": "video", "title": "Browser fixture clip",
        "formats": [{"format_id": "x", "ext": "mp4", "vcodec": "avc1", "acodec": "mp4a"}],
        "subtitle_languages": [],
    }

    def preview(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps(fixture))

    page.route("**/user/api/media-preview", preview)
    header = page.locator("#downloader-topbar-progress")
    expect(header.locator("button.dl-trigger")).to_be_visible()
    header.locator("button.dl-trigger").click()
    page.locator("#downloader-header-popover .dl-popover-add").click()
    dialog = page.locator("dialog.dl-link-dialog")
    expect(dialog).to_be_visible()
    source = dialog.get_by_role("textbox", name="Source link")
    source.fill("https://example.org/watch?v=browserfixture")
    advanced = dialog.locator("details.dl-options")
    expect(advanced).to_be_visible(timeout=20_000)
    advanced.locator("summary").click()
    frame = advanced.locator("fieldset.dl-subtitles-frame")
    expect(frame).to_be_visible()
    expect(frame.locator("legend")).to_have_text("Subtitles")
    expect(frame.get_by_text("No subtitles available.")).to_be_visible()
    language = frame.get_by_label("Subtitle language")
    expect(language).to_be_disabled()
    fmt = advanced.get_by_label("Format")
    expect(fmt).to_be_visible()
    fb, sb = fmt.bounding_box(), frame.bounding_box()
    assert fb and sb, "Format or subtitle frame is not visible"
    assert fb["x"] >= sb["x"] + sb["width"] - 1, "Format not to the right of subtitle frame"
    assert abs(fb["y"] - sb["y"]) < 45, "Format is not top-aligned"
    capture(page, "08-subtitles-unavailable-desktop.png")

    fixture["subtitle_languages"] = ["en", "fr"]
    source.fill("https://example.org/watch?v=withsubtitles")
    # Changing the link replaces the detected panel and closes Advanced.
    # Wait for the second preview response, then open its new details node.
    expect(dialog.locator("select option[value='fr']")).to_have_count(1, timeout=20_000)
    advanced.locator("summary").click()
    frame = advanced.locator("fieldset.dl-subtitles-frame")
    expect(frame).to_be_visible(timeout=20_000)
    language = frame.get_by_label("Subtitle language")
    expect(language).to_be_disabled()
    frame.get_by_label("Download subtitles").check()
    expect(language).to_be_enabled()
    capture(page, "09-subtitles-available-desktop.png")
    page.keyboard.press("Escape")
    page.unroute("**/user/api/media-preview", preview)


def check_live_recording_controls(page, language: str = "en") -> None:
    """Installed native dialog, Library and Header with actual app translations.

    Each invocation owns a fresh synthetic job; no real recording starts.
    Hebrew app-catalog coverage uses forceLanguage, not stock-shell activation.
    """
    import json
    import re

    assert language in ("en", "he")
    catalog = json.loads((Path(__file__).resolve().parents[1] /
                          "bridge/l10n/he.json").read_text(encoding="utf-8"))["translations"]
    def label(key):
        if language == "en":
            return key
        translated = catalog[key]
        assert translated != key, key
        return translated

    suffix = "" if language == "en" else "-he"
    source_url = "https://www.twitch.tv/synthetic_fixture"
    preview_data = {"kind":"video","title":"Synthetic live broadcast","is_live":True,
                    "live_status":"is_live","recording_engine":"streamlink","formats":[]}
    submissions = []
    job = {"id":"fixture-live-recording","url":source_url,"engine":"streamlink",
           "status":"downloading","can_stop":True,"stop_requested":False,
           "output_files":[],"progress":{}}
    def preview(route):
        route.fulfill(json=preview_data)
    def submit(route):
        if route.request.method != "POST":
            route.continue_()
            return
        submissions.append(route.request.post_data_json)
        route.fulfill(status=422,json={"detail":"Synthetic submission captured"})
    def jobs(route):
        if route.request.method != "GET":
            route.continue_()
        elif "/user/api/library?" in route.request.url:
            route.fulfill(json={"jobs":[job],"next_offset":None})
        else:
            route.fulfill(json=[job])
    def stop(route):
        assert route.request.method=="POST"
        job.update(can_stop=False,stop_requested=True)
        route.fulfill(json=job)
    pattern=re.compile(r"/user/api/(?:library|jobs)\?")
    stop_pattern="**/user/api/jobs/fixture-live-recording/stop"
    page.route("**/user/api/media-preview",preview)
    page.route("**/user/api/jobs",submit)
    page.route(pattern,jobs)
    page.route(stop_pattern,stop)
    try:
        entry = "/index.php/apps/files/" if language == "en" else "/index.php/apps/downloader_bridge/library"
        response = page.goto(BASE+entry+"?forceLanguage="+language,wait_until="domcontentloaded")
        assert response and response.status == 200
        trigger=page.locator("#downloader-topbar-progress .dl-trigger")
        expect(trigger).to_be_visible(timeout=25_000)
        trigger.click()
        popover=page.locator("#downloader-header-popover")
        popover.locator(".dl-popover-add").click()
        dialog=page.locator("dialog.dl-link-dialog")
        dialog.get_by_role("textbox",name=label("Source link")).fill(source_url)
        expect(dialog.locator(".dl-live-badge")).to_have_text(label("Live"),timeout=20_000)
        expect(dialog.get_by_text(label("Audio only"),exact=True)).to_have_count(0)
        expect(dialog.get_by_text(label("Advanced"),exact=True)).to_have_count(0)
        dialog.get_by_label(label("Quality")).select_option("720")
        expect(dialog.get_by_role("button",name=label("Download"),exact=True)).to_be_enabled(timeout=20_000)
        capture(page,f"live-recording-dialog{suffix}.png")
        with page.expect_response(lambda r:r.url.endswith("/user/api/jobs") and r.request.method=="POST"):
            dialog.get_by_role("button",name=label("Download"),exact=True).click()
        assert submissions[-1]["engine"]=="streamlink"
        assert submissions[-1]["overrides"]=={"quality":"720p"}
        page.keyboard.press("Escape")
        response = page.goto(BASE+"/index.php/apps/downloader_bridge/library?forceLanguage="+language,
                             wait_until="domcontentloaded")
        assert response and response.status == 200
        row=page.locator('.library-row[data-job-id="fixture-live-recording"]')
        expect(row.locator(".library-status")).to_have_text(label("Recording"),timeout=25_000)
        row.locator("summary").click()
        expect(row.get_by_role("button",name=label("Stop recording"))).to_be_visible()
        expect(row.get_by_role("button",name=label("Cancel download"))).to_be_visible()
        row.locator("summary").click()
        trigger=page.locator("#downloader-topbar-progress .dl-trigger")
        expect(trigger).to_be_visible(timeout=25_000)
        trigger.click()
        active=page.locator('#downloader-header-popover .dl-job[data-job-id="fixture-live-recording"]')
        expect(active.get_by_role("button",name=label("Stop recording"))).to_be_enabled(timeout=20_000)
        with page.expect_response(lambda r:r.url.endswith("/fixture-live-recording/stop")):
            active.get_by_role("button",name=label("Stop recording")).click()
        expect(active.locator(".dl-job-state")).to_have_text(label("Finalizing recording…"),timeout=20_000)
        expect(active.get_by_role("button",name=label("Stop recording"))).to_be_disabled()
        capture(page,f"live-recording-finalizing{suffix}.png")
        print("Real Chromium: positive live offer, exact quality, distinct Stop/Cancel and finalization PASS",flush=True)
        print("Real native recording localization:", language, label("Live"), label("Recording"),
              label("Stop recording"), label("Cancel download"), label("Finalizing recording…"),
              "PASS", flush=True)
    finally:
        if page.locator("dialog.dl-link-dialog").count():
            page.keyboard.press("Escape")
        for pattern_value,handler in [("**/user/api/media-preview",preview),
            ("**/user/api/jobs",submit),(pattern,jobs),(stop_pattern,stop)]:
            page.unroute(pattern_value,handler)
        page.goto(BASE+"/index.php/apps/files/",wait_until="domcontentloaded")


def check_raw_manifest_controls(page) -> None:
    """Installed native dialog, Core capability and submission fixtures only."""
    submissions=[]
    source_url="https://example.org/fixture.mpd"
    inventory=[{"name":"n-m3u8dl-re","installed":True,"enabled":True,"available":True}]
    def engines(route):
        route.fulfill(json=inventory)
    def submit(route):
        if route.request.method!="POST":
            route.continue_()
            return
        submissions.append(route.request.post_data_json)
        route.fulfill(status=422,json={"detail":"Synthetic submission captured"})
    page.route("**/user/api/engines",engines)
    page.route("**/user/api/jobs",submit)
    try:
        page.goto(BASE+"/index.php/apps/files/",wait_until="domcontentloaded")
        trigger=page.locator("#downloader-topbar-progress .dl-trigger")
        expect(trigger).to_be_visible(timeout=25_000)
        trigger.click()
        page.locator("#downloader-header-popover .dl-popover-add").click()
        dialog=page.locator("dialog.dl-link-dialog")
        dialog.get_by_role("textbox",name="Source link").fill(source_url)
        expect(dialog.get_by_role("heading",name="Stream manifest")).to_be_visible(timeout=20_000)
        expect(dialog.get_by_text("Audio only",exact=True)).to_have_count(0)
        expect(dialog.get_by_text("Advanced",exact=True)).to_have_count(0)
        dialog.get_by_label("Quality").select_option("720")
        dialog.get_by_label("Format",exact=True).select_option("mkv")
        download=dialog.get_by_role("button",name="Download",exact=True)
        expect(download).to_be_enabled(timeout=20_000)
        capture(page,"raw-manifest-dialog.png")
        with page.expect_response(lambda r:r.url.endswith("/user/api/jobs") and r.request.method=="POST"):
            download.click()
        assert submissions[-1]["engine"]=="n-m3u8dl-re"
        assert submissions[-1]["overrides"]=={"quality":"720p","container":"mkv"}
        print("Real Chromium: manifest capability, exact quality and container payload PASS",flush=True)
    finally:
        if page.locator("dialog.dl-link-dialog").count():
            page.keyboard.press("Escape")
        page.unroute("**/user/api/engines",engines)
        page.unroute("**/user/api/jobs",submit)
        page.goto(BASE+"/index.php/apps/files/",wait_until="domcontentloaded")


def check_preview_date_locale(page) -> None:
    """Verify preview date text follows the real Nextcloud regional locale."""
    import json
    fixture = {
        "kind": "playlist",
        "entries": [{
            "index": 1, "title": "Localized date fixture",
            "upload_date": "20240230", "timestamp": 1730000000,
            "thumbnail": None, "duration": 81,
        }],
    }
    def preview(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps(fixture))
    page.route("**/user/api/media-preview", preview)
    try:
        page.locator("#downloader-topbar-progress button.dl-trigger").click()
        page.locator("#downloader-header-popover .dl-popover-add").click()
        dialog = page.locator("dialog.dl-link-dialog")
        expect(dialog).to_be_visible()
        dialog.get_by_role("textbox", name="Source link").fill("https://example.org/channel/date-fixture")
        expect(dialog.get_by_text("Localized date fixture")).to_be_visible(timeout=20_000)
        expected = page.evaluate("""() => {
            const locale = OC?.getLocale?.() || 'en-US';
            const date = new Date(Date.UTC(2024, 9, 27));
            return new Intl.DateTimeFormat(locale.replaceAll('_','-'),
                {dateStyle:'medium', timeZone:'UTC'}).format(date);
        }""")
        meta = dialog.locator("small").filter(has_text=expected)
        expect(meta).to_have_count(1, timeout=10_000)
        assert expected, "Nextcloud regional locale produced no date"
        print("Real Chromium localized preview date:", expected, "PASS", flush=True)
        capture(page, "localized-preview-date.png")
    finally:
        if page.locator("dialog.dl-link-dialog").count():
            page.keyboard.press("Escape")
        page.unroute("**/user/api/media-preview", preview)


def check_preview_limit_localization(page) -> None:
    """Installed channel grid: localized option labels and unchanged limit values."""
    import subprocess
    command = ["docker", "exec", "--user", "www-data", "downloader-appapi-nextcloud",
               "php", "occ", "user:setting", "alice", "core", "locale"]

    def occ(*args):
        return subprocess.run(command + list(args), capture_output=True, text=True,
                              check=True, timeout=35).stdout.strip()

    prior = occ("--default-value=__missing__")
    entries = [{"index": n, "title": f"Preview item {n:02d}", "size_bytes": 1024}
               for n in range(1, 31)]
    pattern = "**/user/api/media-preview"
    offsets = []

    def fixture(route):
        assert route.request.method == "POST"
        body = route.request.post_data_json
        offset, limit = body["offset"], body["max_entries"]
        assert offset in (0, 24) and limit == 24
        offsets.append(offset)
        page_entries = entries[offset:offset + limit]
        more = offset + len(page_entries) < len(entries)
        route.fulfill(json={"kind": "playlist", "entries": page_entries,
                            "offset": offset, "has_more": more,
                            "next_offset": offset + len(page_entries) if more else None})

    page.route(pattern, fixture)
    try:
        for locale, labels in (("en_US", ["25", "50", "100"]),
                               ("ar_EG", ["٢٥", "٥٠", "١٠٠"])):
            occ(locale)
            assert occ() == locale
            response = page.goto(BASE + "/index.php/apps/downloader_bridge/library?forceLanguage=en",
                                 wait_until="domcontentloaded")
            assert response and response.status == 200
            assert page.evaluate("() => OC.getLocale()").replace("-", "_") == locale
            trigger = page.locator("#downloader-topbar-progress .dl-trigger")
            expect(trigger).to_be_visible(timeout=25_000)
            trigger.click()
            page.locator("#downloader-header-popover .dl-popover-add").click()
            dialog = page.locator("dialog.dl-link-dialog")
            before = len(offsets)
            dialog.get_by_role("textbox", name="Source link").fill(
                "https://example.org/channel/visibility-fixture")
            grid = dialog.locator(".dl-gallery-grid")
            expect(grid).to_be_visible(timeout=20_000)
            advanced = dialog.locator("details.dl-options")
            advanced.locator("summary").click()
            # The native select is nested in a label alongside its option text.
            # Scope to the single existing filter fieldset select, then assert its label.
            limit = advanced.locator("fieldset.dl-advanced-filters select")
            expect(limit).to_have_count(1)
            expect(limit).to_be_visible()
            expect(limit.locator("xpath=..")).to_contain_text("Maximum visible items")
            expect(limit.locator("option")).to_have_text(["All available", *labels])
            assert limit.locator("option").evaluate_all("(nodes) => nodes.map(n => n.value)") == [
                "all", "25", "50", "100"]
            # Drive the existing infinite-scroll sentinel, respecting the Core page size.
            sentinel = grid.locator(".dl-load-sentinel")
            if sentinel.count():
                sentinel.scroll_into_view_if_needed()
            rows = grid.locator(".dl-grid-item")
            expect(rows).to_have_count(30, timeout=20_000)
            assert offsets[before:] == [0, 24]
            rows.nth(29).locator("input[type=checkbox]").check()
            limit.select_option("25")
            expect(rows).to_have_count(25)
            expect(limit).to_have_value("25")
            capture(page, f"preview-limit-{locale}.png")
            limit.select_option("50")
            expect(rows).to_have_count(30)
            expect(rows.nth(29).locator("input[type=checkbox]")).to_be_checked()
            limit.select_option("100")
            expect(rows).to_have_count(30)
            limit.select_option("all")
            expect(rows).to_have_count(30)
            expect(rows.nth(29).locator("input[type=checkbox]")).to_be_checked()
            page.keyboard.press("Escape")
            print("Real preview visibility limit localization:", locale, labels,
                  "stable option values, pagination, selection preservation PASS", flush=True)
    finally:
        if page.locator("dialog.dl-link-dialog").count():
            page.keyboard.press("Escape")
        page.unroute(pattern, fixture)
        if prior == "__missing__":
            occ("--delete")
        else:
            occ(prior)
        assert occ("--default-value=__missing__") == prior
    page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
    print("Real Chromium: preview visibility limit labels and locale restoration PASS", flush=True)


def check_preview_duration_localization(page) -> None:
    """Installed preview UI, regional digits and unchanged provider entry order.

    Synthetic metadata only: no external provider or download request.
    """
    import subprocess
    command = ["docker", "exec", "--user", "www-data", "downloader-appapi-nextcloud",
               "php", "occ", "user:setting", "alice", "core", "locale"]

    def occ(*args):
        return subprocess.run(command + list(args), capture_output=True, text=True,
                              check=True, timeout=35).stdout.strip()

    prior = occ("--default-value=__missing__")
    entries = [
        {"index": 7, "title": "Round up", "duration": 59.6},
        {"index": 2, "title": "Pad seconds", "duration": 65},
        {"index": 9, "title": "Zero duration", "duration": 0},
        {"index": 1, "title": "Unknown duration", "duration": None},
        {"index": 4, "title": "Invalid duration", "duration": -1},
    ]
    pattern = "**/user/api/media-preview"
    requests = []

    def fixture(route):
        assert route.request.method == "POST"
        requests.append(True)
        route.fulfill(json={"kind": "playlist", "entries": entries})

    page.route(pattern, fixture)
    try:
        cases = (
            ("en_US", ["1:00", "1:05", "0:00"]),
            ("de_DE", ["1:00", "1:05", "0:00"]),
            ("ar_EG", ["١:٠٠", "١:٠٥", "٠:٠٠"]),
        )
        for locale, durations in cases:
            occ(locale)
            assert occ() == locale
            response = page.goto(BASE + "/index.php/apps/downloader_bridge/library?forceLanguage=en",
                                 wait_until="domcontentloaded")
            assert response and response.status == 200
            assert page.evaluate("() => OC.getLocale()").replace("-", "_") == locale
            trigger = page.locator("#downloader-topbar-progress .dl-trigger")
            expect(trigger).to_be_visible(timeout=25_000)
            trigger.click()
            page.locator("#downloader-header-popover .dl-popover-add").click()
            dialog = page.locator("dialog.dl-link-dialog")
            before = len(requests)
            dialog.get_by_role("textbox", name="Source link").fill(
                "https://example.org/playlist/duration-fixture")
            rows = dialog.locator(".dl-playlist-item")
            expect(rows).to_have_count(len(entries), timeout=20_000)
            assert len(requests) > before
            for index, entry in enumerate(entries):
                caption = rows.nth(index).locator(".dl-entry-caption")
                expect(caption).to_contain_text(entry["title"])
                metadata = caption.locator("small")
                if index < len(durations):
                    expect(metadata).to_have_count(1)
                    expect(metadata).to_have_text(durations[index])
                else:
                    expect(metadata).to_have_count(0)
            capture(page, f"preview-duration-{locale}.png")
            page.keyboard.press("Escape")
            print("Real preview duration localization:", locale, durations,
                  "missing/invalid omitted; source order preserved PASS", flush=True)
    finally:
        if page.locator("dialog.dl-link-dialog").count():
            page.keyboard.press("Escape")
        page.unroute(pattern, fixture)
        if prior == "__missing__":
            occ("--delete")
        else:
            occ(prior)
        assert occ("--default-value=__missing__") == prior
    page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
    print("Real Chromium: preview duration regional digits, rounding, missing metadata and locale restoration PASS", flush=True)


def check_gallery_identity_selector(page) -> None:
    """Real native selection UI; deterministic preview and submission fixture."""
    import json
    ids = ["a" * 64, "b" * 64]
    requests = []
    submissions = []

    def preview(route):
        body = route.request.post_data_json
        requests.append(body)
        if body.get("engine") != "gallery-dl":
            route.fulfill(status=422, content_type="application/json",
                          body=json.dumps({"detail": "unsupported_domain"}))
            return
        entries = [{"index": i + 1, "title": f"Gallery photo {i + 1}",
                    "selection_id": identity, "size_bytes": 1024}
                   for i, identity in enumerate(ids)]
        if "older" in body["url"]:
            for item in entries:
                del item["selection_id"]
        route.fulfill(status=200, content_type="application/json", body=json.dumps({
            "extractor": "gallery-dl", "kind": "playlist", "title": "Gallery fixture",
            "offset": 0, "entries": entries, "has_more": False, "next_offset": None,
        }))

    def submit(route):
        if route.request.method != "POST":
            route.continue_()
            return
        submissions.append(route.request.post_data_json)
        # Deliberately refuse fixture submission so no synthetic job is stored.
        route.fulfill(status=422, content_type="application/json",
                      body=json.dumps({"detail": "Fixture submission captured"}))

    page.route("**/user/api/media-preview", preview)
    page.route("**/user/api/jobs", submit)
    try:
        page.locator("#downloader-topbar-progress button.dl-trigger").click()
        page.locator("#downloader-header-popover .dl-popover-add").click()
        dialog = page.locator("dialog.dl-link-dialog")
        source = dialog.get_by_role("textbox", name="Source link")
        source.fill("https://example.org/gallery/identity")
        grid = dialog.locator(".dl-gallery-grid")
        expect(grid).to_be_visible(timeout=20_000)
        checks = grid.locator("input[type='checkbox']")
        expect(checks).to_have_count(2)
        download = dialog.get_by_role("button", name="Download", exact=True)
        expect(download).to_be_disabled()
        checks.nth(1).check()
        expect(download).to_be_enabled(timeout=20_000)
        expect(dialog.get_by_text("Audio only", exact=True)).to_have_count(0)
        capture(page, "18-gallery-identity-selection.png")
        with page.expect_response(lambda r: r.url.endswith("/user/api/jobs")
                                  and r.request.method == "POST"):
            download.click()
        assert submissions and submissions[-1]["engine"] == "gallery-dl"
        assert submissions[-1]["overrides"] == {"gallery_item_ids": [ids[1]]}
        source.fill("https://example.org/gallery/older")
        expect(dialog.locator(".dl-detect-status")).to_be_visible(timeout=20_000)
        expect(download).to_be_hidden()
        assert any(r.get("engine") == "gallery-dl" for r in requests)
        print("Real Chromium: identity gallery fallback, selection and old Core guard PASS", flush=True)
    finally:
        if page.locator("dialog.dl-link-dialog").count():
            page.keyboard.press("Escape")
        page.unroute("**/user/api/media-preview", preview)
        page.unroute("**/user/api/jobs", submit)


def assert_compact_torrent_folder_totals(picker) -> None:
    # Check real layout, not a CSS source substring. Works in either direction.
    for row in picker.locator("details.dl-torrent-folder > summary").all():
        name = row.locator(".dl-torrent-folder-name")
        total = row.locator(".dl-torrent-folder-size")
        if not name.is_visible() or not total.is_visible():
            continue
        a, b = name.bounding_box(), total.bounding_box()
        assert a and b, "Folder name/total missing layout"
        if a["x"] <= b["x"]:
            gap = b["x"] - (a["x"] + a["width"])
        else:
            gap = a["x"] - (b["x"] + b["width"])
        assert -1 <= gap <= 14, ("Folder total separated from its name", gap)
        box = row.bounding_box()
        assert box and b["x"] >= box["x"] - 1 and (
            b["x"] + b["width"] <= box["x"] + box["width"] + 1
        ), "Folder total overflows its summary"


def check_torrent_selector(page) -> None:
    """#170: real magnet file-selection layout and controls, fixture manifest."""
    import json

    manifest = {"file_count": 3, "files": [
        {"index": 1, "path": "Album/first.mp3", "name": "first.mp3", "size_bytes": 1048576},
        {"index": 2, "path": "Album/second.mp3", "name": "second.mp3", "size_bytes": 2097152},
        {"index": 3, "path": "Cover.jpg", "name": "Cover.jpg", "size_bytes": 1048576},
    ]}

    fail_manifest = False

    def respond(route):
        if fail_manifest:
            route.fulfill(status=422, content_type="application/json",
                          body=json.dumps({"detail": "Fixture metadata unavailable"}))
        else:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(manifest))

    page.route("**/user/api/torrent-manifest", respond)
    trigger = page.locator("#downloader-topbar-progress .dl-trigger")
    expect(trigger).to_be_visible()
    trigger.click()
    page.locator("#downloader-header-popover .dl-popover-add").click()
    dialog = page.locator("dialog.dl-link-dialog")
    expect(dialog).to_be_visible()
    source = dialog.get_by_role("textbox", name="Source link")
    source.fill("magnet:?xt=urn:btih:0123456789012345678901234567890123456789")
    picker = dialog.locator(".dl-torrent-picker")
    expect(picker).to_be_visible(timeout=20_000)
    count = dialog.locator(".dl-torrent-selection .dl-picker-count")
    expect(count).to_contain_text("3 of 3 files selected")
    expect(count).to_contain_text("4.0 MiB total")

    # No redundant upload or Advanced disclosure in a magnet journey.
    expect(dialog.get_by_text("Advanced", exact=True)).to_have_count(0)
    expect(dialog.get_by_role("button", name="Choose .torrent file…")).to_have_count(0)
    expect(dialog.locator("input[type=file]")).to_have_count(0)
    root = picker.get_by_role("checkbox", name="Select files in All files")
    root.uncheck()
    expect(count).to_contain_text("0 of 3 files selected")
    root.check()
    expect(count).to_contain_text("3 of 3 files selected")
    folder = picker.locator("details.dl-torrent-folder").filter(
        has=page.get_by_role("checkbox", name="Select files in Album", exact=True)
    ).last
    heading = folder.locator("summary").first
    expander = heading.locator(".dl-torrent-expander")
    # The CSS chevron rotates over 150 ms; check the actual endpoints rather
    # than sampling computed style on the same frame as the click.
    chevron = expander.element_handle()
    assert chevron is not None
    page.wait_for_function("(el) => new DOMMatrix(getComputedStyle(el).transform).b > 0.70",
                           arg=chevron)
    expander.click()
    expect(folder).not_to_have_attribute("open", "")
    page.wait_for_function("(el) => new DOMMatrix(getComputedStyle(el).transform).b < -0.70",
                           arg=chevron)
    expander.click()
    expect(folder).to_have_attribute("open", "")
    page.wait_for_function("(el) => new DOMMatrix(getComputedStyle(el).transform).b > 0.70",
                           arg=chevron)

    second = picker.locator(".dl-torrent-file").filter(has_text="second.mp3").locator("input")
    second.uncheck()
    expect(count).to_contain_text("2 of 3 files selected")
    assert root.evaluate("(el) => el.indeterminate")
    name_filter = picker.get_by_role("searchbox", name="Filter by file name")
    name_filter.fill("first")
    expect(picker.locator(".dl-torrent-file")).to_have_count(1)
    expect(root).to_be_checked()
    album = picker.get_by_role("checkbox", name="Select files in Album", exact=True)
    expect(album).to_be_checked()
    album.uncheck()
    expect(count).to_contain_text("1 of 3 files selected")
    capture(page, "18-torrent-filtered-scope.png")
    name_filter.fill("")
    assert root.evaluate("(el) => el.indeterminate")
    expect(picker.locator(".dl-torrent-file").filter(has_text="Cover.jpg").locator("input")).to_be_checked()
    # Latest owner round 4 deliberately treats All files as full-manifest
    # selection, unlike individual folders, even under a filter.
    name_filter.fill("first")
    root.check()
    expect(count).to_contain_text("3 of 3 files selected")
    expect(count).to_contain_text("4.0 MiB total")
    name_filter.fill("")
    picker.get_by_role("checkbox", name="jpg", exact=True).uncheck()
    minimum = picker.get_by_placeholder("Min", exact=True)
    minimum.fill("1.5")
    path_filter = picker.get_by_role("searchbox", name="Filter by partial path segment")
    path_filter.fill("Album")
    expect(picker.locator(".dl-torrent-file")).to_have_count(1)
    expect(picker.locator(".dl-torrent-file").first).to_contain_text("second.mp3")
    path_filter.fill("missing")
    expect(picker.get_by_text("No files match the current filter.", exact=True)).to_be_visible()
    path_filter.fill("")
    minimum.fill("")
    picker.get_by_role("checkbox", name="jpg", exact=True).check()
    expect(picker.locator(".dl-torrent-file")).to_have_count(3)
    assert_compact_torrent_folder_totals(picker)
    capture(page, "19-torrent-tree-desktop.png")

    flat = picker.get_by_role("button", name="Flat list")
    flat.click()
    expect(flat).to_have_attribute("aria-pressed", "true")
    expect(picker.locator(".dl-torrent-file")).to_have_count(3)
    order = picker.get_by_role("button", name="Order by")
    order.click()
    picker.get_by_role("menuitemradio", name="Size").click()
    # The menu closes after choice; inspect its retained DOM state, not a
    # hidden-by-default accessibility-tree locator.
    size_option = picker.locator('.dl-torrent-sort-menu [role="menuitemradio"]').filter(has_text="Size")
    expect(size_option).to_have_attribute("aria-checked", "true")
    order.click()
    capture(page, "20-torrent-sort-menu.png")
    picker.get_by_role("menuitemradio", name="Descending (Z–A)").click()
    expect(picker.locator(".dl-torrent-file").first).to_contain_text("second.mp3")
    capture(page, "11-torrent-selector-desktop.png")

    # The primary action must stay inside the visible dialog at a narrow width.
    page.set_viewport_size({"width": 390, "height": 844})
    expect(picker).to_be_visible()
    in_viewport(page, "dialog.dl-link-dialog")
    submit = dialog.get_by_role("button", name="Download", exact=True)
    expect(submit).to_be_visible()
    in_viewport(page, "dialog.dl-link-dialog button.dl-primary")
    assert_compact_torrent_folder_totals(picker)
    capture(page, "12-torrent-selector-mobile.png")
    fail_manifest = True
    source.fill("magnet:?xt=urn:btih:1123456789012345678901234567890123456789")
    expect(dialog.get_by_text("Could not load the torrent file list. Check the magnet link.",
                              exact=True)).to_be_visible(timeout=20_000)
    expect(picker).to_have_count(0)
    expect(submit).to_be_hidden()
    capture(page, "21-torrent-manifest-failure.png")
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 1360, "height": 900})
    page.unroute("**/user/api/torrent-manifest", respond)
    print("Real Chromium: torrent filters, selected sizes, root/folder scope and failure controls PASS", flush=True)



def check_torrent_regional_order(page) -> None:
    """Real regional setting and native picker, with a read-only synthetic manifest."""
    import subprocess
    command = ["docker", "exec", "--user", "www-data", "downloader-appapi-nextcloud",
               "php", "occ", "user:setting", "alice", "core", "locale"]

    def occ(*args):
        return subprocess.run(command + list(args), capture_output=True, text=True,
                              check=True, timeout=35).stdout.strip()

    prior = occ("--default-value=__missing__")
    manifest = {"file_count": 3, "files": [
        {"index": 1, "path": "Z/z.mp3", "name": "z.mp3", "size_bytes": 1048576},
        {"index": 2, "path": "Ä/ä.mp3", "name": "ä.mp3", "size_bytes": 1048576},
        {"index": 3, "path": "A/a.mp3", "name": "a.mp3", "size_bytes": 1048576},
    ]}
    pattern = "**/user/api/torrent-manifest"

    def fixture(route):
        assert route.request.method == "POST"
        route.fulfill(json=manifest)

    page.route(pattern, fixture)
    try:
        for locale, folders, paths in (
            ("de_DE", ["A", "Ä", "Z"], ["A/a.mp3", "Ä/ä.mp3", "Z/z.mp3"]),
            ("sv_SE", ["A", "Z", "Ä"], ["A/a.mp3", "Z/z.mp3", "Ä/ä.mp3"]),
        ):
            occ(locale)
            assert occ() == locale
            response = page.goto(BASE + "/index.php/apps/downloader_bridge/library?forceLanguage=en",
                                 wait_until="domcontentloaded")
            assert response and response.status == 200
            assert page.evaluate("() => OC.getLocale()").replace("-", "_") == locale
            trigger = page.locator("#downloader-topbar-progress .dl-trigger")
            expect(trigger).to_be_visible(timeout=25_000)
            trigger.click()
            page.locator("#downloader-header-popover .dl-popover-add").click()
            dialog = page.locator("dialog.dl-link-dialog")
            dialog.locator("input[autocomplete='url']").fill(
                "magnet:?xt=urn:btih:0123456789012345678901234567890123456789")
            picker = dialog.locator(".dl-torrent-picker")
            expect(picker).to_be_visible(timeout=20_000)
            names = picker.locator(".dl-torrent-folder:not(.dl-torrent-all-files) .dl-torrent-folder-name")
            expect(names).to_have_text(folders)
            capture(page, f"torrent-collation-tree-{locale}.png")
            picker.locator(".dl-torrent-file").filter(has_text="ä.mp3").locator("input").uncheck()
            picker.get_by_role("button", name="Flat list").click()
            files = picker.locator(".dl-torrent-file .dl-torrent-name")
            expect(files).to_have_text(paths)
            expect(picker.locator(".dl-torrent-file").filter(has_text="Ä/ä.mp3").locator("input")).not_to_be_checked()
            order = picker.get_by_role("button", name="Order by")
            order.click()
            picker.get_by_role("menuitemradio", name="Size", exact=True).click()
            expect(files).to_have_text(paths)
            order.click()
            picker.get_by_role("menuitemradio", name="Descending (Z–A)").click()
            expect(files).to_have_text(list(reversed(paths)))
            expect(picker.locator(".dl-torrent-file").filter(has_text="Ä/ä.mp3").locator("input")).not_to_be_checked()
            expect(picker.locator(".dl-torrent-file").filter(has_text="A/a.mp3").locator("input")).to_be_checked()
            expect(picker.locator(".dl-torrent-file").filter(has_text="Z/z.mp3").locator("input")).to_be_checked()
            capture(page, f"torrent-collation-flat-{locale}.png")
            page.keyboard.press("Escape")
            print("Real torrent regional collation:", locale, folders, paths, "PASS", flush=True)
    finally:
        page.unroute(pattern, fixture)
        if prior == "__missing__":
            occ("--delete")
        else:
            occ(prior)
        assert occ("--default-value=__missing__") == prior
    page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
    print("Real Chromium: torrent folder/file collation, size tie-breaks, selection identity and locale restoration PASS", flush=True)


def fixture_core_transition(action: str) -> None:
    """Test runner drives only a disposable Docker fixture, never Production."""
    import subprocess
    assert action in {"mark-delivering", "complete-after-dav-readback"}
    script = (
        "import json,os;from urllib.request import Request,urlopen;"
        "url='http://127.0.0.1:8080/fixture/" + action + "';"
        "request=Request(url,method='POST',headers={'X-API-Key':os.environ['MOCK_CORE_TOKEN']});"
        "response=urlopen(request,timeout=20);assert response.status==200;"
        "assert next(iter(json.load(response).values())) is True"
    )
    subprocess.run(
        ["docker", "exec", "downloader-test-core", "python", "-c", script],
        check=True, capture_output=True, text=True, timeout=30,
    )


def verify_disposable_dav_fixture() -> str:
    """Create, upload, and re-read bytes at the route selected by the UI."""
    import base64
    import hashlib
    from urllib.request import Request, urlopen

    data = b"%PDF-1.4\n" + b"Verified disposable Nextcloud fixture\n"
    data += b"X" * (13264 - len(data))
    authorization = "Basic " + base64.b64encode(
        ("alice:" + os.environ["NEXTCLOUD_APP_PASSWORD"]).encode()
    ).decode()
    directory = (BASE + "/remote.php/dav/files/alice/Downloads/"
                 "Direct%20files/ci-first-use-user-job/")
    with urlopen(Request(
        directory, headers={"Authorization": authorization}, method="MKCOL"
    ), timeout=25) as response:
        assert response.status == 201
    with urlopen(Request(
        directory + "dummy.pdf", data=data, method="PUT",
        headers={"Authorization": authorization, "Content-Type": "application/pdf"},
    ), timeout=25) as response:
        assert response.status in (201, 204)
    with urlopen(Request(
        directory + "dummy.pdf", headers={"Authorization": authorization}, method="GET"
    ), timeout=25) as response:
        actual = response.read()
    assert len(actual) == 13264
    assert hashlib.sha256(actual).digest() == hashlib.sha256(data).digest()
    assert actual == data
    # Obtain the real Nextcloud ID, not a guessed mock ID or filename selector.
    from xml.etree import ElementTree
    with urlopen(Request(
        directory + "dummy.pdf", method="PROPFIND",
        data=b'<d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns"><d:prop><oc:fileid/></d:prop></d:propfind>',
        headers={"Authorization": authorization, "Depth": "0", "Content-Type": "application/xml"},
    ), timeout=25) as response:
        assert response.status == 207
        file_id = ElementTree.fromstring(response.read()).findtext(".//{http://owncloud.org/ns}fileid")
    assert file_id and file_id.isdecimal() and len(file_id) <= 32
    return file_id



def check_real_native_job_journey(page) -> str:
    """One real UI POST -> signed ExApp -> mock Core state -> native progress.

    The fixture does not actually download remote media or perform a HEAD.
    Metadata, submission and status polling traverse the real installed
    Nextcloud AppAPI and ExApp, reaching a deterministic mock Core.
    """

    page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
    trigger = page.locator("#downloader-topbar-progress .dl-trigger")
    expect(trigger).to_be_visible(timeout=25_000)

    def metadata_response(response):
        return response.url.endswith("/user/api/direct-metadata") and response.request.method == "POST"

    try:
        trigger.click()
        page.locator("#downloader-header-popover .dl-popover-add").click()
        dialog = page.locator("dialog.dl-link-dialog")
        expect(dialog).to_be_visible()
        source = dialog.get_by_role("textbox", name="Source link")
        # No Playwright route interception: the actual signed ExApp proxy
        # must forward both requests with its server-only Core API key.
        with page.expect_response(metadata_response, timeout=30_000) as denied_file:
            source.fill("https://example.test/not-a-file.pdf")
        assert denied_file.value.status == 200
        expect(dialog.get_by_text("Not a direct file", exact=True)).to_be_visible()
        expect(dialog.get_by_role("button", name="Download", exact=True)).to_be_hidden()
        with page.expect_response(metadata_response, timeout=30_000) as verified_file:
            source.fill("https://example.test/dummy.pdf")
        assert verified_file.value.status == 200
        assert verified_file.value.json() == {
            "filename": "dummy.pdf", "mime": "application/pdf", "size": 13264,
        }
        expect(dialog.get_by_text("Name: dummy.pdf", exact=True)).to_be_visible()
        expect(dialog.get_by_text("Type: application/pdf", exact=True)).to_be_visible()
        expect(dialog.get_by_text("Size: 13.0 KiB", exact=True)).to_be_visible()
        expect(dialog.locator(".dl-detect-status")).to_be_hidden()
        capture(page, "17-signed-direct-metadata.png")
        print("Real Chromium: signed direct metadata route and HTML rejection PASS", flush=True)
        download = dialog.get_by_role("button", name="Download", exact=True)
        expect(download).to_be_enabled(timeout=20_000)
        with page.expect_response(
            lambda response: response.url.endswith("/user/api/jobs")
            and response.request.method == "POST", timeout=45_000
        ) as accepted:
            download.click()
        assert accepted.value.status == 202
        queued = accepted.value.json()
        assert queued["id"] == "ci-first-use-user-job"
        assert queued["status"] == "queued"
        expect(dialog).to_have_count(0)
        header = page.locator("#downloader-topbar-progress")
        expect(header).to_contain_text("Queued", timeout=25_000)
        capture(page, "14-native-real-job-queued.png")

        fixture_core_transition("mark-delivering")
        expect(header).to_contain_text("Delivering to your destination", timeout=25_000)
        capture(page, "15-native-real-job-delivering.png")

        # Core cannot claim verification until the actual owner-scoped DAV
        # bytes are read back from the disposable Nextcloud server.
        file_id = verify_disposable_dav_fixture()
        fixture_core_transition("complete-after-dav-readback")
        expect(header).to_contain_text("Delivered", timeout=25_000)
        capture(page, "16-native-real-job-completed.png")
        print("Real Chromium: signed UI submit -> queued -> delivering -> verified DAV completion PASS", flush=True)
        return file_id
    finally:
        if page.locator("dialog.dl-link-dialog").count():
            page.keyboard.press("Escape")


def check_provenance_date_localization(page, file_id: str) -> None:
    """Real Files details/sidebar UI; synthetic read-only provenance response."""
    import subprocess
    from urllib.parse import parse_qs, urlencode, urlsplit

    command = ["docker", "exec", "--user", "www-data", "downloader-appapi-nextcloud",
               "php", "occ", "user:setting", "alice", "core", "locale"]

    def occ(*args):
        return subprocess.run(command + list(args), capture_output=True, text=True,
                              check=True, timeout=35).stdout.strip()

    prior = occ("--default-value=__missing__")
    pattern = "**/user/api/provenance?*"
    instant = "2024-10-27T13:05:00.000Z"
    record = {"file_id": file_id, "owner_id": "alice", "job_id": "ci-first-use-user-job",
              "source_url": "https://example.test/dummy.pdf", "engine": "generic",
              "filename": "dummy.pdf", "created_at": instant}
    seen = []

    def fixture(route):
        assert route.request.method == "GET"
        assert parse_qs(urlsplit(route.request.url).query) == {"file_id": [file_id]}
        seen.append(record["created_at"])
        route.fulfill(json=record)

    page.route(pattern, fixture)
    try:
        cases = (("en_US", instant), ("de_DE", instant),
                 ("de_DE", "2024-10-27T13:06:00.000Z"), ("de_DE", None))
        rendered = []
        for index, (locale, timestamp) in enumerate(cases):
            occ(locale)
            assert occ() == locale
            record["created_at"] = timestamp
            before = len(seen)
            query = urlencode({"dir": "/Downloads/Direct files/ci-first-use-user-job",
                               "forceLanguage": "en"})
            response = page.goto(BASE + "/index.php/apps/files/?" + query,
                                 wait_until="domcontentloaded")
            assert response and response.status == 200
            assert page.evaluate("() => OC.getLocale()").replace("-", "_") == locale
            # Nextcloud 35.0.2 FileEntry.vue / FileEntryActions.vue expose
            # these stable row and action IDs. Use the actual Details action:
            # direct opendetails navigation did not mount the sidebar in CI.
            row = page.locator(f'[data-cy-files-list-row-fileid="{file_id}"]')
            expect(row).to_be_visible(timeout=25_000)
            expect(row).to_have_attribute("data-cy-files-list-row-name", "dummy.pdf")
            row.locator("button.action-item__menutoggle").click()
            action = page.locator('[data-cy-files-list-row-action="details"]')
            expect(action).to_be_visible()
            action.click()
            sidebar = page.locator("#app-sidebar-vue")
            expect(sidebar).to_be_visible(timeout=25_000)
            tab = sidebar.locator("#tab-button-downloader_bridge-provenance")
            expect(tab).to_be_visible(timeout=25_000)
            expect(tab).to_have_accessible_name("Downloads")
            tab.click()
            panel = sidebar.locator("downloader_bridge-provenance-tab")
            expect(panel.get_by_role("heading", name="Original download source")).to_be_visible(timeout=25_000)
            expect(panel.locator("dd").first).to_have_text("dummy.pdf")
            date = panel.locator("dt").filter(has_text="Downloaded on").locator("xpath=following-sibling::dd[1]")
            expected = "Date unavailable" if timestamp is None else page.evaluate(
                "([value, region]) => new Date(value).toLocaleString(region)", [timestamp, locale.replace("_", "-")])
            expect(date).to_have_text(expected)
            assert len(seen) > before and seen[-1] == timestamp
            rendered.append(date.inner_text())
            capture(page, f"provenance-date-{index}-{locale}.png")
            print("Real Files provenance date:", locale, expected, "PASS", flush=True)
        assert rendered[1] != rendered[2], "Same-day provenance time must remain visible"
    finally:
        page.unroute(pattern, fixture)
        if prior == "__missing__":
            occ("--delete")
        else:
            occ(prior)
        assert occ("--default-value=__missing__") == prior
    print("Real Chromium: native Files provenance sidebar date/time, invalid fallback and locale restoration PASS", flush=True)


def configure_disposable_appearance(*, dark: bool, arabic: bool) -> None:
    """Use Nextcloud 35's supported server settings, not synthetic CSS/dir."""
    import subprocess

    app = "downloader-appapi-nextcloud"
    settings = (("enforce_theme", "dark" if dark else None),
                ("force_language", "ar" if arabic else None))
    for name, value in settings:
        action = ["config:system:set", name, "--value=" + value] if value else [
            "config:system:delete", name
        ]
        subprocess.run(
            ["docker", "exec", "--user", "www-data", app, "php", "occ", *action],
            check=True, capture_output=True, text=True, timeout=35,
        )
    # Read only the non-secret effective language setting. Nextcloud may
    # load additional *.config.php files that override config.php; the
    # normal CLI write succeeding is not evidence that the effective value
    # reaches the web app. Do not dump system config or other credentials.
    system_language = subprocess.run(
        ["docker", "exec", "--user", "www-data", app, "php", "occ",
         "config:system:get", "force_language"],
        check=False, capture_output=True, text=True, timeout=35,
    )
    effective = system_language.stdout.strip() if system_language.returncode == 0 else None
    print("Nextcloud effective force_language: "
          + ("ar" if effective == "ar" else "missing-or-unexpected"), flush=True)
    assert effective == ("ar" if arabic else None), (
        "Effective system language diverged from the test configuration",
        "expected Arabic" if arabic else "expected unforced default",
        "ar" if effective == "ar" else "missing-or-unexpected",
    )
    if arabic:
        # Nextcloud validates a requested language against its installed
        # JSON catalog, not just against the force_language config value.
        # Report only presence, never dump environment or config values.
        for catalog in ("core", "lib"):
            check = subprocess.run(
                ["docker", "exec", app, "sh", "-c",
                 "test -f /var/www/html/" + catalog + "/l10n/ar.json"],
                check=False, capture_output=True, text=True, timeout=35,
            )
            print("Nextcloud " + catalog + " Arabic catalog: "
                  + ("present" if check.returncode == 0 else "missing"),
                  flush=True)
    # Use the documented real Nextcloud per-user locale setting as well.
    # That setting is read for signed-in users independently of the global
    # default/force language; never simulate RTL by editing the DOM.
    subprocess.run(
        ["docker", "exec", "--user", "www-data", app, "php", "occ",
         "user:setting", "alice", "core", "lang", "ar" if arabic else "en"],
        check=True, capture_output=True, text=True, timeout=35,
    )
    value = subprocess.run(
        ["docker", "exec", "--user", "www-data", app, "php", "occ",
         "user:setting", "alice", "core", "lang"],
        check=True, capture_output=True, text=True, timeout=35,
    ).stdout.strip()
    assert value == ("ar" if arabic else "en"), (
        "Nextcloud did not persist the requested user language", value
    )
    # The disposable Apache PHP process can cache system config across
    # requests; reload the same temporary container and preserve its volume.
    import time
    from urllib.request import urlopen
    subprocess.run(
        ["docker", "restart", app],
        check=True, capture_output=True, text=True, timeout=65,
    )
    for attempt in range(40):
        try:
            with urlopen(BASE + "/status.php", timeout=3) as response:
                if response.status == 200:
                    break
        except Exception:
            pass
        time.sleep(1)
    else:
        raise AssertionError("Disposable Nextcloud did not restart after appearance update")



def check_unified_search_localization(page) -> None:
    """Exercise the actual Nextcloud unified-search UI under the user's Hebrew locale."""
    import subprocess

    app = "downloader-appapi-nextcloud"
    def occ(*args: str) -> str:
        result = subprocess.run(
            ["docker", "exec", "--user", "www-data", app, "php", "occ", *args],
            check=True, capture_output=True, text=True, timeout=35,
        )
        return result.stdout.strip()

    original_language = occ("user:setting", "alice", "core", "lang")
    try:
        # Set only the disposable user's locale. Nextcloud 35's core Hebrew
        # catalog is absent, but the installed Downloader app has its Hebrew
        # catalog; this verifies provider IL10N using the actual user locale.
        occ("user:setting", "alice", "core", "lang", "he")
        page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
        search_responses = []
        def capture_search_response(response):
            if "search" not in response.url.lower():
                return
            item = [response.status, response.url]
            if "/providers/downloader_bridge_jobs/search" in response.url:
                try:
                    item.append(response.text()[:1800])
                except Exception as error:
                    item.append(type(error).__name__)
            search_responses.append(tuple(item))
        page.on("response", capture_search_response)
        search = page.get_by_role("combobox", name="Apps, files, messages, and more")
        expect(search).to_be_visible(timeout=25_000)
        search.fill("dummy.pdf")
        panel = page.locator("#unified-search-results")
        expect(panel).to_be_visible(timeout=20_000)
        print("Unified search Hebrew probe panel:", panel.inner_text()[:2500].replace("\\n", " | "), flush=True)
        downloads = panel.get_by_role("heading", name="הורדות")
        expect(downloads).to_be_visible(timeout=25_000)
        result = panel.locator('a[href*="/apps/downloader_bridge/library?job=ci-first-use-user-job"]')
        try:
            expect(result).to_have_count(1, timeout=25_000)
        except Exception:
            print("Unified search settled probe:", panel.inner_text()[:2500].replace("\\n", " | "), flush=True)
            print("Unified search HTTP responses:", search_responses[-30:], flush=True)
            raise
        expect(result).to_contain_text("הושלמה")
        expect(result).to_contain_text("generic")
        print("Real Chromium: Hebrew unified-search provider heading and completed metadata render in actual search UI PASS", flush=True)
        capture(page, "26-unified-search-hebrew.png")

        # The provider must match both the original raw status and the translated label.
        search.fill("הושלמה")
        expect(panel.locator('a[href*="/apps/downloader_bridge/library?job=ci-first-use-user-job"]')).to_have_count(1, timeout=25_000)
        print("Real Chromium: Hebrew localized status term finds native unified-search result PASS", flush=True)
        search.fill("")
        page.keyboard.press("Escape")
    finally:
        occ("user:setting", "alice", "core", "lang", original_language)


def check_settings_load_failure(page) -> None:
    """Distinguish a failed initial read from a failed write; no settings mutations."""
    import json

    catalog = json.loads((Path(__file__).resolve().parents[1] /
                          "bridge/l10n/he.json").read_text(encoding="utf-8"))["translations"]
    pattern = "**/user/api/settings"
    settings_url = BASE + "/index.php/settings/user/downloader"
    for language in ("en", "he"):
        labels = catalog if language == "he" else {}
        for payload, expected in (
            ({}, labels.get("Could not load settings.", "Could not load settings.")),
            ({"detail": "Synthetic read failure"}, "Synthetic read failure"),
        ):
            reads = []
            writes = []

            def fail_read(route):
                if route.request.method == "GET":
                    reads.append(True)
                    route.fulfill(status=503, json=payload)
                else:
                    writes.append(route.request.method)
                    route.abort()

            page.route(pattern, fail_read)
            try:
                page.goto(settings_url + "?forceLanguage=" + language,
                          wait_until="domcontentloaded")
                root = page.locator("#downloader-settings-app")
                status = root.locator(".downloader-save-status")
                expect(status).to_contain_text(expected, timeout=30_000)
                expect(status).not_to_contain_text(labels.get(
                    "Could not save settings.", "Could not save settings."))
                expect(root.get_by_label(labels.get(
                    "Notify me if a download fails", "Notify me if a download fails"))).to_have_count(0)
                assert reads and not writes, "Initial read failure unexpectedly wrote settings"
                capture(page, f"settings-load-failure-{language}-{'detail' if payload else 'fallback'}.png")
                page.goto(BASE + "/index.php/apps/downloader_bridge/library",
                          wait_until="domcontentloaded")
                assert not writes
            finally:
                page.unroute(pattern, fail_read)
    # Return to the real signed settings API with no synthetic responses.
    page.goto(settings_url + "?forceLanguage=en", wait_until="domcontentloaded")
    expect(page.locator("#downloader-settings-app").get_by_label(
        "Notify me if a download fails")).to_be_visible(timeout=30_000)
    print("Real Chromium: four initial settings read failures distinguish load/save, no writes, real form recovery PASS", flush=True)


def check_settings_http_failure(page) -> None:
    """Exercise the actual bundled settings UI with synthetic failed writes.

    A route intercepts only the test user's PUT; the signed GET reconciliation
    remains real. No settings are written by this test, and no locale is spoofed.
    """
    import json

    catalog = json.loads((Path(__file__).resolve().parents[1] /
                          "bridge/l10n/he.json").read_text(encoding="utf-8"))["translations"]
    settings_url = BASE + "/index.php/settings/user/downloader"
    pattern = "**/user/api/settings"
    for language in ("en", "he"):
        labels = catalog if language == "he" else {}
        for payload, expected in (
            ({}, labels.get("Could not save settings.", "Could not save settings.")),
            ({"detail": "Synthetic server detail"}, "Synthetic server detail"),
        ):
            page.goto(settings_url + "?forceLanguage=" + language,
                      wait_until="domcontentloaded")
            root = page.locator("#downloader-settings-app")
            checkbox_label = "Notify me if a download fails"
            control = root.get_by_label(labels.get(checkbox_label, checkbox_label))
            expect(control).to_be_visible(timeout=30_000)
            original = control.is_checked()
            intercepted = []

            def fail_write(route):
                if route.request.method == "PUT":
                    intercepted.append(True)
                    route.fulfill(status=503, json=payload)
                else:
                    route.continue_()

            page.route(pattern, fail_write)
            try:
                with page.expect_response(
                    lambda response: response.url.endswith("/user/api/settings")
                    and response.request.method == "GET", timeout=30_000
                ) as readback:
                    control.set_checked(not original)
                # Reconciliation reads through the real signed AppAPI gateway:
                # only the failing PUT is synthetic.
                assert readback.value.status == 200
                assert readback.value.json()["notify_failed"] == original
                status = root.locator(".downloader-save-status")
                expect(status).to_contain_text(expected, timeout=30_000)
                expect(root.get_by_role("button", name=labels.get(
                    "Retry saving", "Retry saving"))).to_be_visible()
                assert len(intercepted) == 1, "Expected exactly one failed settings PUT"
                capture(page, f"settings-http-failure-{language}-{'detail' if payload else 'fallback'}.png")
                print(f"Settings HTTP failure {language}: {'detail' if payload else 'fallback'}; signed readback unchanged PASS", flush=True)
                # Navigate away with the intercept still active to discard local
                # pending edits. Do not rely on forceLanguage settings reload:
                # Nextcloud can change the selected settings section on reload.
                page.goto(BASE + "/index.php/apps/downloader_bridge/library",
                          wait_until="domcontentloaded")
                assert len(intercepted) == 1, "Unexpected settings PUT on navigation"
            finally:
                page.unroute(pattern, fail_write)

    print("Real Chromium: English/Hebrew settings HTTP error fallback and server detail PASS", flush=True)


def check_hebrew_native_catalog(page) -> None:
    """Real installed app translation via Nextcloud's documented forceLanguage.

    Nextcloud 35.0.2 does not ship the stock core Hebrew catalog. This checks
    the native app's actual rendered Hebrew text independently of global
    shell locale; the separate Arabic test proves genuine RTL geometry.
    No DOM attribute or translation function is overridden.
    """
    import json

    catalog = json.loads((Path(__file__).resolve().parents[1] /
                          "bridge/l10n/he.json").read_text(encoding="utf-8"))["translations"]
    response = page.goto(BASE + "/index.php/apps/downloader_bridge/library?forceLanguage=he",
                         wait_until="domcontentloaded")
    assert response and response.status == 200
    root = page.locator("#downloader-library-app")
    expect(root.locator(".library-controls")).to_be_visible(timeout=25_000)
    expect(root.locator("h1")).to_have_text(catalog["My downloads"])
    expect(root.locator(".library-controls input")).to_have_attribute(
        "aria-label", catalog["Search by filename or source link"])
    expect(root.get_by_role("button", name=catalog["Clear history"])).to_be_visible()
    capture(page, "24-library-hebrew-catalog.png")
    trigger = page.locator("#downloader-topbar-progress .dl-trigger")
    expect(trigger).to_be_visible(timeout=25_000)
    trigger.click()
    page.locator("#downloader-header-popover .dl-popover-add").click()
    dialog = page.locator("dialog.dl-link-dialog")
    expect(dialog).to_be_visible()
    expect(dialog).to_have_attribute("aria-label", catalog["Download link"])
    source = dialog.locator("input[autocomplete='url']")
    expect(source).to_have_attribute("aria-label", catalog["Source link"])
    source.fill("not a valid URL")
    expect(dialog.locator(".dl-detect-status")).to_have_text(
        catalog["Paste a valid HTTP(S) link or magnet URI."])
    capture(page, "25-link-dialog-hebrew-catalog.png")
    page.keyboard.press("Escape")
    print("Real Nextcloud native Hebrew catalog: Library and Link dialog render translated labels and validation PASS", flush=True)

    # A translated form must use that same label when a write fails.
    # Only the PUT is synthetic; signed reconciliation GET remains real.
    page.goto(BASE + "/index.php/settings/user/downloader?forceLanguage=he",
              wait_until="domcontentloaded")
    settings = page.locator("#downloader-settings-app")
    field_name = catalog["Notify me if a download fails"]
    control = settings.get_by_label(field_name)
    expect(control).to_be_visible(timeout=30_000)
    original = control.is_checked()
    pattern = "**/user/api/settings"
    writes = []

    def fail_settings_write(route):
        if route.request.method == "PUT":
            writes.append(True)
            route.fulfill(status=503, json={"detail": "Synthetic settings error"})
        else:
            route.continue_()

    page.route(pattern, fail_settings_write)
    try:
        with page.expect_response(
            lambda response: response.url.endswith("/user/api/settings")
            and response.request.method == "GET", timeout=30_000
        ) as readback:
            control.set_checked(not original)
        assert readback.value.status == 200
        assert readback.value.json()["notify_failed"] == original
        status = settings.locator(".downloader-save-status")
        expect(status).to_contain_text(catalog["Not saved: {fields}"].replace("{fields}", field_name))
        expect(status).not_to_contain_text("notify_failed")
        expect(settings.get_by_role("button", name=catalog["Retry saving"])).to_be_visible()
        assert len(writes) == 1
        capture(page, "settings-hebrew-reconciliation-label.png")
        page.goto(BASE + "/index.php/apps/downloader_bridge/library",
                  wait_until="domcontentloaded")
        assert len(writes) == 1
    finally:
        page.unroute(pattern, fail_settings_write)
    print("Real Chromium: Hebrew settings reconciliation uses translated field label, signed value unchanged PASS", flush=True)



def check_progress_localization(page) -> None:
    """Live native rendering: regional preference is real, job bytes are fixtures.

    Locale is independent of translated app language. Change only synthetic
    Alice's regional preference using supported occ, then restore it exactly.
    No stock Hebrew shell configuration or simulated locale/DOM attributes.
    """
    import json
    import re
    import subprocess

    catalog = json.loads((Path(__file__).resolve().parents[1] /
                          "bridge/l10n/he.json").read_text(encoding="utf-8"))["translations"]

    pattern = re.compile(r"/user/api/(?:library|jobs)\?")
    manifest_pattern = "**/user/api/torrent-manifest"
    job = {
        "id": "fixture-localized-progress", "url": "https://example.org/progress.mp4",
        "status": "downloading", "engine": "yt-dlp", "output_files": [],
        "progress": {"percent": 62.2, "speed_bytes_per_second": 3145728},
    }

    recording = {"id": "fixture-dashboard-recording", "url": "https://example.test/recording",
                 "status": "downloading", "engine": "streamlink", "can_stop": True,
                 "stop_requested": False, "output_files": [], "progress": {}}
    show_recording = False
    stop_calls = []
    stop_pattern = "**/user/api/jobs/fixture-dashboard-recording/stop"

    def stop_recording(route):
        assert route.request.method == "POST"
        assert show_recording and recording["can_stop"] and not recording["stop_requested"]
        stop_calls.append(True)
        recording.update(can_stop=False, stop_requested=True)
        route.fulfill(json=recording)

    def fixture(route):
        if route.request.method != "GET":
            route.continue_()
        elif "/user/api/library?" in route.request.url:
            route.fulfill(json={"jobs": [job], "next_offset": None})
        else:
            route.fulfill(json=[recording if show_recording else job])

    def manifest(route):
        route.fulfill(json={"files": [{"index": 1, "path": "Album/progress.mp3",
                                      "name": "progress.mp3", "size_bytes": 1572864}]})

    command = ["docker", "exec", "--user", "www-data", "downloader-appapi-nextcloud",
               "php", "occ", "user:setting", "alice", "core", "locale"]
    def occ(*args, check=True):
        return subprocess.run(command + list(args), capture_output=True, text=True,
                              check=check, timeout=35)
    prior = occ("--default-value=__missing__").stdout.strip()
    def layout(*args):
        return subprocess.run(["docker", "exec", "--user", "www-data", "downloader-appapi-nextcloud",
                              "php", "occ", "user:setting", "alice", "dashboard", "layout"] + list(args),
                              capture_output=True, text=True, check=True, timeout=35)
    prior_layout = layout("--default-value=__missing__").stdout.strip()
    page.route(pattern, fixture)
    page.route(manifest_pattern, manifest)
    page.route(stop_pattern, stop_recording)
    try:
        cases = (
            ("en", "en_US", "Downloading 62% · 3.0 MB/s", "Downloading · 3.0 MB/s", "62%", "1.5 MiB"),
            ("he", "en_US", "בהורדה 62% · 3.0 מ״ב לשנייה", "בהורדה · 3.0 מ״ב לשנייה", "62%", "1.5 MiB"),
            ("en", "de_DE", "Downloading 62\u00a0% · 3,0 MB/s", "Downloading · 3,0 MB/s", "62\u00a0%", "1,5 MiB"),
        )
        cases += (("en", "ar_EG", "Downloading ٦٢٪\u061c · ٣٫٠ MB/s", "Downloading · ٣٫٠ MB/s", "٦٢٪\u061c", "١٫٥ MiB"),)
        for language, locale, full, bubble, percent, size in cases:
            occ(locale)
            assert occ().stdout.strip() == locale
            response = page.goto(BASE + "/index.php/apps/downloader_bridge/library?forceLanguage=" + language,
                                 wait_until="domcontentloaded")
            assert response and response.status == 200
            row = page.locator('#downloader-library-app .library-row[data-job-id="fixture-localized-progress"]')
            expect(row.locator(".library-status")).to_have_text(full, timeout=25_000)
            expect(row.locator(".library-status")).to_have_attribute("title", full)
            observed = page.evaluate("() => OC.getLocale()")
            assert observed.replace("-", "_") == locale, (observed, locale)
            trigger = page.locator("#downloader-topbar-progress .dl-trigger")
            expect(trigger).to_be_visible(timeout=25_000)
            trigger.click()
            popover = page.locator("#downloader-header-popover")
            expect(popover).to_be_visible()
            header_row = popover.locator('.dl-job[data-job-id="fixture-localized-progress"]')
            expect(header_row.locator(".dl-job-state")).to_have_text(bubble)
            expect(header_row.locator(".dl-job-state")).to_have_attribute("title", full)
            expect(header_row.locator(".dl-job-pct")).to_have_text(percent)
            capture(page, "progress-localization-" + language + "-" + locale + ".png")
            popover.locator(".dl-popover-add").click()
            dialog = page.locator("dialog.dl-link-dialog")
            expect(dialog).to_be_visible()
            dialog.locator("input[autocomplete='url']").fill(
                "magnet:?xt=urn:btih:0123456789012345678901234567890123456789")
            picker = dialog.locator(".dl-torrent-picker")
            expect(picker).to_be_visible(timeout=20_000)
            expect(picker.locator(".dl-torrent-file").first).to_contain_text(size)
            expect(picker.locator(".dl-picker-count")).to_contain_text(size)
            expect(picker.locator(".dl-torrent-folder-size").first).to_contain_text(size)
            capture(page, "picker-localization-" + language + "-" + locale + ".png")
            page.keyboard.press("Escape")
            response = page.goto(BASE + "/index.php/apps/dashboard/?forceLanguage=" + language,
                                 wait_until="domcontentloaded")
            assert response and response.status == 200
            assert page.evaluate("() => OC.getLocale()").replace("-", "_") == locale
            def dashboard_state():
                return page.evaluate("""() => {
                    const read = key => {
                        const node = document.getElementById('initial-state-dashboard-' + key);
                        return node ? JSON.parse(atob(node.value)) : null;
                    };
                    const panels = read('panels');
                    return {layout: read('layout'),
                            listed: panels ? Object.values(panels).some(p => p.id === 'downloader_bridge') : null,
                            registrationAPI: typeof window.OCA?.Dashboard?.register,
                            mounted: !!document.querySelector('.downloader-dashboard-content')};
                }""")
            before = dashboard_state()
            print("Dashboard runtime before:", before, flush=True)
            assert before["listed"] is True, before
            if "downloader_bridge" not in before["layout"]:
                layout(",".join([*before["layout"], "downloader_bridge"]))
                page.reload(wait_until="domcontentloaded")
            after = dashboard_state()
            print("Dashboard runtime enabled:", after, flush=True)
            assert "downloader_bridge" in after["layout"], after
            widget = page.locator(".downloader-dashboard-content")
            expect(widget).to_be_visible(timeout=25_000)
            print("Dashboard runtime callback mounted:", dashboard_state(), flush=True)
            dashboard_row = widget.locator('.job-row[data-job-id="fixture-localized-progress"]')
            expect(dashboard_row.locator(".job-card-state")).to_have_text(full, timeout=25_000)
            expect(dashboard_row.locator(".job-card-state")).to_have_attribute("title", full)
            capture(page, "dashboard-localization-" + language + "-" + locale + ".png")
            dashboard_row.locator(".job-card-title").click()
            details = page.locator("dialog.downloader-widget-dialog")
            expect(details).to_be_visible()
            expect(details.locator("p").first).to_have_text(full)
            capture(page, "dashboard-detail-localization-" + language + "-" + locale + ".png")
            print("Real Dashboard numeric rendering:", language, observed, dashboard_row.locator(".job-card-state").inner_text(), "PASS", flush=True)
            details.locator(".job-modal-actions button").click()
            expect(details).to_have_count(0)
            print("Real native numeric rendering:", language, observed, full, size, "PASS", flush=True)
            # Recording uses the same mounted Dashboard, but a separate
            # synthetic job and Stop response. No provider or backend write.
            if (language, locale) in (("en", "en_US"), ("he", "en_US")):
                def label(key):
                    return catalog[key] if language == "he" else key

                recording.update(can_stop=True, stop_requested=False)
                show_recording = True
                before_stops = len(stop_calls)
                recording_row = widget.locator('.job-row[data-job-id="fixture-dashboard-recording"]')
                state = recording_row.locator(".job-card-state")
                expect(state).to_have_text(label("Recording"), timeout=15_000)
                expect(state).to_have_attribute("title", label("Recording"))
                expect(recording_row.locator("progress")).not_to_have_attribute("value", re.compile(".*"))
                stop = recording_row.get_by_role("button", name=label("Stop recording"), exact=True)
                expect(stop).to_be_enabled()
                recording_row.locator(".job-menu summary").click()
                expect(recording_row.get_by_role("button", name=label("Cancel download"), exact=True)).to_be_visible()
                recording_row.locator(".job-menu summary").click()
                capture(page, f"dashboard-recording-{language}.png")
                with page.expect_response(lambda r: r.url.endswith("/fixture-dashboard-recording/stop")
                                          and r.request.method == "POST") as result:
                    stop.click()
                assert result.value.status == 200 and len(stop_calls) == before_stops + 1
                expect(state).to_have_text(label("Finalizing recording…"), timeout=20_000)
                expect(state).to_have_attribute("title", label("Finalizing recording…"))
                expect(recording_row.get_by_role("button", name=label("Stop recording"), exact=True)).to_have_count(0)
                recording_row.locator(".job-card-title").click()
                expect(details.locator("p").first).to_have_text(label("Finalizing recording…"))
                capture(page, f"dashboard-recording-finalizing-{language}.png")
                details.locator(".job-modal-actions button").click()
                expect(details).to_have_count(0)
                print("Real Dashboard recording localization:", language, label("Recording"),
                      label("Stop recording"), label("Cancel download"),
                      label("Finalizing recording…"), "PASS", flush=True)
                show_recording = False
        assert len(stop_calls) == 2
    finally:
        page.unroute(stop_pattern, stop_recording)
        page.unroute(pattern, fixture)
        page.unroute(manifest_pattern, manifest)
        if prior == "__missing__":
            occ("--delete")
        else:
            occ(prior)
        assert occ("--default-value=__missing__").stdout.strip() == prior
        if prior_layout == "__missing__":
            layout("--delete")
        else:
            layout(prior_layout)
        assert layout("--default-value=__missing__").stdout.strip() == prior_layout
    page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
    print("Real Chromium: four native language/locale combinations, localized progress/bytes and picker totals, preference restored PASS", flush=True)


def check_mobile_rtl_and_theme(page) -> None:
    page.set_viewport_size({"width": 390, "height": 844})
    response = page.goto(BASE + "/index.php/apps/downloader_bridge/library", wait_until="domcontentloaded")
    assert response and response.status < 400, "Native Library did not open"
    expect(page.locator("#downloader-library-app .library-list")).to_be_visible(timeout=25_000)

    # Switch through real Nextcloud config and a full page load rather than
    # setting the DOM dir attribute or fake theme variables in JavaScript.
    try:
        configure_disposable_appearance(dark=False, arabic=True)
        # Nextcloud chooses the signed-in user's language when a session is
        # established. A simple reload can keep the original English locale.
        page.context.clear_cookies()
        login(page)
        # Determine whether Nextcloud itself, before Downloader Bridge's
        # Library loads, has activated the stored Arabic preference.
        platform_locale = page.evaluate("""() => ({
            htmlLanguage: document.documentElement.lang,
            htmlDirection: getComputedStyle(document.documentElement).direction,
            nextcloudLanguage: window.OC?.getLanguage?.() ?? null,
        })""")
        print("Stock Nextcloud Files locale after actual Arabic configuration: "
              + str(platform_locale), flush=True)
        page.goto(BASE + "/index.php/apps/downloader_bridge/library", wait_until="domcontentloaded")
        expect(page.locator("#downloader-library-app .library-list")).to_be_visible(timeout=25_000)
        appearance = page.evaluate("""() => ({
            language: document.documentElement.lang,
            attributeDirection: document.documentElement.getAttribute('dir'),
            htmlDirection: getComputedStyle(document.documentElement).direction,
            bodyDirection: getComputedStyle(document.body).direction,
            appDirection: getComputedStyle(document.querySelector('#downloader-library-app')).direction,
            nextcloudLanguage: window.OC?.getLanguage?.() ?? null,
            nextcloudLocale: window.OC?.getLocale?.() ?? null,
        })""")
        assert appearance["language"].lower().startswith("ar"), (
            "Nextcloud did not apply Arabic language", appearance
        )
        assert "rtl" in {appearance["attributeDirection"], appearance["htmlDirection"],
                         appearance["bodyDirection"], appearance["appDirection"]}, (
            "Genuine Arabic Nextcloud locale did not produce RTL", appearance
        )
        in_viewport(page, "#downloader-library-app h1")
        # Nextcloud 35 currently exposes the theme via its computed CSS
        # variables rather than a guaranteed theme--dark HTML class.
        # Capture the real light value before toggling the server setting.
        theme_js = """() => ['html','body','#body-user','#content','#downloader-library-app'].map(selector => {
            const el=document.querySelector(selector);
            if(!el)return [selector, null];
            const style=getComputedStyle(el);
            const before=getComputedStyle(el,'::before');
            return [selector, [style.backgroundColor,style.backgroundImage,style.color,
                style.getPropertyValue('--color-primary-element').trim(),
                style.getPropertyValue('--color-main-text').trim(),
                before.backgroundColor,before.backgroundImage]];
        })"""
        light_theme = page.evaluate(theme_js)
        capture(page, "05-library-mobile-rtl.png")

        configure_disposable_appearance(dark=True, arabic=True)
        page.context.clear_cookies()
        login(page)
        page.goto(BASE + "/index.php/apps/downloader_bridge/library", wait_until="domcontentloaded")
        expect(page.locator("#downloader-library-app .library-list")).to_be_visible(timeout=25_000)
        computed_direction = page.locator("#downloader-library-app").evaluate(
            "(element) => getComputedStyle(element).direction"
        )
        assert computed_direction == "rtl", "Dark theme lost genuine Arabic RTL in Library"
        dark_theme = page.evaluate(theme_js)
        changes = [(a[0],a[1],b[1]) for a,b in zip(light_theme,dark_theme)
                   if a[1] is not None and b[1] is not None and a[1] != b[1]]
        assert changes, (
            "No real computed Nextcloud background, foreground or accent style changed",
            light_theme, dark_theme,
        )
        print("Nextcloud real light-to-dark computed style transition: "
              + ", ".join(item[0] for item in changes), flush=True)
        contrast = page.locator("#downloader-library-app").evaluate(
            "(element) => getComputedStyle(element).color"
        )
        assert contrast, "Native Library has no text color in Nextcloud dark mode"
        capture(page, "06-library-mobile-rtl-dark.png")

        page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
        trigger = page.locator("#downloader-topbar-progress .dl-trigger")
        expect(trigger).to_be_visible(timeout=25_000)
        trigger.click()
        page.locator("#downloader-header-popover .dl-popover-add").click()
        expect(page.locator("dialog.dl-link-dialog")).to_be_visible()
        in_viewport(page, "dialog.dl-link-dialog")
        in_viewport(page, "dialog.dl-link-dialog input[aria-label='Source link']")
        capture(page, "07-link-dialog-mobile-rtl.png")
        # Use the real Nextcloud RTL shell, with a deterministic manifest.
        def rtl_manifest(route):
            route.fulfill(json={"files": [{"index": 1, "path": "Album/file.mp3",
                                           "name": "file.mp3", "size_bytes": 1024}]})
        page.route("**/user/api/torrent-manifest", rtl_manifest)
        try:
            dialog = page.locator("dialog.dl-link-dialog")
            dialog.locator("input[aria-label='Source link']").fill(
                "magnet:?xt=urn:btih:0123456789012345678901234567890123456789")
            segment = dialog.locator(".dl-segmented-toggle")
            expect(segment).to_be_visible(timeout=20_000)
            assert segment.evaluate("(el) => getComputedStyle(el).direction") == "rtl"
            slider = segment.locator(".dl-segmented-slider")
            flat = segment.locator("button").last
            initial_x = slider.bounding_box()["x"]
            flat.click()
            expect(flat).to_have_attribute("aria-pressed", "true")
            page.wait_for_function("(el) => new DOMMatrix(getComputedStyle(el).transform).e < -1",
                                   arg=slider.element_handle())
            assert slider.bounding_box()["x"] < initial_x
            capture(page, "07b-torrent-selector-rtl.png")
        finally:
            page.unroute("**/user/api/torrent-manifest", rtl_manifest)
        page.keyboard.press("Escape")
        print("Real Nextcloud 35 Arabic RTL and dark theme config across pages PASS", flush=True)
    finally:
        configure_disposable_appearance(dark=False, arabic=False)



def check_library_action_localization(page) -> None:
    """Installed Library: independent regional locale and translated bulk-action feedback.

    All action POSTs are intercepted; no history is cleared or jobs retried in
    the backend. The actual native bundle and real Nextcloud locale are used.
    """
    import json
    import re
    import subprocess

    catalog = json.loads((Path(__file__).resolve().parents[1] /
                          "bridge/l10n/he.json").read_text(encoding="utf-8"))["translations"]
    pattern = re.compile(r"/user/api/(?:library\?|jobs/(?:clear-history|retry-failed)$)")
    command = ["docker", "exec", "--user", "www-data", "downloader-appapi-nextcloud",
               "php", "occ", "user:setting", "alice", "core", "locale"]

    def occ(*args):
        return subprocess.run(command + list(args), capture_output=True, text=True,
                              check=True, timeout=35).stdout.strip()

    prior = occ("--default-value=__missing__")
    reads, writes = [], []
    job = {"id": "fixture-action-feedback", "url": "https://example.test/fixture.pdf",
           "status": "failed", "engine": "generic", "output_files": []}

    def fixture(route):
        url = route.request.url
        method = route.request.method
        if "/user/api/library?" in url:
            assert method == "GET"
            reads.append(True)
            route.fulfill(json={"jobs": [job], "next_offset": None})
        elif url.endswith("/jobs/clear-history"):
            assert method == "POST"
            assert route.request.post_data_json == {"confirm": True}
            writes.append("clear-history")
            route.fulfill(json={"hidden": 1234})
        elif url.endswith("/jobs/retry-failed"):
            assert method == "POST"
            writes.append("retry-failed")
            route.fulfill(json={"retried": 1234})
        else:
            raise AssertionError("Unexpected action fixture route")

    page.route(pattern, fixture)
    try:
        cases = (("en", "en_US", "1,234"), ("en", "de_DE", "1.234"),
                 ("he", "ar_EG", "١٬٢٣٤"))
        for language, locale, count in cases:
            labels = catalog if language == "he" else {}
            occ(locale)
            assert occ() == locale
            page.goto(BASE + "/index.php/apps/downloader_bridge/library?forceLanguage=" + language,
                      wait_until="domcontentloaded")
            root = page.locator("#downloader-library-app")
            expect(root.locator('[data-job-id="fixture-action-feedback"]')).to_be_visible(timeout=25_000)
            assert page.evaluate("() => OC.getLocale()").replace("-", "_") == locale
            action = root.locator(".library-action-message")
            load = root.locator(".library-load-message")
            expect(action).to_have_attribute("role", "status")
            expect(load).to_have_text("")
            start = len(writes)
            for endpoint, button, key in (
                ("retry-failed", "Retry all failed", "{count} downloads queued to retry."),
                ("clear-history", "Clear history", "{count} history entries hidden. Files were not deleted."),
            ):
                root.get_by_role("button", name=labels.get(button, button), exact=True).click()
                if endpoint == "clear-history":
                    page.locator("dialog.downloader-library-modal").get_by_role(
                        "button", name=labels.get(button, button), exact=True).click()
                expected = labels.get(key, key).replace("{count}", count)
                expect(action).to_have_text(expected)
                # Wait for the action reload, then an additional real periodic
                # list request; neither may overwrite the action outcome.
                expect(load).to_have_text("")
                prior_reads = len(reads)
                page.wait_for_function(
                    "() => document.querySelector('.library-load-message') !== null")
                with page.expect_response(lambda response: "/user/api/library?" in response.url,
                                          timeout=12_000):
                    pass
                assert len(reads) > prior_reads
                expect(load).to_have_text("")
                expect(action).to_have_text(expected)
                capture(page, f"library-action-{language}-{locale}-{endpoint}.png")
                print("Real Library action localization:", language, locale, endpoint, expected, "PASS", flush=True)
            assert writes[start:] == ["retry-failed", "clear-history"]
    finally:
        page.unroute(pattern, fixture)
        if prior == "__missing__":
            occ("--delete")
        else:
            occ(prior)
        assert occ("--default-value=__missing__") == prior
    print("Real Chromium: six localized Library action outcomes survive periodic reload; locale restored; no backend mutations PASS", flush=True)


def main() -> None:
    # Exercise the installed PHP Activity adapter and actual Nextcloud L10N factory.
    import subprocess
    subprocess.run(
        ["docker", "exec", "-i", "--user", "www-data", "downloader-appapi-nextcloud", "php"],
        input=(Path(__file__).parent / "native_activity_localization.php").read_text(encoding="utf-8"),
        text=True, check=True, timeout=60,
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
        context = browser.new_context(viewport={"width": 1360, "height": 900})
        page = context.new_page()
        page.set_default_timeout(15_000)
        from appapi_diagnostic_summary import BrowserTrace
        trace = BrowserTrace()
        trace.attach(page)
        try:
            trace.phase = "login"
            login(page)
            trace.phase = "library"
            check_library(page)
            trace.phase = "settings"
            check_settings(page)
            trace.phase = "cookie-failure-remedy"
            check_cookie_failure_remedy(page)
            trace.phase = "header-dialog"
            check_header_and_dialog(page)
            trace.phase = "subtitles"
            check_subtitle_layout(page)
            trace.phase = 'live-recording'
            check_live_recording_controls(page)
            trace.phase = 'raw-manifest'
            check_raw_manifest_controls(page)
            trace.phase = "live-recording-hebrew-catalog"
            check_live_recording_controls(page, language="he")
            check_preview_date_locale(page)
            trace.phase = "preview-limit-localization"
            check_preview_limit_localization(page)
            trace.phase = "preview-duration-localization"
            check_preview_duration_localization(page)
            trace.phase = "gallery"
            check_gallery_identity_selector(page)
            trace.phase = "torrent"
            check_torrent_selector(page)
            trace.phase = "torrent-regional-collation"
            check_torrent_regional_order(page)
            trace.phase = "job-journey"
            file_id = check_real_native_job_journey(page)
            trace.phase = "provenance-date-localization"
            check_provenance_date_localization(page, file_id)
            trace.phase = 'unified-search-localization'
            check_unified_search_localization(page)
            trace.phase = "synthetic-read-failure"
            check_settings_load_failure(page)
            trace.phase = "synthetic-write-failure"
            check_settings_http_failure(page)
            trace.phase = "hebrew-catalog"
            check_hebrew_native_catalog(page)
            trace.phase = "library-action-localization"
            check_library_action_localization(page)
            trace.phase = "progress-localization"
            check_progress_localization(page)
            trace.phase = "arabic-rtl"
            check_mobile_rtl_and_theme(page)
        except Exception:
            capture(page, "failure-last-page.png")
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()

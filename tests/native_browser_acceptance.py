"""Real Chromium acceptance against disposable Nextcloud 35 + installed native PHP bridge.

Runs after the AppAPI signed gateway fixture has provisioned/entitled Alice and
completed one download. The Core is a deterministic mock; no live remote media
or production Nextcloud is contacted. Failures retain redacted page screenshots.
"""
from __future__ import annotations

import os
import re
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


def login(page, username="alice") -> None:
    page.goto(BASE + "/login", wait_until="domcontentloaded")
    page.locator("input#user, input[name='user']").first.fill(username)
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
    # Ordinary user must not receive the administrator service controls.
    with page.expect_response(
        lambda response: "/admin/api/engines/" in response.url
        and response.request.method == "GET", timeout=30_000
    ) as denied_service:
        advanced.locator(":scope > summary").click()
    # AppAPI can deliberately conceal an ADMIN route as 404 from a normal
    # user. The signed gateway denial and administrator success are checked
    # independently, so 404 alone cannot certify this route's existence.
    assert denied_service.value.status in (401, 403, 404), denied_service.value.status
    expect(advanced.locator(".downloader-service-panel")).to_be_hidden()
    expect(advanced.locator("#downloader-provided-cookies")).to_be_hidden()
    # Stateful fixture: real browser -> signed AppAPI -> scoped Core test origin.
    # These are deliberately synthetic values, not a real Telegram account.
    telegram = advanced.locator("#downloader-telegram-personal")
    expect(telegram).to_be_visible(timeout=30_000)
    expect(advanced.locator("#downloader-telegram-admin")).to_be_hidden()
    expect(telegram.get_by_text("Not connected", exact=True)).to_be_visible()
    expect(telegram.get_by_role("link", name="Telegram API development tools")).to_have_attribute("href", "https://my.telegram.org/")
    capture(page, "telegram-personal-disconnected.png")

    # #159: inspect actual native settings. Local-only is informational,
    # regardless of candidate admission; do not make a credential probe.
    verification = advanced.locator("#downloader-verification-personal")
    expect(verification).to_be_visible(timeout=30_000)
    expect(verification.get_by_text("Free · Built-in verification", exact=True)).to_be_visible()
    expect(verification).to_contain_text("where supported by the installation")
    expect(verification).to_contain_text("you solve the check manually")
    expect(verification).to_contain_text("No external or paid solving service is used.")
    expect(verification.locator("input, button, form, a")).to_have_count(0)
    expect(advanced.locator("#downloader-verification-admin")).to_have_count(0)
    expect(advanced.get_by_text("Optional · Paid service", exact=True)).to_have_count(0)
    capture(page, "verification-personal-local-only.png")
    page.reload(wait_until="domcontentloaded")
    expect(advanced).to_be_visible(timeout=30_000)
    with page.expect_response(lambda r: "/user/api/telegram/connection/status" in r.url):
        advanced.locator(":scope > summary").click()
    expect(verification).to_be_visible(timeout=30_000)
    expect(verification.locator("input, button, form, a")).to_have_count(0)
    print("Real Chromium: local-only verification information, no paid controls, reload PASS", flush=True)


    def start_fixture_login():
        telegram.locator("input[name=api_id]").fill("1")
        telegram.locator("input[name=api_hash]").fill("0"*32)
        telegram.locator("input[name=phone]").fill("+10000000000")
        with page.expect_response(lambda r: "/user/api/telegram/connection/start" in r.url) as started:
            telegram.get_by_role("button", name="Request login code").click()
        assert started.value.status == 200 and started.value.json() == {"phase": "code_required"}
        expect(telegram.get_by_text("Login code requested", exact=True)).to_be_visible()
        expect(telegram.locator("input[name=api_hash]")).to_have_value("")

    start_fixture_login()
    telegram.get_by_role("button", name="Cancel", exact=True).click()
    expect(telegram.get_by_text("Not connected", exact=True)).to_be_visible()
    start_fixture_login()
    page.reload(wait_until="domcontentloaded")
    expect(advanced).to_be_visible(timeout=30_000)
    advanced.locator(":scope > summary").click()
    expect(telegram.get_by_text("Login code requested", exact=True)).to_be_visible(timeout=30_000)
    telegram.locator("input[name=code]").fill("00000")
    with page.expect_response(lambda r: "/user/api/telegram/connection/complete" in r.url) as coded:
        telegram.get_by_role("button", name="Verify code").click()
    assert coded.value.status == 200 and coded.value.json() == {"phase": "password_required"}
    expect(telegram.get_by_text("Second step required", exact=True)).to_be_visible()
    expect(telegram.locator("input[name=code]")).to_have_value("")
    telegram.locator("input[name=password]").fill("dummy")
    with page.expect_response(lambda r: "/user/api/telegram/connection/complete" in r.url) as connected:
        telegram.get_by_role("button", name="Connect account").click()
    assert connected.value.status == 200 and connected.value.json() == {"phase": "connected"}
    expect(telegram.get_by_text("Connection saved", exact=True)).to_be_visible()
    expect(telegram.locator("input[name=password]")).to_have_value("")
    capture(page, "telegram-personal-connected.png")
    page.reload(wait_until="domcontentloaded")
    expect(advanced).to_be_visible(timeout=30_000)
    advanced.locator(":scope > summary").click()
    expect(telegram.get_by_text("Connection saved", exact=True)).to_be_visible(timeout=30_000)
    telegram.get_by_role("button", name="Disconnect account").click()
    telegram.get_by_role("button", name="Keep connection").click()
    expect(telegram.get_by_role("button", name="Disconnect account")).to_be_visible()
    telegram.get_by_role("button", name="Disconnect account").click()
    with page.expect_response(lambda r: "/user/api/telegram/connection/disconnect" in r.url) as disconnected:
        telegram.get_by_role("button", name="Disconnect", exact=True).click()
    assert disconnected.value.status == 200 and disconnected.value.json() == {"removed": True, "remote_revoked": True}
    expect(telegram.get_by_text("Not connected", exact=True)).to_be_visible()
    print("Real Chromium: signed Telegram login, cancel, reload, two-step confirmation, disconnect PASS (synthetic provider)", flush=True)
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
    vault.get_by_label("Protected media link (HTTPS)").fill("https://beta.example/protected")
    with page.expect_response(lambda response: response.url.endswith("/user/api/cookies/beta.example.txt/test")) as verified:
        vault.get_by_role("button", name="Test selected site cookies").click()
    assert verified.value.status == 200 and verified.value.json() == {"result": "valid"}
    expect(rows.nth(1)).to_contain_text("Valid · tested link only")
    expect(rows.nth(0)).to_contain_text("Saved · validity not tested")
    print("Signed cookie test result and isolated vault status PASS", flush=True)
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



def personal_coverage_snapshot(page) -> tuple[str, str]:
    """Reload the ordinary user's native settings through the signed gateway."""
    page.goto(BASE + "/index.php/settings/user/downloader", wait_until="domcontentloaded")
    root = page.locator("#downloader-settings-app")
    advanced = root.locator("details.downloader-advanced")
    expect(advanced).to_be_visible(timeout=30_000)
    advanced.locator(":scope > summary").click()
    vault = root.locator("#downloader-site-cookies")
    telegram = root.locator("#downloader-telegram-personal")
    expect(vault.get_by_text("Not set — no site cookies saved.", exact=True)).to_be_visible(timeout=30_000)
    expect(telegram.get_by_text("Not connected", exact=True)).to_be_visible(timeout=30_000)
    expect(root.locator("#downloader-provided-cookies")).to_be_hidden()
    expect(root.locator("#downloader-telegram-admin")).to_be_hidden()
    expect(root.locator(".downloader-service-panel")).to_be_hidden()
    return vault.inner_text(), telegram.inner_text()


def covered_cookie_offer(page, available: bool) -> None:
    """The identical native response must work with shared or personal coverage."""
    page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
    trigger = page.locator("#downloader-topbar-progress .dl-trigger")
    expect(trigger).to_be_visible(timeout=30_000)
    trigger.click()
    page.locator("#downloader-header-popover .dl-popover-add").click()
    dialog = page.locator("dialog.dl-link-dialog")
    with page.expect_response(lambda r: "/user/api/media-preview" in r.url
                              and r.request.post_data_json.get("engine", "yt-dlp") == "yt-dlp") as reply:
        dialog.get_by_role("textbox", name="Source link").fill("https://provided-fixture.example/media")
    if available:
        assert reply.value.status == 200 and reply.value.json()["title"] == "Synthetic covered clip"
        expect(dialog.get_by_text("Synthetic covered clip", exact=False)).to_be_visible()
        expect(dialog.get_by_role("button", name="Download", exact=True)).to_be_visible()
    else:
        assert reply.value.status == 422
        expect(dialog.get_by_role("button", name="Download", exact=True)).to_be_hidden()
        expect(dialog.locator(".dl-detect-status").get_by_role("link", name="here")).to_be_visible()
    page.keyboard.press("Escape")


def public_telegram_offer(page, required: bool) -> None:
    page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
    trigger = page.locator("#downloader-topbar-progress .dl-trigger")
    expect(trigger).to_be_visible(timeout=30_000)
    trigger.click()
    page.locator("#downloader-header-popover .dl-popover-add").click()
    dialog = page.locator("dialog.dl-link-dialog")
    with page.expect_response(lambda r: "/user/api/telegram/connection/eligibility" in r.url) as reply:
        dialog.get_by_role("textbox", name="Source link").fill("https://t.me/fixture_channel/123")
    assert reply.value.status == 200 and reply.value.json() == {"required": required}
    if required:
        expect(dialog.get_by_role("button", name="Download", exact=True)).to_be_hidden()
        expect(dialog.locator(".dl-detect-status").get_by_role("link", name="here")).to_be_visible()
    else:
        expect(dialog.get_by_text("Telegram post", exact=True)).to_be_visible()
        expect(dialog.get_by_role("button", name="Download", exact=True)).to_be_visible()
    page.keyboard.press("Escape")


def check_admin_background_services(page, ordinary) -> None:
    """Actual two-browser sessions -> signed AppAPI -> isolated mock Core."""
    login(ordinary)
    baseline = personal_coverage_snapshot(ordinary)
    login(page, "admin")
    page.goto(BASE + "/index.php/settings/user/downloader", wait_until="domcontentloaded")
    root = page.locator("#downloader-settings-app")
    advanced = root.locator("details.downloader-advanced")
    expect(advanced).to_be_visible(timeout=30_000)
    advanced.locator(":scope > summary").click()
    panel = advanced.locator(".downloader-service-panel")
    expect(panel).to_be_visible(timeout=30_000)
    expect(panel.get_by_role("heading", name="Enable with caution")).to_be_visible()
    expect(panel.get_by_text("Downloads from file hosting sites. Estimated idle memory: 50–150 MB.", exact=True)).to_be_visible()
    expect(panel.get_by_text("Fallback for supported social media downloads. Estimated idle memory: 100–150 MB.", exact=True)).to_be_visible()
    expect(panel.get_by_text("These administrator settings apply to everyone.", exact=False)).to_be_visible()
    pyload = panel.get_by_role("group", name="pyLoad service mode")
    cobalt = panel.get_by_role("group", name="cobalt service mode")
    for group in (pyload, cobalt):
        expect(group.get_by_role("button", name="Off", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(pyload.get_by_role("button", name="Always on")).to_be_disabled()
    expect(pyload.get_by_role("button", name="On-demand")).to_be_disabled()
    expect(pyload.get_by_role("button", name="Off", exact=True)).to_be_enabled()
    for label, mode in (("Always on", "always"), ("On-demand", "on-demand"), ("Off", "off")):
        button = cobalt.get_by_role("button", name=label, exact=True)
        expect(button).to_be_enabled()
        with page.expect_response(
            lambda response: "/admin/api/engines/cobalt/settings" in response.url
            and response.request.method == "PUT", timeout=30_000
        ) as saved:
            button.click()
        assert saved.value.status == 200
        assert saved.value.json()["settings"] == {"mode": mode}
        expect(button).to_have_attribute("aria-pressed", "true")

        # A default Off value could conceal a broken readback. Verify each
        # selected mode after a full navigation, especially non-default modes.
        page.reload(wait_until="domcontentloaded")
        expect(advanced).to_be_visible(timeout=30_000)
        with page.expect_response(
            lambda response: "/admin/api/engines/cobalt/settings" in response.url
            and response.request.method == "GET", timeout=30_000
        ) as reloaded:
            advanced.locator(":scope > summary").click()
        assert reloaded.value.status == 200
        assert reloaded.value.json()["settings"] == {"mode": mode}
        expect(panel).to_be_visible(timeout=30_000)
        expect(button).to_have_attribute("aria-pressed", "true")
        expect(pyload.get_by_role("button", name="Off", exact=True)).to_have_attribute("aria-pressed", "true")
    capture(page, "02b-admin-background-services.png")
    print("Signed native administrator service modes and unavailable activation: PASS", flush=True)

    # Read-only native Telegram status must respect the two existing signed
    # scopes. The disposable fixture advertises a shared account but never
    # exposes a provider identity or any connection material to Alice.
    admin_telegram = root.locator("#downloader-telegram-admin")
    expect(admin_telegram).to_be_visible(timeout=30_000)
    expect(admin_telegram.get_by_text("Connection saved", exact=True)).to_be_visible()
    expect(admin_telegram.get_by_text("Cover public Telegram posts for other users. Optional.", exact=True)).to_be_visible()
    capture(page, "telegram-admin-status.png")

    # Both roles see the same local-only information. No administrator
    # provider controls or shared-key disclosure remain in the native UI.
    verification = root.locator("#downloader-verification-personal")
    expect(verification).to_be_visible(timeout=30_000)
    expect(verification).to_contain_text("No external or paid solving service is used.")
    expect(verification.locator("input, button, form, a")).to_have_count(0)
    expect(root.locator("#downloader-verification-admin")).to_have_count(0)
    ordinary.goto(BASE + "/index.php/settings/user/downloader", wait_until="domcontentloaded")
    ordinary_advanced = ordinary.locator("details.downloader-advanced")
    expect(ordinary_advanced).to_be_visible(timeout=30_000)
    ordinary_advanced.locator(":scope > summary").click()
    ordinary_verification = ordinary_advanced.locator("#downloader-verification-personal")
    expect(ordinary_verification).to_be_visible(timeout=30_000)
    assert ordinary_verification.inner_text() == verification.inner_text()
    expect(ordinary_advanced.locator("#downloader-verification-admin")).to_have_count(0)
    expect(ordinary_advanced.locator(".downloader-service-panel")).to_be_hidden()
    capture(page, "verification-admin-local-only.png")
    print("Real Chromium: same read-only verification information for both roles PASS", flush=True)

    print("Real Chromium: signed administrator Telegram status PASS (read-only fixture)", flush=True)

    provided = root.locator("#downloader-provided-cookies")
    expect(provided).to_be_visible(timeout=30_000)
    expect(provided.get_by_text("Provide for all users", exact=True)).to_be_visible()
    expect(provided.get_by_text("Rate limits and account suspension risk are yours.", exact=False)).to_be_visible()
    host = "provided-fixture.example"
    provided.get_by_role("button", name="Add site cookies").click()
    provided.get_by_placeholder("example.com").fill(host)
    provided.get_by_placeholder("# Netscape HTTP Cookie File").fill(
        "# Netscape HTTP Cookie File\n" + host + "\tFALSE\t/\tFALSE\t0\tfixture\tSYNTHETIC_ONLY")
    with page.expect_response(lambda response: "/admin/api/provided-cookies/" in response.url
                              and response.request.method == "PUT") as provision:
        provided.get_by_role("button", name="Save site cookies").click()
    assert provision.value.status == 200 and provision.value.json() == {"hostname": host, "stored": True}
    row = provided.get_by_role("option", name="Select site cookies for " + host)
    expect(row).to_contain_text("Provided · validity not tested")
    expect(root.locator("#downloader-site-cookies").get_by_role("option", name="Select site cookies for " + host)).to_have_count(0)
    page.reload(wait_until="domcontentloaded")
    expect(advanced).to_be_visible(timeout=30_000)
    advanced.locator(":scope > summary").click()
    expect(row).to_be_visible(timeout=30_000)
    capture(page, "02c-admin-provided-cookies.png")

    # Administrator coverage is invisible in a different authenticated browser.
    assert personal_coverage_snapshot(ordinary) == baseline
    covered_cookie_offer(ordinary, available=True)
    assert personal_coverage_snapshot(ordinary) == baseline
    personal = ordinary.locator("#downloader-site-cookies")
    personal.get_by_role("button", name="Add site cookies").click()
    personal.get_by_placeholder("example.com").fill(host)
    personal.get_by_placeholder("# Netscape HTTP Cookie File").fill(
        "# Netscape HTTP Cookie File\\n" + host + "\\tFALSE\\t/\\tFALSE\\t0\\tfixture\\tPERSONAL_SYNTHETIC")
    with ordinary.expect_response(lambda r: "/user/api/cookies/" in r.url and r.request.method == "PUT") as saved:
        personal.get_by_role("button", name="Save site cookies").click()
    assert saved.value.status == 200
    own_row = personal.get_by_role("option", name="Select site cookies for " + host)
    expect(own_row).to_contain_text("Saved · validity not tested")
    expect(personal.get_by_text("Provided · validity not tested", exact=False)).to_have_count(0)
    capture(ordinary, "personal-same-site-cookie.png")
    covered_cookie_offer(ordinary, available=True)

    row.click()
    with page.expect_response(lambda response: "/admin/api/provided-cookies/" in response.url
                              and response.request.method == "DELETE") as revoked:
        provided.get_by_role("button", name="Remove selected site cookies").click()
    assert revoked.value.status == 200 and revoked.value.json() == {"hostname": host, "deleted": True}
    expect(row).to_have_count(0)
    print("Signed native administrator provision, isolated inventory, reload, revoke: PASS", flush=True)

    # Revoking shared coverage must not delete the user's own credential or
    # change its visible status. Reload both scopes, not just cached DOM.
    covered_cookie_offer(ordinary, available=True)
    ordinary.goto(BASE + "/index.php/settings/user/downloader", wait_until="domcontentloaded")
    expect(ordinary.locator("details.downloader-advanced")).to_be_visible(timeout=30_000)
    ordinary.locator("details.downloader-advanced > summary").first.click()
    expect(own_row).to_contain_text("Saved · validity not tested", timeout=30_000)
    own_row.click()
    with ordinary.expect_response(lambda r: "/user/api/cookies/" in r.url and r.request.method == "DELETE") as removed:
        personal.get_by_role("button", name="Remove selected site cookies").click()
    assert removed.value.status == 200
    assert personal_coverage_snapshot(ordinary) == baseline
    covered_cookie_offer(ordinary, available=False)

    # Shared public Telegram admission disappears on administrator revocation,
    # but no new administrator metadata appears in the personal settings.
    public_telegram_offer(ordinary, required=False)
    admin_telegram.get_by_role("button", name="Disconnect account").click()
    with page.expect_response(lambda r: "/admin/api/telegram/connection/disconnect" in r.url) as disconnected:
        admin_telegram.get_by_role("button", name="Disconnect", exact=True).click()
    assert disconnected.value.status == 200 and disconnected.value.json() == {"removed": True, "remote_revoked": True}
    expect(admin_telegram.get_by_text("Not connected", exact=True)).to_be_visible()
    assert personal_coverage_snapshot(ordinary) == baseline
    public_telegram_offer(ordinary, required=True)

    # Restore the disposable fixture through its real signed native admin UI.
    admin_telegram.locator("input[name=api_id]").fill("1")
    admin_telegram.locator("input[name=api_hash]").fill("0"*32)
    admin_telegram.locator("input[name=phone]").fill("+10000000000")
    admin_telegram.get_by_role("button", name="Request login code").click()
    expect(admin_telegram.get_by_text("Login code requested", exact=True)).to_be_visible()
    admin_telegram.locator("input[name=code]").fill("00000")
    admin_telegram.get_by_role("button", name="Verify code").click()
    expect(admin_telegram.get_by_text("Second step required", exact=True)).to_be_visible()
    admin_telegram.locator("input[name=password]").fill("dummy")
    admin_telegram.get_by_role("button", name="Connect account").click()
    expect(admin_telegram.get_by_text("Connection saved", exact=True)).to_be_visible()
    assert personal_coverage_snapshot(ordinary) == baseline
    public_telegram_offer(ordinary, required=False)
    print("Real Chromium: two signed sessions, transparent shared coverage/revocation, independent same-site cookie and public Telegram admission PASS (synthetic provider)", flush=True)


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



def check_verification_waiting(page, *, interactive=False) -> None:
    """Installed native UI with a bounded synthetic challenge in the browser.
    Signed owner/task/answer contracts are exercised separately in AppAPI CI.
    No real verification challenge or provider traffic is involved.
    """
    import time
    job_id = "f341a7e6-97dc-4fb9-91d2-8d61c9f39c87"
    job = {"id": job_id, "owner_id": "alice", "engine": "pyload",
           "status": "captcha-waiting", "url": "https://example.org/archive.zip",
           "progress": {"percent": 0, "verification_expires_at": time.time() + 180},
           "output_files": []}
    ordinary_job = {"id": "fixture-other-download", "owner_id": "alice",
                    "engine": "generic", "status": "downloading",
                    "url": "https://example.org/other.zip", "progress": {"percent": 64}}
    answers = []
    task_reads = []
    pattern = "**/user/api/**"

    def fixture(route):
        path = route.request.url.split("/user/api/", 1)[-1].split("?", 1)[0]
        if path == "jobs":
            route.fulfill(json=[job, ordinary_job])
        elif path == "library":
            route.fulfill(json={"jobs": [job, ordinary_job], "next_offset": None})
        elif path == "jobs/" + job_id:
            route.fulfill(json=job)
        elif path == "pyload/manual/task":
            assert route.request.method == "POST"
            assert route.request.post_data_json == {"job_id": job_id}
            task_reads.append(True)
            challenge = ({"kind": "interactive", "prompt": "Choose the second fixture label.",
                          "choices": ["First label", "Second label"]} if interactive else
                         {"image_mime": "image/png",
                          "image_base64": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aA3sAAAAASUVORK5CYII="})
            route.fulfill(json={**challenge, "verification_id": "c" * 32,
                                "seconds_remaining": 1 if len(task_reads) == 1 else 60})
        elif path == "pyload/manual/answer":
            assert route.request.method == "POST"
            assert route.request.post_data_json == {"job_id": job_id,
                "verification_id": "c" * 32, "answer": "2" if interactive else "fixture"}
            answers.append(True)
            job["status"] = "downloading"
            route.fulfill(json={"accepted": True})
        else:
            route.continue_()

    page.route(pattern, fixture)
    try:
        page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
        trigger = page.locator("#downloader-topbar-progress .dl-trigger")
        expect(trigger).to_have_attribute("aria-label", "Downloads: verification needed", timeout=30_000)
        expect(trigger.locator(".dl-attention-mark")).to_be_visible()
        trigger.click()
        popover = page.locator("#downloader-header-popover")
        notice = popover.locator(".dl-verification-notice")
        expect(notice).to_be_visible()
        expect(notice).to_contain_text("archive.zip")
        expect(notice).to_contain_text("seconds remaining")
        expect(popover.locator('[data-job-id="fixture-other-download"]')).to_be_visible()
        capture(page, "verification-header-attention.png")
        notice.get_by_role("link", name="Open verification").click()
        dialog = page.locator("dialog.downloader-verification-dialog")
        expect(dialog).to_be_visible(timeout=25_000)
        expect(dialog.get_by_text("archive.zip", exact=True)).to_be_visible()
        expect(dialog).to_contain_text("Verification time expired. Check for a new challenge.", timeout=10_000)
        assert answers == [] and task_reads == [True]
        dialog.get_by_role("button", name="Check current verification").click()
        if interactive:
            answer = dialog.get_by_role("combobox", name="Choose the second fixture label.")
            expect(answer).to_be_visible(timeout=20_000)
            expect(answer).to_be_focused()
            expect(dialog.locator("img")).to_be_hidden()
            capture(page, "verification-owner-interactive-dialog.png")
            answer.select_option(label="Second label")
        else:
            answer = dialog.get_by_role("textbox", name="Enter the text shown")
            expect(answer).to_be_visible(timeout=20_000)
            expect(dialog.locator("img")).to_have_attribute("src", re.compile("^data:image/png;base64,"))
            expect(dialog.locator("img")).to_have_js_property("naturalWidth", 1)
            expect(answer).to_be_focused()
            capture(page, "verification-owner-dialog.png")
            answer.fill("fixture")
        dialog.get_by_role("button", name="Submit verification").click()
        expect(dialog).to_contain_text("Verification answer received.")
        expect(dialog.locator("img")).not_to_have_attribute("src", re.compile(".+"))
        assert answers == [True]
        dialog.get_by_role("button", name="Close", exact=True).click()
        expect(trigger.locator(".dl-attention-mark")).to_be_hidden(timeout=20_000)
        expect(trigger).to_have_attribute("aria-label", "Downloads: 2 unfinished")
        trigger.click()
        expect(notice).to_be_hidden()
        page.keyboard.press("Escape")
        kind = "interactive" if interactive else "image"
        print(f"Native {kind} verification attention, same-owner route, manual answer and job resumption PASS (synthetic browser fixture)", flush=True)
    finally:
        page.unroute(pattern, fixture)
    page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")


def check_telegram_link_admission(page) -> None:
    """Installed native dialog -> real signed AppAPI -> existing Core fixture.

    Read-only eligibility; no actual provider connection or download.
    The separate signed submission workflow covers the queue boundary.
    """
    header = page.locator("#downloader-topbar-progress")
    expect(header.locator("button.dl-trigger")).to_be_visible(timeout=30_000)
    header.locator("button.dl-trigger").click()
    page.locator("#downloader-header-popover .dl-popover-add").click()
    dialog = page.locator("dialog.dl-link-dialog")
    source = dialog.get_by_role("textbox", name="Source link")
    with page.expect_response(lambda r: "/user/api/telegram/connection/eligibility" in r.url) as public:
        source.fill("https://t.me/fixture_channel/123")
    assert public.value.status == 200 and public.value.json() == {"required": False}
    expect(dialog.get_by_text("Telegram post", exact=True)).to_be_visible()
    expect(dialog.get_by_role("button", name="Download", exact=True)).to_be_visible()
    expect(dialog.locator(".dl-options")).to_have_count(0)
    capture(page, "telegram-original-attachment.png")
    with page.expect_response(lambda r: "/user/api/media-preview" in r.url
                              and r.request.post_data_json.get("allow_original_fallback") is True) as original:
        source.fill("https://www.instagram.com/p/ABC_123/")
    assert original.value.status == 200 and original.value.json() == {"kind": "original", "original_item_count": 2}
    expect(dialog.get_by_text("Original attachments", exact=True)).to_be_visible(timeout=30_000)
    expect(dialog.get_by_text("All 2 items in this post will be downloaded.", exact=True)).to_be_visible()
    expect(dialog.get_by_role("button", name="Download", exact=True)).to_be_visible()
    expect(dialog.locator(".dl-options")).to_have_count(0)
    capture(page, "original-post-attachment.png")
    print("Real Chromium: negotiated original attachment preview without engine/format controls PASS", flush=True)
    with page.expect_response(lambda r: "/user/api/telegram/connection/eligibility" in r.url) as private:
        source.fill("https://t.me/c/123456789/123")
    assert private.value.status == 200 and private.value.json() == {"required": True}
    expect(dialog.get_by_role("button", name="Download", exact=True)).to_be_hidden()
    link = dialog.locator(".dl-detect-status").get_by_role("link", name="here")
    expect(link).to_be_visible()
    expect(link).to_have_attribute("href", re.compile(r"/settings/user/downloader#downloader-telegram-personal$"))
    capture(page, "telegram-connection-required.png")
    link.click()
    panel = page.locator("#downloader-telegram-personal")
    expect(panel).to_be_visible(timeout=30_000)
    expect(panel.get_by_text("Not connected", exact=True)).to_be_visible()
    expect(page.locator("#downloader-telegram-admin")).to_be_hidden()
    page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
    expect(header.locator("button.dl-trigger")).to_be_visible(timeout=30_000)
    print("Real Chromium: signed Telegram eligibility, original attachment, requirement deep link and hidden admin scope PASS", flush=True)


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


def check_live_recording_controls(page) -> None:
    """Installed native dialog and controls with synthetic metadata/job responses."""
    import re
    source_url = "https://www.twitch.tv/synthetic_fixture"
    preview_data = {"kind": "video", "title": "Synthetic live broadcast", "is_live": True,
                    "live_status": "is_live", "recording_engine": "streamlink", "formats": []}
    submissions = []
    job = {"id": "fixture-live-recording", "url": source_url, "engine": "streamlink",
           "status": "downloading", "can_stop": True, "stop_requested": False,
           "output_files": [], "progress": {}}

    def preview(route):
        route.fulfill(json=preview_data)

    def submit(route):
        if route.request.method != "POST":
            route.continue_()
            return
        submissions.append(route.request.post_data_json)
        route.fulfill(status=422, json={"detail": "Synthetic submission captured"})

    def jobs(route):
        if route.request.method != "GET":
            route.continue_()
        elif "/user/api/library?" in route.request.url:
            route.fulfill(json={"jobs": [job], "next_offset": None})
        else:
            route.fulfill(json=[job])

    def stop(route):
        assert route.request.method == "POST"
        job.update(can_stop=False, stop_requested=True)
        route.fulfill(json=job)

    pattern = re.compile(r"/user/api/(?:library|jobs)\?")
    stop_pattern = "**/user/api/jobs/fixture-live-recording/stop"
    page.route("**/user/api/media-preview", preview)
    page.route("**/user/api/jobs", submit)
    page.route(pattern, jobs)
    page.route(stop_pattern, stop)
    try:
        page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
        trigger = page.locator("#downloader-topbar-progress .dl-trigger")
        expect(trigger).to_be_visible(timeout=25_000)
        trigger.click()
        page.locator("#downloader-header-popover .dl-popover-add").click()
        dialog = page.locator("dialog.dl-link-dialog")
        source = dialog.get_by_role("textbox", name="Source link")
        with page.expect_response(lambda response: response.url.endswith("/user/api/cookie-remedy")) as remedy:
            source.fill("https://www.twitch.tv/synthetic_auth_fixture")
        assert remedy.value.status == 200 and remedy.value.json() == {"required": True}
        hint = dialog.locator(".dl-detect-status")
        expect(hint).to_contain_text("This link needs valid site cookies")
        expect(hint.get_by_role("link", name="here", exact=True)).to_have_attribute(
            "href", re.compile(r"/settings/user/downloader\?cookie_site=www\.twitch\.tv#downloader-site-cookies$"))
        expect(dialog.get_by_role("button", name="Download", exact=True)).to_be_hidden()
        with page.expect_response(lambda response: response.url.endswith("/user/api/cookie-remedy")) as remedy:
            source.fill(source_url)
        assert remedy.value.status == 200 and remedy.value.json() == {"required": False}
        expect(hint).to_be_hidden()
        expect(dialog.locator(".dl-live-badge")).to_have_text("Live", timeout=20_000)
        print("Signed recording re-paste credential remedy and ordinary live path PASS", flush=True)
        expect(dialog.get_by_text("Audio only", exact=True)).to_have_count(0)
        expect(dialog.get_by_text("Advanced", exact=True)).to_have_count(0)
        dialog.get_by_label("Quality").select_option("720")
        expect(dialog.get_by_role("button", name="Download", exact=True)).to_be_enabled(timeout=20_000)
        capture(page, "live-recording-dialog.png")
        with page.expect_response(lambda response: response.url.endswith("/user/api/jobs")
                                  and response.request.method == "POST"):
            dialog.get_by_role("button", name="Download", exact=True).click()
        assert submissions[-1]["engine"] == "streamlink"
        assert submissions[-1]["overrides"] == {"quality": "720p"}
        page.keyboard.press("Escape")
        page.goto(BASE + "/index.php/apps/downloader_bridge/library", wait_until="domcontentloaded")
        row = page.locator('.library-row[data-job-id="fixture-live-recording"]')
        expect(row.locator(".library-status")).to_have_text("Recording", timeout=25_000)
        row.locator("summary").click()
        expect(row.get_by_role("button", name="Stop recording")).to_be_visible()
        expect(row.get_by_role("button", name="Cancel download")).to_be_visible()
        row.locator("summary").click()
        trigger = page.locator("#downloader-topbar-progress .dl-trigger")
        expect(trigger).to_be_visible(timeout=25_000)
        trigger.click()
        active = page.locator('#downloader-header-popover .dl-job[data-job-id="fixture-live-recording"]')
        expect(active.get_by_role("button", name="Stop recording")).to_be_enabled(timeout=20_000)
        with page.expect_response(lambda response: response.url.endswith("/fixture-live-recording/stop")):
            active.get_by_role("button", name="Stop recording").click()
        expect(active.locator(".dl-job-state")).to_have_text("Finalizing recording…", timeout=20_000)
        expect(active.get_by_role("button", name="Stop recording")).to_be_disabled()
        capture(page, "live-recording-finalizing.png")
        print("Real Chromium: positive live offer, exact quality, distinct Stop/Cancel and finalization PASS", flush=True)
    finally:
        if page.locator("dialog.dl-link-dialog").count():
            page.keyboard.press("Escape")
        for route_pattern, handler in [("**/user/api/media-preview", preview),
                ("**/user/api/jobs", submit), (pattern, jobs), (stop_pattern, stop)]:
            page.unroute(route_pattern, handler)
        page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")


def check_raw_manifest_controls(page) -> None:
    """Installed native dialog, real signed remedy route, synthetic Core data."""
    import re
    submissions = []
    source_url = "https://example.org/fixture.mpd"
    inventory = [{"name": "n-m3u8dl-re", "installed": True,
                  "enabled": True, "available": True}]

    def engines(route):
        route.fulfill(json=inventory)

    def submit(route):
        if route.request.method != "POST":
            route.continue_()
            return
        submissions.append(route.request.post_data_json)
        route.fulfill(status=422, json={"detail": "Synthetic submission captured"})

    page.route("**/user/api/engines", engines)
    page.route("**/user/api/jobs", submit)
    try:
        page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
        trigger = page.locator("#downloader-topbar-progress .dl-trigger")
        expect(trigger).to_be_visible(timeout=25_000)
        trigger.click()
        page.locator("#downloader-header-popover .dl-popover-add").click()
        dialog = page.locator("dialog.dl-link-dialog")
        source = dialog.get_by_role("textbox", name="Source link")
        with page.expect_response(lambda response: response.url.endswith("/user/api/cookie-remedy")) as remedy:
            source.fill("https://example.org/fixture-protected.mpd")
        assert remedy.value.status == 200 and remedy.value.json() == {"required": True}
        hint = dialog.locator(".dl-detect-status")
        expect(hint).to_contain_text("This link needs valid site cookies")
        expect(hint.get_by_role("link", name="here", exact=True)).to_have_attribute(
            "href", re.compile(r"/settings/user/downloader\?cookie_site=example\.org#downloader-site-cookies$"))
        expect(dialog.get_by_role("button", name="Download", exact=True)).to_be_hidden()
        with page.expect_response(lambda response: response.url.endswith("/user/api/cookie-remedy")) as remedy:
            source.fill("https://example.org/fixture-protected-video")
        assert remedy.value.status == 200 and remedy.value.json() == {"required": True}
        expect(hint).to_contain_text("This link needs valid site cookies")
        expect(dialog.get_by_role("button", name="Download", exact=True)).to_be_hidden()
        with page.expect_response(lambda response: response.url.endswith("/user/api/media-preview") and response.status == 422) as initial:
            source.fill("https://example.org/fixture-first-auth")
        assert initial.value.json()["detail"]["reason_code"] == "cookie_auth_required"
        expect(hint).to_contain_text("This link needs valid site cookies")
        expect(dialog.get_by_role("button", name="Download", exact=True)).to_be_hidden()
        with page.expect_response(lambda response: response.url.endswith("/user/api/cookie-remedy")) as remedy:
            source.fill(source_url)
        assert remedy.value.status == 200 and remedy.value.json() == {"required": False}
        expect(hint).to_be_hidden()
        expect(dialog.get_by_role("heading", name="Stream manifest")).to_be_visible(timeout=20_000)
        print("Real signed manifest and unresolved media re-paste hint, silent normal path PASS", flush=True)
        expect(dialog.get_by_text("Audio only", exact=True)).to_have_count(0)
        expect(dialog.get_by_text("Advanced", exact=True)).to_have_count(0)
        dialog.get_by_label("Quality").select_option("720")
        dialog.get_by_label("Format", exact=True).select_option("mkv")
        download = dialog.get_by_role("button", name="Download", exact=True)
        expect(download).to_be_enabled(timeout=20_000)
        capture(page, "raw-manifest-dialog.png")
        with page.expect_response(lambda response: response.url.endswith("/user/api/jobs")
                                  and response.request.method == "POST"):
            download.click()
        assert submissions[-1]["engine"] == "n-m3u8dl-re"
        assert submissions[-1]["overrides"] == {"quality": "720p", "container": "mkv"}
        print("Real Chromium: manifest capability, exact quality and container payload PASS", flush=True)
    finally:
        if page.locator("dialog.dl-link-dialog").count():
            page.keyboard.press("Escape")
        page.unroute("**/user/api/engines", engines)
        page.unroute("**/user/api/jobs", submit)
        page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")


def check_bbdown_playlist_picker(page) -> None:
    """Real native dialog with a verified Core-preview and submission fixture."""
    submissions = []
    source_url = "https://www.bilibili.com/video/BV1UT4y1Q7GV/"

    def preview(route):
        route.fulfill(json={"extractor": "BiliBili", "kind": "playlist", "title": "Fixture",
                            "bbdown_engine": "bbdown", "offset": 0,
                            "entries": [{"index": 1, "title": "Part 1"},
                                        {"index": 2, "title": "Part 2"}],
                            "has_more": False, "next_offset": None})

    def engines(route):
        route.fulfill(json=[{"name": "bbdown", "installed": True,
                            "enabled": True, "available": True}])

    def submit(route):
        if route.request.method != "POST":
            route.continue_()
            return
        submissions.append(route.request.post_data_json)
        route.fulfill(status=422, json={"detail": "Synthetic submission captured"})

    page.route("**/user/api/media-preview", preview)
    page.route("**/user/api/engines", engines)
    page.route("**/user/api/jobs", submit)
    try:
        page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
        trigger = page.locator("#downloader-topbar-progress .dl-trigger")
        expect(trigger).to_be_visible(timeout=25_000)
        trigger.click()
        page.locator("#downloader-header-popover .dl-popover-add").click()
        dialog = page.locator("dialog.dl-link-dialog")
        dialog.get_by_role("textbox", name="Source link").fill(source_url)
        rows = dialog.locator(".dl-playlist-item")
        expect(rows).to_have_count(2, timeout=20_000)
        rows.nth(0).locator("input[type=checkbox]").uncheck()
        expect(dialog.get_by_text("Audio only", exact=True)).to_have_count(0)
        download = dialog.get_by_role("button", name="Download", exact=True)
        expect(download).to_be_enabled(timeout=20_000)
        with page.expect_response(lambda response: response.url.endswith("/user/api/jobs")
                                  and response.request.method == "POST"):
            download.click()
        assert submissions[-1]["engine"] == "bbdown"
        assert submissions[-1]["overrides"] == {"quality": "best", "pages": "2"}
        print("Real Chromium: verified Bilibili playlist maps part 2 to BBDown PASS", flush=True)
    finally:
        if page.locator("dialog.dl-link-dialog").count():
            page.keyboard.press("Escape")
        page.unroute("**/user/api/media-preview", preview)
        page.unroute("**/user/api/engines", engines)
        page.unroute("**/user/api/jobs", submit)
        page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")


def check_preview_metadata_localization(page) -> None:
    """Installed preview UI with localized dates, durations and unchanged entry order.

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
        {"index": 7, "title": "Round up", "duration": 59.6,
         "upload_date": "20240230", "timestamp": 1730000000},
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
            expected_date = page.evaluate("""() => new Intl.DateTimeFormat(
                OC.getLocale().replaceAll('_', '-'), {dateStyle:'medium', timeZone:'UTC'}
            ).format(new Date(Date.UTC(2024, 9, 27)))""")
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
                    expected = f"{expected_date} · {durations[index]}" if index == 0 else durations[index]
                    expect(metadata).to_have_text(expected)
                else:
                    expect(metadata).to_have_count(0)
            capture(page, f"preview-metadata-{locale}.png")
            page.keyboard.press("Escape")
            print("Real preview date and duration localization:", locale, expected_date, durations,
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
    print("Real Chromium: preview date fallback, regional digits, rounding, missing metadata and locale restoration PASS", flush=True)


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


def check_chapter_cbz(page) -> None:
    """Installed signed preview plus real UI mapping; job capture is synthetic."""
    chapter = "https://mangadex.org/chapter/01234567-89ab-cdef-0123-456789abcdef"
    submissions = []

    def submit(route):
        if route.request.method != "POST":
            route.continue_()
            return
        submissions.append(route.request.post_data_json)
        route.fulfill(status=422, json={"detail": "Fixture submission captured"})

    page.route("**/user/api/jobs", submit)
    try:
        page.locator("#downloader-topbar-progress button.dl-trigger").click()
        page.locator("#downloader-header-popover .dl-popover-add").click()
        dialog = page.locator("dialog.dl-link-dialog")
        with page.expect_response(lambda r: r.url.endswith("/user/api/media-preview")
                                  and r.request.post_data_json.get("engine") == "gallery-dl") as preview:
            dialog.get_by_role("textbox", name="Source link").fill(chapter)
        assert preview.value.status == 200 and preview.value.json()["chapter_cbz"] is True
        expect(dialog.get_by_text("Manga / comics · Synthetic chapter", exact=True)).to_be_visible()
        grid = dialog.locator(".dl-gallery-grid")
        checks = grid.locator("input[type='checkbox']")
        expect(checks).to_have_count(2)
        download = dialog.get_by_role("button", name="Download", exact=True)
        expect(download).to_be_disabled()
        dialog.locator("details.dl-options summary").click()
        pack = dialog.get_by_role("checkbox", name="Pack as a single CBZ file")
        expect(pack).to_be_checked()
        expect(dialog.get_by_text("Audio only", exact=True)).to_have_count(0)
        expect(dialog.get_by_placeholder("Page selection is not available yet")).to_have_count(0)
        checks.nth(1).check()
        expect(download).to_be_enabled()
        capture(page, "18b-chapter-cbz-selection.png")
        with page.expect_response(lambda r: r.url.endswith("/user/api/jobs") and r.request.method == "POST"):
            download.click()
        assert submissions[-1]["engine"] == "gallery-dl"
        assert submissions[-1]["content_type"] == "manga"
        assert submissions[-1]["overrides"] == {"gallery_item_ids": ["b"*64], "gallery_pack_cbz": True}
        expect(download).to_be_enabled()
        pack.uncheck()
        with page.expect_response(lambda r: r.url.endswith("/user/api/jobs") and r.request.method == "POST"):
            download.click()
        assert submissions[-1]["overrides"] == {"gallery_item_ids": ["b"*64]}
        assert submissions[-1]["submission_id"] != submissions[-2]["submission_id"]
        # The intercepted 422 deliberately leaves the dialog open. Restore
        # focus from any Nextcloud toast, then exercise native Escape closing.
        dialog.get_by_role("textbox", name="Source link").focus()
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        print("Real Chromium: signed chapter capability, default CBZ, optional individual pages and exact selection PASS (synthetic source)", flush=True)
    finally:
        page.unroute("**/user/api/jobs", submit)
        # Isolate this fixture from the following torrent test even on failure.
        page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
        expect(page.locator("dialog.dl-link-dialog")).to_have_count(0)


def check_manga_series_picker(page) -> None:
    """Real installed signed directory/page previews; synthetic queue receipts."""
    title = "https://mangadex.org/title/01234567-89ab-cdef-0123-456789abcdef"
    submissions = []

    def submit(route):
        if route.request.method != "POST":
            route.continue_()
            return
        submissions.append(route.request.post_data_json)
        # Confirm one job, fail the next once, then confirm idempotent retry.
        if len(submissions) == 2:
            route.fulfill(status=422, json={"detail": "Synthetic failure"})
        else:
            route.fulfill(status=200, json={"id": f"synthetic-series-{len(submissions)}"})

    page.route("**/user/api/jobs", submit)
    try:
        page.locator("#downloader-topbar-progress button.dl-trigger").click()
        page.locator("#downloader-header-popover .dl-popover-add").click()
        dialog = page.locator("dialog.dl-link-dialog")
        dialog.get_by_role("textbox", name="Source link").fill(title)
        picker = dialog.locator(".dl-series-picker")
        expect(picker).to_be_visible(timeout=30_000)
        first = picker.get_by_role("checkbox", name="Chapter 1", exact=True)
        second = picker.get_by_role("checkbox", name="Chapter 3", exact=True)
        expect(first).to_be_visible()
        # The real IntersectionObserver may finish paging between a locator
        # count and click, replacing the sentinel and detaching its button.
        # Bring the sentinel into view if still present, then assert the
        # actual observable result rather than racing an obsolete control.
        picker.evaluate("""root => {
            const sentinel = root.querySelector('.dl-load-sentinel');
            if (sentinel) sentinel.scrollIntoView({block: 'nearest'});
        }""")
        expect(second).to_be_visible(timeout=30_000)
        expect(picker.get_by_role("button", name="Load next batch")).to_have_count(0)
        download = dialog.get_by_role("button", name="Download", exact=True)
        expect(download).to_be_disabled()
        first.check()
        second.check()
        picker.get_by_role("button", name="Pages for Chapter 3").click()
        pack = picker.get_by_role("checkbox", name="Pack each selected chapter as a CBZ file")
        expect(pack).to_be_checked()
        page2 = picker.get_by_role("checkbox", name="Page 2", exact=True)
        expect(page2).to_be_checked(timeout=30_000)
        page2.uncheck()
        expect(picker.get_by_text("2 chapters · 6 pages · Size unknown", exact=True)).to_be_visible()
        capture(page, "18c-manga-series-partial-selection.png")
        download.click()
        expect(download).to_be_enabled(timeout=30_000)
        assert len(submissions) == 2, submissions
        assert submissions[0]["url"].endswith("001")
        assert submissions[0]["overrides"] == {"gallery_item_ids": ["a"*64, "b"*64, "c"*64], "gallery_pack_cbz": True}
        assert submissions[1]["url"].endswith("003")
        assert submissions[1]["overrides"] == {"gallery_item_ids": ["0"*64, "d"*64, "f"*64], "gallery_pack_cbz": True}
        expect(first).not_to_be_checked()
        download.click()
        expect(dialog).to_have_count(0, timeout=30_000)
        assert len(submissions) == 3 and submissions[1] == submissions[2], submissions
        print("Real Chromium: signed chapter directory, paging, partial page identity, one CBZ per chapter and partial retry PASS", flush=True)
    finally:
        page.unroute("**/user/api/jobs", submit)
        page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")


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
    # A remote manifest is usable only with the verified Core identity.
    source.fill("https://example.org/fixture.torrent")
    expect(dialog.get_by_text("Could not verify the torrent file list.", exact=True)).to_be_visible(timeout=20_000)
    expect(submit).to_be_hidden()
    manifest["torrent_metadata_sha256"] = "a" * 64
    source.fill("https://example.org/verified.torrent")
    expect(picker).to_be_visible(timeout=20_000)
    expect(submit).to_be_enabled()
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


def check_progress_localization(page) -> None:
    """Live native rendering: regional preference is real, job bytes are fixtures.

    Locale is independent of translated app language. Change only synthetic
    Alice's regional preference using supported occ, then restore it exactly.
    The read-only job and torrent responses do not submit or download anything.
    """
    import re
    import subprocess

    pattern = re.compile(r"/user/api/(?:library|jobs)\?")
    manifest_pattern = "**/user/api/torrent-manifest"
    job = {
        "id": "fixture-localized-progress", "url": "https://example.org/progress.mp4",
        "status": "downloading", "engine": "yt-dlp", "output_files": [],
        "progress": {"percent": 62.2, "speed_bytes_per_second": 3145728},
    }

    def fixture(route):
        if route.request.method != "GET":
            route.continue_()
        elif "/user/api/library?" in route.request.url:
            route.fulfill(json={"jobs": [job], "next_offset": None})
        else:
            route.fulfill(json=[job])

    def manifest(route):
        route.fulfill(json={"files": [{"index": 1, "path": "Album/progress.mp3",
                                      "name": "progress.mp3", "size_bytes": 1572864}]})

    command = ["docker", "exec", "--user", "www-data", "downloader-appapi-nextcloud",
               "php", "occ", "user:setting", "alice", "core", "locale"]

    def occ(*args):
        return subprocess.run(command + list(args), capture_output=True, text=True,
                              check=True, timeout=35).stdout.strip()

    prior = occ("--default-value=__missing__")
    page.route(pattern, fixture)
    page.route(manifest_pattern, manifest)
    try:
        cases = (
            ("en", "en_US", "Downloading 62% · 3.0 MB/s", "Downloading · 3.0 MB/s", "62%", "1.5 MiB"),
            ("he", "en_US", "בהורדה 62% · 3.0 מ״ב לשנייה", "בהורדה · 3.0 מ״ב לשנייה", "62%", "1.5 MiB"),
            ("en", "de_DE", "Downloading 62\u00a0% · 3,0 MB/s", "Downloading · 3,0 MB/s", "62\u00a0%", "1,5 MiB"),
            ("en", "ar_EG", "Downloading ٦٢٪\u061c · ٣٫٠ MB/s", "Downloading · ٣٫٠ MB/s", "٦٢٪\u061c", "١٫٥ MiB"),
        )
        for language, locale, full, bubble, percent, size in cases:
            occ(locale)
            assert occ() == locale
            response = page.goto(BASE + "/index.php/apps/downloader_bridge/library?forceLanguage=" + language,
                                 wait_until="domcontentloaded")
            assert response and response.status == 200
            observed = page.evaluate("() => OC.getLocale()")
            assert observed.replace("-", "_") == locale, (observed, locale)
            row = page.locator('#downloader-library-app .library-row[data-job-id="fixture-localized-progress"]')
            expect(row.locator(".library-status")).to_have_text(full, timeout=25_000)
            expect(row.locator(".library-status")).to_have_attribute("title", full)
            trigger = page.locator("#downloader-topbar-progress .dl-trigger")
            expect(trigger).to_be_visible(timeout=25_000)
            trigger.click()
            popover = page.locator("#downloader-header-popover")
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
            page.keyboard.press("Escape")
            print("Real native numeric rendering:", language, observed, full, size, "PASS", flush=True)
    finally:
        page.unroute(pattern, fixture)
        page.unroute(manifest_pattern, manifest)
        if prior == "__missing__":
            subprocess.run(command + ["--delete"], capture_output=True, text=True,
                           check=True, timeout=35)
        else:
            occ(prior)
        assert occ("--default-value=__missing__") == prior
    page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
    print("Real Chromium: four language/locale combinations, localized progress/bytes and picker totals, preference restored PASS", flush=True)


def check_installed_dashboard_numbers(page) -> None:
    """Installed Dashboard registration and regional rendering; read-only job fixtures."""
    import re
    import subprocess

    # Use Nextcloud's supported per-user Dashboard layout, not a fake JS
    # registration. Restore both settings even when a browser assertion fails.
    # https://docs.nextcloud.com/server/stable/admin_manual/configuration_server/dashboard_configuration.html
    command = ["docker", "exec", "--user", "www-data", "downloader-appapi-nextcloud",
               "php", "occ", "user:setting", "alice"]

    def occ(app, key, *args):
        return subprocess.run(command + [app, key, *args], capture_output=True,
                              text=True, check=True, timeout=35).stdout.strip()

    prior_locale = occ("core", "locale", "--default-value=__missing__")
    prior_layout = occ("dashboard", "layout", "--default-value=__missing__")
    pattern = re.compile(r"/user/api/jobs\?limit=50(?:&|$)")
    active = {
        "id": "fixture-dashboard-active", "url": "https://example.org/progress.mp4",
        "status": "downloading", "engine": "yt-dlp", "output_files": [],
        "progress": {"percent": 62.2, "speed_bytes_per_second": 3145728},
    }
    complete = {
        "id": "fixture-dashboard-complete", "url": "https://example.org/complete.mp4",
        "status": "completed", "engine": "generic",
        "output_files": [{"filename": "complete.mp4", "size_bytes": 1572864, "verified": True}],
    }

    def fixture(route):
        if route.request.method != "GET":
            raise AssertionError("Dashboard localization must not mutate jobs")
        route.fulfill(json=[active, complete])

    page.route(pattern, fixture)
    try:
        occ("dashboard", "layout", "downloader_bridge")
        assert occ("dashboard", "layout") == "downloader_bridge"
        cases = (
            ("en", "en_US", "Downloading 62% · 3.0 MB/s", "1.5 MB"),
            ("he", "en_US", "בהורדה 62% · 3.0 מ״ב לשנייה", "1.5 מ״ב"),
            ("en", "de_DE", "Downloading 62\u00a0% · 3,0 MB/s", "1,5 MB"),
            ("en", "ar_EG", "Downloading ٦٢٪\u061c · ٣٫٠ MB/s", "١٫٥ MB"),
        )
        for language, locale, expected_status, expected_size in cases:
            occ("core", "locale", locale)
            response = page.goto(BASE + "/index.php/apps/dashboard/?forceLanguage=" + language,
                                 wait_until="domcontentloaded")
            assert response and response.status == 200
            observed = page.evaluate("() => OC.getLocale()")
            assert observed.replace("-", "_") == locale, (observed, locale)
            widget = page.locator(".downloader-dashboard-content")
            expect(widget).to_be_attached(timeout=30_000)
            geometry = widget.evaluate("""element => {
                const selectors = [element, element.parentElement,
                    element.closest('.panel--content'), element.closest('.panel')];
                return selectors.map(node => node ? {
                    height: node.getBoundingClientRect().height,
                    display: getComputedStyle(node).display,
                    flexBasis: getComputedStyle(node).flexBasis,
                } : null);
            }""")
            print("Installed Dashboard geometry:", geometry, flush=True)
            expect(widget).to_be_visible(timeout=30_000)
            row = widget.locator('[data-job-id="fixture-dashboard-active"] .job-card-state')
            expect(row).to_have_text(expected_status, timeout=25_000)
            expect(row).to_have_attribute("title", expected_status)
            title = widget.locator('[data-job-id="fixture-dashboard-complete"] .job-card-title')
            expect(title).to_be_visible()
            title.focus()
            page.keyboard.press("Enter")
            dialog = page.locator("dialog.downloader-widget-dialog")
            expect(dialog).to_be_visible()
            expect(dialog.locator("p").filter(has_text="complete.mp4 · " + expected_size)).to_be_visible()
            capture(page, "dashboard-localization-" + language + "-" + locale + ".png")
            page.keyboard.press("Escape")
            expect(dialog).to_have_count(0)
            print("Real installed Dashboard numeric rendering:", language, locale,
                  expected_status, expected_size, "PASS", flush=True)
    finally:
        page.unroute(pattern, fixture)
        for app, key, previous in (("dashboard", "layout", prior_layout),
                                   ("core", "locale", prior_locale)):
            if previous == "__missing__":
                occ(app, key, "--delete")
            else:
                occ(app, key, previous)
            assert occ(app, key, "--default-value=__missing__") == previous
    page.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")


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
                 "test -f /var/www/html/" + catalog + "/l10n/he.json"],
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
        page.keyboard.press("Escape")
        print("Real Nextcloud 35 Arabic RTL and dark theme config across pages PASS", flush=True)
    finally:
        configure_disposable_appearance(dark=False, arabic=False)



def check_library_refresh_pagination(page) -> None:
    """An earlier page must not unlock pagination during a filter refresh."""
    import re

    def fixture_job(identifier):
        return {"id": identifier, "url": f"https://example.test/{identifier}.pdf",
                "status": "completed", "engine": "generic", "output_files": []}

    pattern = re.compile(r"/user/api/library\?")

    def initial_page(route):
        route.fulfill(json={"jobs": [fixture_job("initial")], "next_offset": 50})

    page.route(pattern, initial_page)
    try:
        page.goto(BASE + "/index.php/apps/downloader_bridge/library?forceLanguage=en",
                  wait_until="domcontentloaded")
        more = page.locator(".library-more")
        rows = page.locator(".library-row")
        status = page.locator(".library-controls select")
        expect(rows).to_have_count(1)
        expect(more).to_be_enabled()
    finally:
        page.unroute(pattern, initial_page)

    # Resolve requests in browser code so assertions can run after the actual
    # fetch/json microtasks, even while a newer request is still pending.
    page.evaluate("""() => {
        const original = window.fetch;
        const pending = [];
        window.libraryRequests = pending;
        window.fetch = (url, ...args) => {
            if (!url.includes('/user/api/library?')) return original(url, ...args);
            return new Promise(resolve => pending.push({url, resolve}));
        };
        window.restoreLibraryFetch = () => {
            window.fetch = original;
            delete window.libraryRequests;
            delete window.restoreLibraryFetch;
        };
    }""")

    def requests():
        return page.evaluate("""() => libraryRequests.map(({url}) => {
            const query = new URL(url, location.href).searchParams;
            return [query.get('state'), query.get('offset')];
        })""")

    def resolve(index, body, status_code=200):
        page.evaluate("""async ([index, body, status]) => {
            libraryRequests[index].resolve({ok: status === 200, json: async () => body});
            await new Promise(resolve => setTimeout(resolve, 0));
        }""", [index, body, status_code])

    try:
        more.click()
        status.select_option("delivered")
        assert requests() == [["all", "50"], ["delivered", "0"]]
        resolve(0, {"jobs": [fixture_job("stale")], "next_offset": 100})
        expect(more).to_be_disabled()
        expect(rows).to_have_count(1)
        expect(rows.first).to_have_attribute("data-job-id", "initial")

        resolve(1, {"jobs": [fixture_job("fresh")], "next_offset": 50})
        expect(rows.first).to_have_attribute("data-job-id", "fresh")
        more.click()
        assert requests()[-1] == ["delivered", "50"]
        resolve(2, {"jobs": [fixture_job("fresh-next")], "next_offset": 100})
        expect(rows).to_have_count(2)
        expect(rows.last).to_have_attribute("data-job-id", "fresh-next")

        status.select_option("failed")
        assert requests()[-1] == ["failed", "0"]
        resolve(3, {"detail": "Fixture refresh failed"}, 503)
        expect(page.locator(".library-load-message")).to_have_text("Fixture refresh failed")
        expect(more).to_be_disabled()
        expect(rows).to_have_count(2)
    finally:
        page.evaluate("() => window.restoreLibraryFetch()")
    print("Chromium Library: stale page ignored, current filter paginates, failed refresh cannot paginate PASS",
          flush=True)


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



def check_native_entitlement_picker(page, ordinary) -> None:
    url = BASE + "/index.php/settings/admin/downloader"
    page.goto(url, wait_until="domcontentloaded")
    root = page.locator("#downloader-admin-entitlements")
    expect(root.get_by_text("No unsaved changes", exact=True)).to_be_visible(timeout=30_000)
    search = root.get_by_role("searchbox", name="Search directory")
    search.fill("bob")
    bob = root.get_by_role("checkbox", name="bob", exact=True)
    expect(bob).to_be_visible(timeout=30_000)
    expect(bob).not_to_be_checked()
    bob.check()
    expect(root.get_by_text("Unsaved access changes", exact=True)).to_be_visible()
    root.get_by_role("button", name="Discard changes").click()
    expect(bob).not_to_be_checked()
    bob.check()
    root.get_by_role("button", name="Save access changes").click()
    expect(root.get_by_text("Access changes saved", exact=True)).to_be_visible(timeout=30_000)
    page.reload(wait_until="domcontentloaded")
    expect(root.get_by_text("No unsaved changes", exact=True)).to_be_visible(timeout=30_000)
    search.fill("bob")
    expect(bob).to_be_checked(timeout=30_000)
    bob.uncheck()
    root.get_by_role("button", name="Save access changes").click()
    expect(root.get_by_text("Access changes saved", exact=True)).to_be_visible(timeout=30_000)
    root.get_by_role("combobox", name="Directory type").select_option("group")
    search.fill("downloader-allowed")
    expect(root.get_by_role("checkbox", name="downloader-allowed", exact=True)).to_be_checked(timeout=30_000)
    ordinary.goto(url, wait_until="domcontentloaded")
    expect(ordinary.locator("#downloader-admin-entitlements")).to_have_count(0)
    capture(page, "native-admin-entitlements.png")


def main() -> None:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
        context = browser.new_context(viewport={"width": 1360, "height": 900})
        page = context.new_page()
        page.set_default_timeout(15_000)
        try:
            login(page)
            check_library(page)
            check_settings(page)
            check_cookie_failure_remedy(page)
            check_header_and_dialog(page)
            check_verification_waiting(page)
            check_verification_waiting(page, interactive=True)
            check_telegram_link_admission(page)
            check_subtitle_layout(page)
            check_live_recording_controls(page)
            check_raw_manifest_controls(page)
            check_bbdown_playlist_picker(page)
            check_preview_metadata_localization(page)
            check_gallery_identity_selector(page)
            check_chapter_cbz(page)
            check_manga_series_picker(page)
            check_torrent_selector(page)
            check_torrent_regional_order(page)
            check_progress_localization(page)
            check_installed_dashboard_numbers(page)
            check_library_refresh_pagination(page)
            check_library_action_localization(page)
            file_id = check_real_native_job_journey(page)
            check_provenance_date_localization(page, file_id)
            check_mobile_rtl_and_theme(page)
            admin_context = browser.new_context(viewport={"width": 1360, "height": 900})
            admin_page = admin_context.new_page()
            ordinary_context = browser.new_context(viewport={"width": 1360, "height": 900})
            ordinary_page = ordinary_context.new_page()
            try:
                check_admin_background_services(admin_page, ordinary_page)
                check_native_entitlement_picker(admin_page, ordinary_page)
            except Exception:
                capture(admin_page, "failure-admin-background-services.png")
                raise
            finally:
                ordinary_context.close()
                admin_context.close()
        except Exception:
            capture(page, "failure-last-page.png")
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()

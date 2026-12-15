"""Exercise literal AppAPI administrator Test Deploy with a real browser session."""
import json
import os
import time
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8099"
route = BASE + "/index.php/apps/app_api/daemons/qa19-harp/test_deploy"

with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
    context = browser.new_context()
    page = context.new_page()
    # Reuse the proven native_browser_acceptance.py login sequence.
    page.goto(BASE + "/login", wait_until="domcontentloaded")
    page.locator("input#user, input[name='user']").first.fill("admin")
    page.locator("input#password, input[name='password']").first.fill(os.environ["NC_PASS"])
    page.locator("button[type='submit'], input[type='submit']").first.click()
    page.wait_for_url(lambda url: "/login" not in url, timeout=45_000)
    response = page.goto(BASE + "/index.php/settings/admin/app_api", wait_until="domcontentloaded")
    assert response and response.ok and "/login" not in page.url
    csrf = page.evaluate("document.documentElement.getAttribute('data-requesttoken') || window.OC?.requestToken")
    assert csrf, "Administrator CSRF token missing"

    def call(method, suffix="", expected=200):
        try:
            response = context.request.fetch(route + suffix, method=method,
                headers={"requesttoken": csrf, "Accept": "application/json",
                         "X-Requested-With": "XMLHttpRequest"}, timeout=240_000 if method == "POST" else 60_000)
        except Exception as exc:
            raise RuntimeError(f"{method} Test Deploy transport failure: {type(exc).__name__}") from None
        assert response.status == expected, f"{method} Test Deploy HTTP {response.status}"
        return response.json()

    try:
        start = call("POST")
        assert isinstance(start.get("status"), dict), "Test Deploy did not start"
        print("LITERAL_TEST_DEPLOY_START_PASS", flush=True)
        for _ in range(180):
            status = call("GET", "/status")
            print("Test Deploy status:", json.dumps(status, sort_keys=True), flush=True)
            if status.get("error"):
                raise AssertionError("Test Deploy reported an error")
            if status.get("init") == 100 and status.get("deploy") == 100:
                break
            time.sleep(2)
        else:
            raise AssertionError("Test Deploy did not complete")
        print("LITERAL_TEST_DEPLOY_STATUS_PASS", flush=True)
    finally:
        stopped = call("DELETE")
        assert stopped.get("success") is True
        print("LITERAL_TEST_DEPLOY_STOP_PASS", flush=True)
    call("GET", "/status", expected=404)
    print("HARP_LITERAL_TEST_DEPLOY_PASS", flush=True)
    browser.close()

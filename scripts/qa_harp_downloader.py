"""Real HaRP frontend and actual Downloader ExApp; controlled mock Core only."""
import os
import http.client
import subprocess
import time
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8099"
APP = "downloader-server-nextcloud"
ROOT = BASE + "/exapps/" + APP

def occ(*args):
    subprocess.run(["docker", "exec", "--user", "www-data", "qa19-nc",
                    "php", "occ", *args], check=True, timeout=180)

def request(context, path, headers=None):
    try:
        return context.request.get(ROOT + path, headers=headers or {}, timeout=15000,
                                   max_redirects=0)
    except Exception as exc:
        raise RuntimeError("HaRP transport failure: " + type(exc).__name__) from None

with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
    context = browser.new_context()
    anonymous = browser.new_context()
    page = context.new_page()
    page.goto(BASE + "/login", wait_until="domcontentloaded")
    page.locator("input#user, input[name='user']").first.fill("admin")
    page.locator("input#password, input[name='password']").first.fill(os.environ["NC_PASS"])
    page.locator("button[type='submit'], input[type='submit']").first.click()
    page.wait_for_url(lambda url: "/login" not in url, timeout=45000)
    page.goto(BASE + "/index.php/settings/admin/app_api", wait_until="domcontentloaded")
    csrf = page.evaluate("document.documentElement.getAttribute('data-requesttoken') || window.OC?.requestToken")
    assert csrf and "/login" not in page.url
    headers = {"requesttoken": csrf, "Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}

    def enabled():
        # Establish positive end-to-end availability before testing denial.
        # Registration has already exercised the AppAPI-only heartbeat.
        for attempt in range(12):
            jobs = request(context, "/api/v1/jobs", headers)
            print("HARP_AUTHENTICATED_JOBS_HTTP", jobs.status, flush=True)
            if jobs.status == 200:
                break
            if jobs.status not in (502, 503):
                break
            time.sleep(2)
        assert jobs.status == 200, "Authenticated jobs: " + str(jobs.status)
        assert jobs.json()[0]["id"] == "ci-proxy-verified"
        print("HARP_AUTHENTICATED_CORE_PROXY_PASS", flush=True)
        denied = request(anonymous, "/api/v1/jobs")
        print("HARP_ANONYMOUS_JOBS_HTTP", denied.status, flush=True)
        assert denied.status in (401, 403, 404, 302), "Anonymous jobs: " + str(denied.status)
        # Use a fresh HTTP connection for the reserved endpoint: HaRP may
        # deliberately close it. Only explicit rejection or remote EOF counts;
        # timeouts, DNS and other transport errors still fail.
        conn = http.client.HTTPConnection("127.0.0.1", 8099, timeout=10)
        try:
            conn.request("GET", "/exapps/" + APP + "/heartbeat",
                         headers={"Connection": "close"})
            heartbeat_status = conn.getresponse().status
        except http.client.RemoteDisconnected:
            heartbeat_status = "remote-disconnected"
        finally:
            conn.close()
        print("HARP_ANONYMOUS_HEARTBEAT_RESULT", heartbeat_status, flush=True)
        assert heartbeat_status in (401, 403, 404, 405, 502, "remote-disconnected"), heartbeat_status
        # Independently recheck availability after the negative probes.
        again = request(context, "/api/v1/jobs", headers)
        assert again.status == 200 and again.json()[0]["id"] == "ci-proxy-verified"
        print("HARP_AUTHENTICATED_PROXY_AFTER_DENIAL_PASS", flush=True)

    enabled()
    print("HARP_DOWNLOADER_HEARTBEAT_AND_AUTH_PROXY_PASS", flush=True)
    occ("app_api:app:disable", APP)
    time.sleep(4)
    denied = request(context, "/api/v1/jobs", headers)
    assert denied.status in (401, 403, 404, 503), denied.status
    print("HARP_DOWNLOADER_DISABLED_PASS", flush=True)
    occ("app_api:app:enable", APP)
    time.sleep(4)
    enabled()
    print("HARP_DOWNLOADER_REENABLED_PASS", flush=True)
    occ("app_api:app:unregister", APP)
    result = subprocess.run(["docker", "inspect", "nc_app_" + APP], capture_output=True)
    assert result.returncode != 0, "ExApp container still registered"
    time.sleep(4)
    denied = request(context, "/api/v1/jobs", headers)
    assert denied.status in (401, 403, 404, 503), denied.status
    print("HARP_DOWNLOADER_REMOVAL_PASS", flush=True)
    browser.close()

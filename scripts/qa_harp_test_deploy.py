"""Exercise literal AppAPI administrator Test Deploy HTTP routes on disposable NC."""
import http.cookiejar
import json
import os
import re
import time
from html import unescape
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor, Request
from urllib.error import HTTPError

BASE = "http://127.0.0.1:8099"
opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))

def token(html):
    match = re.search(r'data-requesttoken="([^"]+)"', html)
    if not match:
        match = re.search(r'name="requesttoken"[^>]*value="([^"]+)"', html)
    assert match, "Nextcloud CSRF token missing"
    return unescape(match.group(1))

with opener.open(BASE + "/index.php/login", timeout=30) as response:
    csrf = token(response.read().decode())
with opener.open(BASE + "/index.php/login", data=urlencode({
    "user": "admin", "password": os.environ["NC_PASS"], "requesttoken": csrf,
}).encode(), timeout=60) as response:
    assert "/login" not in response.geturl(), "Administrator login failed"
with opener.open(BASE + "/index.php/settings/admin/app_api", timeout=30) as response:
    csrf = token(response.read().decode())

route = "/index.php/apps/app_api/daemons/qa19-harp/test_deploy"

def call(method, suffix=""):
    req = Request(BASE + route + suffix, method=method,
                  headers={"requesttoken": csrf, "Accept": "application/json",
                           "X-Requested-With": "XMLHttpRequest"})
    with opener.open(req, timeout=60) as response:
        return json.load(response)

try:
    start = call("POST")
    assert isinstance(start.get("status"), dict), "Test Deploy did not start"
    print("LITERAL_TEST_DEPLOY_START_PASS", flush=True)
    for _ in range(180):
        status = call("GET", "/status")
        # Require completed installation, not merely a registered app.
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
try:
    call("GET", "/status")
except HTTPError as exc:
    assert exc.code == 404, exc.code
else:
    raise AssertionError("Test ExApp remains registered")
print("HARP_LITERAL_TEST_DEPLOY_PASS", flush=True)

"""Bounded read-only AppAPI reproduction and controlled transport failure.

Only the existing GitHub Actions disposable deployment may run this.
Normal requests are never retried. The deliberately stopped service is
restarted in finally; readiness polling is only for that explicit restart.
"""
import json
import os
import subprocess
import time
from pathlib import Path

from playwright.sync_api import sync_playwright
from native_browser_acceptance import BASE, login
from appapi_diagnostic_summary import request_key, summarize

EXAPP = "nc_app_downloader-server-nextcloud"
NEXTCLOUD = "downloader-appapi-nextcloud"
ENDPOINTS = ("cookies", "jobs?limit=200&state=active", "me", "settings")
REPORT = Path("browser-evidence/appapi-transport-probe.json")


def docker(*args, timeout=30):
    # Capture output; never emit Docker environment, log messages or payloads.
    return subprocess.run(["docker", *args], check=True, capture_output=True,
                          text=True, timeout=timeout).stdout


def guard():
    assert os.environ.get("GITHUB_ACTIONS") == "true", "Disposable CI only"
    assert BASE == "http://127.0.0.1:8099", "Unexpected probe target"
    for name in (EXAPP, NEXTCLOUD):
        networks = json.loads(docker("inspect", "--format",
                                     "{{json .NetworkSettings.Networks}}", name))
        assert "downloader-appapi-ci" in networks, "Not the disposable CI network"
    apps = json.loads(docker("exec", "--user", "www-data", NEXTCLOUD,
                            "php", "occ", "app:list", "--output=json"))
    print("Installed AppAPI version:", apps["enabled"]["app_api"], flush=True)


def get_batch(page, endpoints):
    result = page.evaluate("""async endpoints => {
        const base = OC.generateUrl('/apps/app_api/proxy/downloader-server-nextcloud/user/api');
        return await Promise.all(endpoints.map(async endpoint => {
            const start = performance.now();
            try {
                const r = await fetch(base + '/' + endpoint, {
                    credentials: 'same-origin', cache: 'no-store', redirect: 'error',
                    headers: {'OCS-APIRequest': 'true', ...(OC.requestToken ? {requesttoken: OC.requestToken} : {})},
                    signal: AbortSignal.timeout(20000)
                });
                let jsonValid = false;
                try {
                    const value = await r.json();
                    jsonValid = value !== null && typeof value === 'object';
                } catch (_) {}
                return {endpoint, status: r.status, id: r.headers.get('x-request-id'),
                        jsonValid, elapsedMs: Math.round(performance.now()-start)};
            } catch (_) {
                return {endpoint, status: null, id: null, jsonValid: false,
                        elapsedMs: Math.round(performance.now()-start)};
            }
        }));
    }""", list(endpoints))
    for row in result:
        row["request"] = request_key(row.pop("id"))
    return result


def emit(label, rows):
    print(label + " " + json.dumps(rows, sort_keys=True), flush=True)


def restored_heartbeat():
    # The only polling in this experiment: explicit service startup readiness,
    # never retries on measured proxy traffic. Match the existing CI heartbeat.
    probe = ("import json,os,urllib.request; "
             "r=urllib.request.urlopen('http://127.0.0.1:'+os.environ['APP_PORT']+'/heartbeat',timeout=2); "
             "assert json.load(r)['status']=='ok'")
    for _ in range(30):
        result = subprocess.run(["docker", "exec", EXAPP, "python", "-c", probe],
                                capture_output=True, timeout=5)
        if result.returncode == 0:
            return
        time.sleep(1)
    raise AssertionError("Restarted disposable ExApp did not become ready")


def correlated_log(key):
    records = []
    for line in docker("exec", NEXTCLOUD, "cat", "/var/www/html/data/nextcloud.log").splitlines():
        try:
            record = summarize(json.loads(line))
        except (ValueError, TypeError):
            continue
        if record and record["request"] == key:
            records.append(record)
    return records


def main():
    guard()
    report = {"normal": [], "controlled": [], "correlated": [], "recovery": []}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
            try:
                page = browser.new_page(viewport={"width": 1360, "height": 900})
                login(page)
                page.wait_for_function("() => typeof window.OC?.generateUrl === 'function'")
                # Eight four-request bursts replicate the exact four historical
                # routes. Every request is counted; no successful rerun can
                # replace a failed measurement.
                for batch in range(8):
                    rows = get_batch(page, ENDPOINTS)
                    report["normal"].extend(rows)
                    emit(f"Unmodified proxy burst {batch + 1}/8:", rows)
                assert len(report["normal"]) == 32
                assert all(row["status"] == 200 and row["jsonValid"] and row["request"]
                           for row in report["normal"]), "Genuine proxy failure reproduced"
                print("Normal proxy bursts: 32/32 real GETs passed without retry", flush=True)

                # Only after the unchanged-service experiment succeeds, stop
                # the disposable ExApp to exercise the actual AppAPI error path.
                # This is explicitly separate from the historical failure.
                try:
                    docker("stop", "--time", "3", EXAPP)
                    report["controlled"] = get_batch(page, ("settings",))
                    emit("Deliberately stopped ExApp:", report["controlled"])
                finally:
                    docker("start", EXAPP)
                    restored_heartbeat()

                control = report["controlled"][0]
                assert control["status"] == 500 and control["request"], "Controlled proxy HTTP 500 not observed"
                report["correlated"] = correlated_log(control["request"])
                emit("Controlled correlated PHP records:", report["correlated"])
                assert any(record["exapp_warning"] and record["curl_code"] is not None
                           for record in report["correlated"]), "Controlled proxy warning/cURL correlation missing"
                report["recovery"] = get_batch(page, ("settings",))
                emit("Restart recovery (single GET):", report["recovery"])
                assert all(row["status"] == 200 and row["jsonValid"] and row["request"]
                           for row in report["recovery"])
                print("Controlled proxy failure: actual 500, matching sanitized AppAPI warning/cURL code, single recovery GET PASS", flush=True)
            finally:
                browser.close()
    finally:
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    main()

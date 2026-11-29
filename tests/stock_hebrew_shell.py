"""Strict stock Nextcloud Hebrew-shell probe (disposable CI only).

No Downloader bridge, injected catalogs, browser translation, or DOM edits.
Each case opens a fresh authenticated Chromium session. Reports activation
separately from successful configuration writes; exits nonzero if not activated.
"""
from pathlib import Path
import json
import os
import subprocess
import time
from urllib.request import urlopen
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8099"
CONTAINER = "downloader-stock-hebrew-ci"
ARTIFACTS = Path("stock-hebrew-evidence")
ARTIFACTS.mkdir(exist_ok=True)


def occ(*args, check=True):
    return subprocess.run(
        ["docker", "exec", "--user", "www-data", CONTAINER, "php", "occ", *args],
        capture_output=True, text=True, check=check, timeout=60,
    )


def restart():
    subprocess.run(["docker", "restart", CONTAINER], check=True,
                   capture_output=True, timeout=90)
    for _ in range(60):
        try:
            with urlopen(BASE + "/status.php", timeout=3) as response:
                status = json.load(response)
            if status["installed"] and not status["maintenance"]:
                return
        except (OSError, ValueError):
            pass
        time.sleep(1)
    raise RuntimeError("Stock Nextcloud not ready after restart")


def configure(force, default, preference):
    for key, value in (("force_language", force), ("default_language", default)):
        if value is None:
            occ("config:system:delete", key, check=False)
        else:
            occ("config:system:set", key, "--value=" + value)
        read = occ("config:system:get", key, check=False)
        actual = read.stdout.strip() if read.returncode == 0 else None
        assert actual == value, (key, actual, value)
    if preference is None:
        occ("user:setting", "alice", "core", "lang", "--delete", check=False)
    else:
        occ("user:setting", "alice", "core", "lang", preference)
    read = occ("user:setting", "alice", "core", "lang", check=False)
    actual = read.stdout.strip() if read.returncode == 0 else None
    assert (actual or None) == preference, ("preference", actual, preference)
    restart()


def catalog_probe():
    source = r"""<?php
require '/var/www/html/lib/base.php';
$f = \OCP\Server::get(\OCP\L10N\IFactory::class);
$out = [];
foreach ([null, 'core', 'lib', 'files'] as $app) {
    $out[$app ?? 'shell'] = [
        'he_available' => $f->languageExists($app, 'he'),
        'ar_available' => $f->languageExists($app, 'ar'),
        'selected' => $f->findLanguage($app),
    ];
}
foreach (['core', 'lib', 'apps/files'] as $path) {
    foreach (['he', 'ar'] as $lang) {
        $out['catalogs'][$path][$lang] = is_file('/var/www/html/' . $path . '/l10n/' . $lang . '.json');
    }
}
$out['he_direction'] = $f->getLanguageDirection('he');
echo json_encode($out, JSON_THROW_ON_ERROR);
"""
    result = subprocess.run(
        ["docker", "exec", "-i", "--user", "www-data", CONTAINER, "php"],
        input=source, text=True, capture_output=True, check=True, timeout=60,
    )
    return json.loads(result.stdout)


def probe(browser, name, locale, suffix=""):
    context = browser.new_context(locale=locale, viewport={"width": 1360, "height": 900})
    try:
        page = context.new_page()
        page.goto(BASE + "/login", wait_until="domcontentloaded")
        page.locator("input#user, input[name='user']").first.fill("alice")
        page.locator("input#password, input[name='password']").first.fill(os.environ["NEXTCLOUD_APP_PASSWORD"])
        page.locator("button[type='submit'], input[type='submit']").first.click()
        page.wait_for_url(lambda url: "/login" not in url, timeout=45_000)
        response = page.goto(BASE + "/index.php/apps/files/" + suffix, wait_until="domcontentloaded")
        assert response and response.status == 200 and "/apps/files/" in page.url
        page.wait_for_function("() => typeof window.OC?.getLanguage === 'function'", timeout=25000)
        data = page.evaluate("""() => ({
            htmlLanguage: document.documentElement.lang,
            htmlDirAttribute: document.documentElement.getAttribute('dir'),
            htmlDirection: getComputedStyle(document.documentElement).direction,
            bodyDirection: getComputedStyle(document.body).direction,
            nextcloudLanguage: window.OC.getLanguage(),
            nextcloudLocale: window.OC.getLocale?.() ?? null,
        })""")
        data["activated"] = (
            data["htmlLanguage"].lower().split("-")[0] == "he"
            and data["nextcloudLanguage"].lower().split("_")[0].split("-")[0] == "he"
            # Stock Nextcloud applies RTL to body, not necessarily html.
            and data["bodyDirection"] == "rtl"
        )
        page.screenshot(path=str(ARTIFACTS / (name + ".png")), full_page=True, animations="disabled")
        print(name + ": " + json.dumps(data, ensure_ascii=False), flush=True)
        return data
    finally:
        context.close()


def main():
    report = {"cases": {}}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
        try:
            configure(None, None, "en")
            report["catalogs"] = catalog_probe()
            print("Installed PHP language factory: " + json.dumps(report["catalogs"]), flush=True)
            report["cases"]["english-control"] = probe(browser, "english-control", "en-US")
            assert report["cases"]["english-control"]["htmlLanguage"] == "en"
            report["cases"]["request-only"] = probe(browser, "request-only", "en-US", "?forceLanguage=he")
            configure(None, None, "he")
            report["cases"]["user-preference"] = probe(browser, "user-preference", "en-US")
            configure(None, None, None)
            report["cases"]["accept-language"] = probe(browser, "accept-language", "he-IL")
            configure(None, "he", None)
            report["cases"]["system-default"] = probe(browser, "system-default", "he-IL")
            configure("he", None, "en")
            report["cases"]["system-force"] = probe(browser, "system-force", "en-US")
            configure("he", "he", "he")
            report["cases"]["combined"] = probe(browser, "combined", "he-IL", "?forceLanguage=he")
            configure("ar", None, "ar")
            report["cases"]["arabic-control"] = probe(browser, "arabic-control", "ar")
            control = report["cases"]["arabic-control"]
            assert control["htmlLanguage"] == "ar" and control["nextcloudLanguage"] == "ar" and control["bodyDirection"] == "rtl", ("Arabic positive control failed", control)
        finally:
            browser.close()
            (ARTIFACTS / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    hebrew_cases = [v for k, v in report["cases"].items() if not k.endswith("-control")]
    count = sum(x["activated"] for x in hebrew_cases)
    print(f"Genuine stock Hebrew activation: {count}/{len(hebrew_cases)} supported configuration cases", flush=True)
    assert count > 0, "Stock Hebrew language + RTL activation failed in all supported configuration cases"


if __name__ == "__main__":
    main()

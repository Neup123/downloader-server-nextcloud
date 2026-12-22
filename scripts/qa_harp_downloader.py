"""Real HaRP frontend and actual Downloader ExApp; controlled mock Core only."""
import os
import http.client
import hashlib
import secrets
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
from playwright.sync_api import Error as PlaywrightError, sync_playwright
from exapp_mock_core import (
    HARP_DAV_ROOT, HARP_DELIVERY_JOB_ID, HARP_DELIVERY_SOURCE,
    HARP_DELIVERY_SUBMISSION, HARP_QUOTA_JOB_ID, HARP_QUOTA_SUBMISSION, fixture_pdf_bytes,
)

class ProbeTransportError(RuntimeError):
    pass

BASE = "http://127.0.0.1:8099"
APP = "downloader-server-nextcloud"
ROOT = BASE + "/exapps/" + APP

def occ(*args):
    subprocess.run(["docker", "exec", "--user", "www-data", "qa19-nc",
                    "php", "occ", *args], check=True, timeout=180)

def request(context, path, headers=None):
    try:
        return context.request.get(ROOT + path, headers={**(headers or {}), "Connection": "close"}, timeout=15000,
                                   max_redirects=0)
    except PlaywrightError as exc:
        raise ProbeTransportError("HaRP transport failure: " + type(exc).__name__) from None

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

    def enabled(*, probe_reserved_heartbeat=True):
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
        if probe_reserved_heartbeat:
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
        # A reserved-route rejection can close an Apache backend connection.
        # Retry only this idempotent positive read, never a denial or mutation.
        for attempt in range(3):
            try:
                again = request(context, "/api/v1/jobs", headers)
            except ProbeTransportError:
                if attempt == 2:
                    raise
                print("HARP_POSITIVE_READ_TRANSPORT_RETRY", attempt + 1, flush=True)
                time.sleep(1)
                continue
            print("HARP_AFTER_DENIAL_HTTP", again.status, flush=True)
            if again.status in (502, 503) and attempt < 2:
                time.sleep(2)
                continue
            assert again.status == 200, "After denial HTTP " + str(again.status)
            assert again.json()[0]["id"] == "ci-proxy-verified"
            break
        print("HARP_AUTHENTICATED_PROXY_AFTER_DENIAL_PASS", flush=True)

    real_core = os.environ.get("HARP_REAL_CORE") == "1"
    if not real_core:
        enabled()
        print("HARP_DOWNLOADER_HEARTBEAT_AND_AUTH_PROXY_PASS", flush=True)

    # Real Nextcloud users, separate browser sessions, signed HaRP routes.
    # No external provider or production user data is involved.
    def create_user(identity):
        password = secrets.token_hex(24)
        env = dict(os.environ, OC_PASS=password)
        subprocess.run(["docker", "exec", "-e", "OC_PASS", "--user", "www-data",
                        "qa19-nc", "php", "occ", "user:add", "--password-from-env",
                        identity], env=env, check=True, timeout=60, capture_output=True)
        session = browser.new_context()
        login = session.new_page()
        login.goto(BASE + "/login", wait_until="domcontentloaded")
        login.locator("input#user, input[name='user']").first.fill(identity)
        login.locator("input#password, input[name='password']").first.fill(password)
        login.locator("button[type='submit'], input[type='submit']").first.click()
        login.wait_for_url(lambda url: "/login" not in url, timeout=45000)
        login.goto(BASE + "/index.php/apps/files/", wait_until="domcontentloaded")
        token = login.evaluate("document.documentElement.getAttribute('data-requesttoken') || window.OC?.requestToken")
        assert token and "/login" not in login.url
        return session, {"requesttoken": token, "Accept": "application/json",
                         "X-Requested-With": "XMLHttpRequest"}, password

    alice, alice_headers, alice_password = create_user("alice")
    bob, bob_headers, bob_password = create_user("bob")
    def grant(users):
        response = context.request.put(ROOT + "/admin/api/entitlements",
                                       headers=headers, data={"allowed_users": users,
                                                               "allowed_groups": ""},
                                       timeout=15000, max_redirects=0)
        assert response.status == 200, "Entitlement update: " + str(response.status)
        assert response.json()["allowed_users"] == users

    if real_core:
        # The Core and fixed source run on a separate internal-only network.
        source = "http://qa19-source:9000/dummy.pdf"
        admin_jobs = request(context, "/api/v1/jobs", headers)
        assert admin_jobs.status == 200 and admin_jobs.json() == []
        grant("alice,bob")
        accepted = {}
        owners = ((alice, alice_headers, "alice", alice_password),
                  (bob, bob_headers, "bob", bob_password))
        for session, h, owner, password in owners:
            settings = session.request.put(ROOT + "/user/api/settings", headers=h,
                data={"app_password": password, "destination_folder": "Downloads",
                      "existing_file_behavior": "skip"}, timeout=15000, max_redirects=0)
            assert settings.status == 200 and settings.json()["app_password_configured"] is True
            assert password not in settings.text()
            assert settings.json()["first_download_verified"] is False
            submitted = session.request.post(ROOT + "/user/api/jobs", headers=h,
                data={"url": source, "engine": "generic", "submission_id": str(uuid4())},
                timeout=60000, max_redirects=0)
            assert submitted.status == 202, "Real Core signed submission HTTP " + str(submitted.status)
            entry = submitted.json()
            assert entry["owner_id"] == owner and entry["engine"] == "generic"
            assert password not in submitted.text()
            accepted[owner] = entry["id"]
        assert accepted["alice"] != accepted["bob"]
        complete = {}
        for (session, h, owner, _), (foreign_session, foreign_headers, other, _) in (
                (owners[0], owners[1]), (owners[1], owners[0])):
            job_id = accepted[owner]
            path = "/user/api/jobs/" + job_id
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                response = request(session, path, h)
                assert response.status == 200, "Real Core job HTTP " + str(response.status)
                row = response.json()
                assert row["owner_id"] == owner and row["id"] == job_id
                if row["status"] == "completed":
                    break
                assert row["status"] not in ("failed", "cancelled", "skipped"), (
                    "Unexpected terminal real Core job: " + row["status"])
                time.sleep(2)
            else:
                raise AssertionError("Real Core did not complete signed job")
            assert row["engine"] == "generic" and len(row["output_files"]) == 1
            manifest = row["output_files"][0]
            assert manifest["verified"] is True and manifest["filename"] == "dummy.pdf"
            expected = fixture_pdf_bytes()
            dav_path = "/remote.php/dav/files/" + owner + "/Downloads/" + job_id + "/dummy.pdf"
            assert urlsplit(manifest["path"]).path == dav_path
            actual = session.request.get(BASE + dav_path, headers=h, timeout=30000, max_redirects=0)
            assert actual.status == 200 and actual.body() == expected
            assert manifest["size_bytes"] == len(expected)
            assert hashlib.sha256(actual.body()).digest() == hashlib.sha256(expected).digest()
            foreign = foreign_session.request.get(BASE + dav_path, headers=foreign_headers,
                                                  timeout=15000, max_redirects=0)
            assert foreign.status in (403, 404)
            assert request(foreign_session, path, foreign_headers).status in (403, 404)
            history = request(session, "/user/api/jobs", h)
            assert history.status == 200 and {j["id"] for j in history.json()} == {job_id}
            complete[owner] = manifest
            print("HARP_REAL_CORE_OWNER_WEBDAV_BYTES_PASS", owner, len(expected),
                  hashlib.sha256(expected).hexdigest(), flush=True)
        # Repeat the quota-error acceptance using the real Core's own
        # downloader, delivery error mapping, and retry transition.
        missing = "qa19-real-missing-folder"
        denied = alice.request.post(ROOT + "/user/api/jobs", headers=alice_headers,
            data={"url": source, "engine": "generic", "submission_id": str(uuid4()), "folder": missing},
            timeout=30000, max_redirects=0)
        assert denied.status == 409 and "Destination folder is missing" in denied.json()["detail"]
        unchanged = request(alice, "/user/api/jobs", alice_headers)
        assert unchanged.status == 200 and {j["id"] for j in unchanged.json()} == {accepted["alice"]}
        assert request(alice, "/user/api/folders?path=" + missing, alice_headers).status == 409

        def failure_notices(session, h, job_id):
            response = session.request.get(BASE + "/ocs/v2.php/apps/notifications/api/v2/notifications?format=json",
                headers={**h, "OCS-APIRequest": "true"}, timeout=15000, max_redirects=0)
            assert response.status == 200
            return [n for n in response.json()["ocs"]["data"]
                    if n.get("app") == APP and
                    "Download could not be saved" in (n.get("subject"), n.get("subjectRich")) and
                    n.get("link", "").endswith("/apps/downloader_bridge/library?job=" + job_id)]

        occ("user:setting", "alice", "files", "quota", "1 KB")
        try:
            submitted = alice.request.post(ROOT + "/user/api/jobs", headers=alice_headers,
                data={"url": source, "engine": "generic", "submission_id": str(uuid4())},
                timeout=30000, max_redirects=0)
            assert submitted.status == 202, "Real Core quota job submission HTTP " + str(submitted.status)
            failed_id = submitted.json()["id"]
            assert submitted.json()["owner_id"] == "alice" and failed_id != accepted["alice"]
            failed_path = "/user/api/jobs/" + failed_id
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                response = request(alice, failed_path, alice_headers)
                assert response.status == 200
                failed = response.json()
                if failed["status"] == "failed":
                    break
                assert failed["status"] not in ("completed", "skipped", "cancelled")
                time.sleep(2)
            else:
                raise AssertionError("Real Core did not report quota failure")
            assert "quota exceeded" in failed["error"].lower()
            assert failed["output_files"] == [] and alice_password not in response.text()
            assert request(bob, failed_path, bob_headers).status in (403, 404)
            target = BASE + "/remote.php/dav/files/alice/Downloads/" + failed_id + "/dummy.pdf"
            absent = alice.request.get(target, headers=alice_headers, timeout=15000, max_redirects=0)
            assert absent.status == 404, "Failed quota file HTTP " + str(absent.status)
            deadline = time.monotonic() + 50
            while time.monotonic() < deadline:
                notices = failure_notices(alice, alice_headers, failed_id)
                if notices:
                    break
                time.sleep(2)
            else:
                raise AssertionError("Native real Core quota notification absent")
            assert len(notices) == 1 and notices[0]["user"] == "alice"
            message = notices[0].get("message", "").lower()
            assert "quota exceeded" in message and "retry" in message
            assert alice_password not in str(notices) and source not in str(notices)
            assert not failure_notices(bob, bob_headers, failed_id)
            print("HARP_REAL_CORE_QUOTA_FAILURE_AND_OWNER_NATIVE_NOTICE_PASS", flush=True)
        finally:
            occ("user:setting", "alice", "files", "quota", "none")
        retry = alice.request.post(ROOT + failed_path + "/retry", headers=alice_headers,
                                   data={}, timeout=30000, max_redirects=0)
        assert retry.status == 202 and retry.json()["id"] == failed_id
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            response = request(alice, failed_path, alice_headers)
            assert response.status == 200
            row = response.json()
            if row["status"] == "completed":
                break
            assert row["status"] not in ("failed", "cancelled", "skipped"), "Retry did not recover"
            time.sleep(2)
        else:
            raise AssertionError("Real Core retry timed out")
        manifest = row["output_files"]
        assert len(manifest) == 1 and manifest[0]["verified"] is True
        readback = alice.request.get(target, headers=alice_headers, timeout=30000, max_redirects=0)
        assert readback.status == 200 and readback.body() == fixture_pdf_bytes()
        assert request(bob, failed_path, bob_headers).status in (403, 404)
        print("HARP_REAL_CORE_QUOTA_RETRY_VERIFIED_BYTES_PASS", flush=True)

        # Controlled real worker race: a source fixture holds curl's body until
        # the already-validated one-off folder has been removed by its owner.
        race_folder = "qa19-deleted-after-enqueue"
        race_dav = BASE + "/remote.php/dav/files/alice/" + race_folder
        created = alice.request.fetch(race_dav, method="MKCOL", headers=alice_headers,
                                      timeout=15000, max_redirects=0)
        assert created.status == 201
        gate = Path("/tmp/qa19-source/release-gate")
        assert not gate.exists()
        try:
            submitted = alice.request.post(ROOT + "/user/api/jobs", headers=alice_headers,
                data={"url": "http://qa19-source:9000/gated.pdf", "engine": "generic",
                      "submission_id": str(uuid4()), "folder": race_folder},
                timeout=30000, max_redirects=0)
            assert submitted.status == 202, "Race submission HTTP " + str(submitted.status)
            race_id = submitted.json()["id"]
            assert submitted.json()["owner_id"] == "alice"
            race_path = "/user/api/jobs/" + race_id
            # Prove the actual generic worker reached the held source; this
            # synchronization avoids relying on arbitrary sleeps or speed.
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline:
                logs = subprocess.run(["docker", "logs", "--tail", "20", "qa19-source"],
                                      capture_output=True, text=True, check=True, timeout=10)
                if "QA_GATED_CURL_WAITING" in logs.stdout + logs.stderr:
                    break
                time.sleep(1)
            else:
                raise AssertionError("Real worker did not reach held source")
            pending = request(alice, race_path, alice_headers)
            assert pending.status == 200 and pending.json()["status"] not in (
                "completed", "failed", "cancelled", "skipped")
            deleted = alice.request.delete(race_dav, headers=alice_headers,
                                           timeout=15000, max_redirects=0)
            assert deleted.status == 204, "Delete accepted destination HTTP " + str(deleted.status)
            assert request(alice, "/user/api/folders?path=" + race_folder, alice_headers).status == 409
        finally:
            gate.touch()
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            response = request(alice, race_path, alice_headers)
            assert response.status == 200
            failed = response.json()
            assert failed["owner_id"] == "alice"
            if failed["status"] == "failed":
                break
            assert failed["status"] not in ("completed", "skipped", "cancelled")
            time.sleep(2)
        else:
            raise AssertionError("Missing selected folder did not fail delivery")
        assert "folder is missing" in failed["error"].lower()
        assert failed["output_files"] == [] and alice_password not in response.text()
        assert request(alice, "/user/api/folders?path=" + race_folder, alice_headers).status == 409
        assert request(bob, race_path, bob_headers).status in (403, 404)
        print("HARP_REAL_CORE_POST_ENQUEUE_FOLDER_REMOVAL_FAIL_CLOSED_PASS", flush=True)

        restored_folder = alice.request.fetch(race_dav, method="MKCOL", headers=alice_headers,
                                              timeout=15000, max_redirects=0)
        assert restored_folder.status == 201, "Restore selected folder HTTP " + str(restored_folder.status)
        retry = alice.request.post(ROOT + race_path + "/retry", headers=alice_headers,
                                    data={}, timeout=30000, max_redirects=0)
        assert retry.status == 202 and retry.json()["id"] == race_id
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            response = request(alice, race_path, alice_headers)
            assert response.status == 200
            row = response.json()
            if row["status"] == "completed":
                break
            assert row["status"] not in ("failed", "skipped", "cancelled")
            time.sleep(2)
        else:
            raise AssertionError("Restored-folder retry timed out")
        manifest = row["output_files"]
        assert len(manifest) == 1 and manifest[0]["verified"] is True
        assert manifest[0]["filename"] == "gated.pdf"
        actual_path = "/remote.php/dav/files/alice/" + race_folder + "/" + race_id + "/gated.pdf"
        assert urlsplit(manifest[0]["path"]).path == actual_path
        readback = alice.request.get(BASE + actual_path, headers=alice_headers,
                                    timeout=30000, max_redirects=0)
        assert readback.status == 200 and readback.body() == fixture_pdf_bytes()
        assert request(bob, race_path, bob_headers).status in (403, 404)
        print("HARP_REAL_CORE_RESTORED_FOLDER_RETRY_VERIFIED_BYTES_PASS", flush=True)

        old_start = subprocess.check_output(["docker", "inspect", "qa19-core", "--format",
                                             "{{.State.StartedAt}}"], text=True).strip()
        subprocess.run(["docker", "restart", "--time", "10", "qa19-core"], check=True,
                       capture_output=True, timeout=60)
        new_start = subprocess.check_output(["docker", "inspect", "qa19-core", "--format",
                                             "{{.State.StartedAt}}"], text=True).strip()
        assert old_start != new_start
        for session, h, owner, _ in owners:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                try:
                    restored = request(session, "/user/api/jobs/" + accepted[owner], h)
                except ProbeTransportError:
                    time.sleep(2)
                    continue
                if restored.status == 200:
                    break
                assert restored.status in (502, 503), "Restart HTTP " + str(restored.status)
                time.sleep(2)
            else:
                raise AssertionError("Real Core restart readiness unavailable")
            row = restored.json()
            assert row["owner_id"] == owner and row["status"] == "completed"
            assert row["output_files"] == [complete[owner]]
            settings = session.request.put(ROOT + "/user/api/settings", headers=h,
                data={"app_password": ""}, timeout=15000, max_redirects=0)
            assert settings.status == 200 and settings.json()["app_password_configured"] is False
        print("HARP_REAL_CORE_RESTART_PERSISTENCE_AND_CREDENTIAL_REMOVAL_PASS", flush=True)
        grant("")
        assert request(alice, "/user/api/me", alice_headers).status == 403
        assert request(bob, "/user/api/me", bob_headers).status == 403
        occ("app_api:app:disable", APP)
        time.sleep(4)
        assert request(context, "/api/v1/jobs", headers).status in (401, 403, 404, 503)
        occ("app_api:app:unregister", APP)
        assert subprocess.run(["docker", "inspect", "nc_app_" + APP], capture_output=True).returncode != 0
        browser.close()
        print("HARP_REAL_CORE_SIGNED_TWO_OWNER_DELIVERY_PASS", flush=True)
        raise SystemExit(0)

    grant("alice")
    me = request(alice, "/user/api/me", alice_headers)
    assert me.status == 200 and me.json() == {"user_id": "alice", "entitled": True}
    assert request(bob, "/user/api/me", bob_headers).status == 403
    for session, h in ((alice, alice_headers), (bob, bob_headers)):
        assert request(session, "/api/v1/jobs", h).status == 403
        assert request(session, "/admin/api/entitlements", h).status == 403
    print("HARP_SIGNED_USER_ENTITLEMENT_AND_ADMIN_BOUNDARY_PASS", flush=True)
    grant("bob")
    assert request(alice, "/user/api/me", alice_headers).status == 403
    me = request(bob, "/user/api/me", bob_headers)
    assert me.status == 200 and me.json() == {"user_id": "bob", "entitled": True}
    # Both users entitled: exercise real signed Nextcloud Files access, not
    # a mock folder response. Create private folders using each user's own
    # authenticated WebDAV session, then read via the actual ExApp.
    grant("alice,bob")
    for session, h, owner in ((alice, alice_headers, "alice"), (bob, bob_headers, "bob")):
        folder = "haRP-private-" + owner
        response = session.request.fetch(BASE + "/remote.php/dav/files/" + owner + "/" + folder,
                                         method="MKCOL", headers=h, timeout=15000,
                                         max_redirects=0)
        assert response.status == 201, "Own WebDAV MKCOL: " + str(response.status)
    for session, h, owner, other in ((alice, alice_headers, "alice", "bob"),
                                      (bob, bob_headers, "bob", "alice")):
        listing = request(session, "/user/api/folders", h)
        assert listing.status == 200, "Signed Files listing: " + str(listing.status)
        paths = {row["path"] for row in listing.json()["folders"]}
        assert "haRP-private-" + owner in paths
        assert "haRP-private-" + other not in paths
        denied_folder = request(session, "/user/api/folders?path=haRP-private-" + other, h)
        assert denied_folder.status == 409, "Foreign folder lookup: " + str(denied_folder.status)
        print("HARP_SIGNED_FILES_OWNER_BOUNDARY_PASS", owner, flush=True)
    job_ids = {"alice": "a1111111-1111-4111-8111-111111111111", "bob": "b2222222-2222-4222-8222-222222222222"}
    # The mock deliberately returns foreign detail records; the actual
    # gateway must enforce ownership, even if the Core returns one.
    for session, h, owner, other in ((alice, alice_headers, "alice", "bob"),
                                      (bob, bob_headers, "bob", "alice")):
        for query in ("", "?owner_id=" + other):
            rows = request(session, "/user/api/jobs" + query, h)
            assert rows.status == 200, "Owner history: " + str(rows.status)
            assert [row["id"] for row in rows.json()] == [job_ids[owner]]
        own = request(session, "/user/api/jobs/" + job_ids[owner], h)
        assert own.status == 200, "Own job HTTP " + str(own.status)
        assert own.json()["id"] == job_ids[owner]
        foreign = request(session, "/user/api/jobs/" + job_ids[other], h)
        assert foreign.status in (403, 404), "Foreign job: " + str(foreign.status)
        print("HARP_SIGNED_JOB_OWNER_BOUNDARY_PASS", owner, flush=True)
    # The mock accepts any valid job cancellation; the gateway must reject
    # foreign mutations before forwarding them. Read back both records.
    for session, h, owner, other in ((alice, alice_headers, "alice", "bob"),
                                      (bob, bob_headers, "bob", "alice")):
        denied = session.request.post(ROOT + "/user/api/jobs/" + job_ids[other] + "/cancel",
                                      headers=h, data={}, timeout=15000, max_redirects=0)
        assert denied.status in (403, 404), "Foreign cancel: " + str(denied.status)
    for session, h, owner in ((alice, alice_headers, "alice"), (bob, bob_headers, "bob")):
        own = request(session, "/user/api/jobs/" + job_ids[owner], h)
        assert own.status == 200 and own.json()["status"] == "queued"
    for session, h, owner in ((alice, alice_headers, "alice"), (bob, bob_headers, "bob")):
        cancelled = session.request.post(ROOT + "/user/api/jobs/" + job_ids[owner] + "/cancel",
                                         headers=h, data={}, timeout=15000, max_redirects=0)
        assert cancelled.status == 202, "Own cancel: " + str(cancelled.status)
        own = request(session, "/user/api/jobs/" + job_ids[owner], h)
        assert own.status == 200 and own.json()["status"] == "cancelled"
        print("HARP_SIGNED_JOB_MUTATION_BOUNDARY_PASS", owner, flush=True)
    # Both signed users write distinct non-secret preferences while entitled.
    prefs = {
        "alice": {"destination_folder": "haRP-private-alice", "existing_file_behavior": "skip",
                  "notify_finished": False, "notify_failed": True},
        "bob": {"destination_folder": "haRP-private-bob", "existing_file_behavior": "rename",
                "notify_finished": True, "notify_failed": False},
    }
    def check_preferences(session, h, owner):
        result = request(session, "/user/api/settings", h)
        assert result.status == 200, "Personal settings HTTP " + str(result.status)
        assert {k: result.json()[k] for k in prefs[owner]} == prefs[owner]
        assert "app_password" not in result.json()
    for session, h, owner in ((alice, alice_headers, "alice"), (bob, bob_headers, "bob")):
        result = session.request.put(ROOT + "/user/api/settings", headers=h,
                                     data=prefs[owner], timeout=15000, max_redirects=0)
        assert result.status == 200, "Save preferences HTTP " + str(result.status)
    check_preferences(alice, alice_headers, "alice")
    check_preferences(bob, bob_headers, "bob")
    rejected = alice.request.put(ROOT + "/user/api/settings", headers=alice_headers,
                                  data={"owner_id": "bob", "notify_finished": True},
                                  timeout=15000, max_redirects=0)
    assert rejected.status == 422, "Forged preferences owner HTTP " + str(rejected.status)
    check_preferences(alice, alice_headers, "alice")
    check_preferences(bob, bob_headers, "bob")
    # Persist a non-default entitlement across an actual container restart.
    grant("alice")
    container = "nc_app_" + APP
    def started_at():
        return subprocess.check_output(
            ["docker", "inspect", "--format", "{{.State.StartedAt}}", container],
            text=True, timeout=15).strip()
    before = started_at()
    subprocess.run(["docker", "restart", "--time", "10", container],
                   check=True, timeout=60, capture_output=True)
    assert started_at() != before, "Container did not restart"
    for attempt in range(20):
        try:
            me = request(alice, "/user/api/me", alice_headers)
        except ProbeTransportError:
            if attempt == 19:
                raise
            time.sleep(2)
            continue
        if me.status not in (502, 503):
            break
        time.sleep(2)
    assert me.status == 200 and me.json() == {"user_id": "alice", "entitled": True}
    assert request(bob, "/user/api/me", bob_headers).status == 403
    persisted = request(context, "/admin/api/entitlements", headers)
    assert persisted.status == 200 and persisted.json()["allowed_users"] == "alice"
    listing = request(alice, "/user/api/folders", alice_headers)
    assert listing.status == 200
    assert "haRP-private-alice" in {row["path"] for row in listing.json()["folders"]}
    print("HARP_RESTART_ENTITLEMENT_AND_FILES_PERSISTENCE_PASS", flush=True)
    check_preferences(alice, alice_headers, "alice")
    assert request(bob, "/user/api/settings", bob_headers).status == 403
    grant("alice,bob")
    check_preferences(alice, alice_headers, "alice")
    check_preferences(bob, bob_headers, "bob")
    print("HARP_PERSONAL_SETTINGS_RESTART_ISOLATION_PASS", flush=True)
    # Route overrides must resolve against the signed user's own Files.
    route = "video"
    def save_route(session, h, value):
        return session.request.put(ROOT + "/user/api/settings", headers=h,
                                   data={"destination_routes": {route: value}},
                                   timeout=15000, max_redirects=0)
    def read_route(session, h, owner):
        result = request(session, "/user/api/settings", h)
        assert result.status == 200
        assert result.json()["destination_route_overrides"][route] == "haRP-private-" + owner
    for session, h, owner in ((alice, alice_headers, "alice"), (bob, bob_headers, "bob")):
        result = save_route(session, h, "haRP-private-" + owner)
        assert result.status == 200, "Own route HTTP " + str(result.status)
    for session, h, owner, other in ((alice, alice_headers, "alice", "bob"),
                                      (bob, bob_headers, "bob", "alice")):
        result = save_route(session, h, "haRP-private-" + other)
        assert result.status == 422, "Foreign route HTTP " + str(result.status)
        read_route(session, h, owner)
    result = save_route(alice, alice_headers, None)
    assert result.status == 200
    assert route not in result.json()["destination_route_overrides"]
    read_route(bob, bob_headers, "bob")
    print("HARP_SIGNED_DESTINATION_ROUTE_BOUNDARY_PASS", flush=True)
    # A mixed valid/invalid patch must not commit the valid fields first.
    # Check the whole returned settings document independently for both users.
    def settings_snapshot(session, h):
        response = request(session, "/user/api/settings", h)
        assert response.status == 200
        return response.json()
    before_alice = settings_snapshot(alice, alice_headers)
    before_bob = settings_snapshot(bob, bob_headers)
    for patch in (
        {"destination_folder": "haRP-private-bob", "existing_file_behavior": "overwrite"},
        {"notify_finished": True, "notify_failed": "false"},
        {"destination_folder": "haRP-private-bob", "destination_routes": {route: "haRP-private-bob"}},
        {"notify_finished": True, "default_video_quality": "invalid"},
    ):
        rejected = alice.request.put(ROOT + "/user/api/settings", headers=alice_headers,
                                     data=patch, timeout=15000, max_redirects=0)
        assert rejected.status == 422, "Invalid mixed patch HTTP " + str(rejected.status)
        assert settings_snapshot(alice, alice_headers) == before_alice
        assert settings_snapshot(bob, bob_headers) == before_bob
    print("HARP_SETTINGS_INVALID_PATCH_NO_MUTATION_PASS", flush=True)
    # Exercise actual Nextcloud group membership, not synthetic identity headers.
    group = "harp-qa-entitled"
    occ("group:add", group)
    occ("group:adduser", group, "alice")
    def set_group(value, users=""):
        return context.request.put(ROOT + "/admin/api/entitlements", headers=headers,
                                   data={"allowed_users": users, "allowed_groups": value},
                                   timeout=15000, max_redirects=0)
    result = set_group(group)
    assert result.status == 200 and result.json() == {"allowed_users": "", "allowed_groups": group}
    assert request(alice, "/user/api/me", alice_headers).status == 200
    assert request(bob, "/user/api/me", bob_headers).status == 403
    result = set_group("harp-qa-nonexistent", "bob")
    assert result.status == 422, "Unknown group HTTP " + str(result.status)
    result = request(context, "/admin/api/entitlements", headers)
    assert result.status == 200 and result.json() == {"allowed_users": "", "allowed_groups": group}
    occ("group:adduser", group, "bob")
    assert request(bob, "/user/api/me", bob_headers).status == 200
    occ("group:removeuser", group, "alice")
    assert request(alice, "/user/api/me", alice_headers).status == 403
    assert request(bob, "/user/api/me", bob_headers).status == 200
    grant("alice,bob")
    print("HARP_LIVE_GROUP_MEMBERSHIP_ENTITLEMENT_PASS", flush=True)
    # Admin readiness must reveal only connection status, not stored values.
    # Use a fresh synthetic marker, never a real WebDAV credential.
    marker = "qa-readiness-" + secrets.token_hex(24)
    def save_password(session, h, value):
        response = session.request.put(ROOT + "/user/api/settings", headers=h,
                                       data={"app_password": value}, timeout=15000,
                                       max_redirects=0)
        assert response.status == 200, "Connection setting HTTP " + str(response.status)
        assert "app_password" not in response.json()
        assert marker not in response.text(), "Credential exposed in settings response"
        return response.json()
    assert save_password(alice, alice_headers, marker)["app_password_configured"] is True
    assert save_password(bob, bob_headers, "")["app_password_configured"] is False
    result = set_group(group, "alice")
    assert result.status == 200
    def readiness():
        response = request(context, "/admin/api/files-connections", headers)
        assert response.status == 200, "Admin readiness HTTP " + str(response.status)
        assert marker not in response.text(), "Credential exposed in readiness"
        return response.json()
    data = readiness()
    assert data["partial"] is False
    rows = {row["user_id"]: row for row in data["users"]}
    assert set(rows) == {"alice", "bob"}
    assert rows["alice"] == {"user_id": "alice", "via_groups": [],
                             "explicit": True, "connection": "connected"}
    assert rows["bob"] == {"user_id": "bob", "via_groups": [group],
                           "explicit": False, "connection": "not_connected"}
    assert data["groups"] == [{"name": group, "members_checked": 1,
                              "connected": 0, "not_connected": 1,
                              "unknown": 0, "partial": False}]
    for session, h in ((alice, alice_headers), (bob, bob_headers)):
        assert request(session, "/admin/api/files-connections", h).status == 403
    # A fresh unauthenticated context avoids any session state from previous
    # anonymous probes. Check the actual denial status; do not treat 5xx as
    # authorization success or merely check absence of a credential.
    # The upstream default blacklist is 10 failures in 300 seconds.
    # This cumulative suite deliberately generates many denials from one
    # runner IP. Wait out that window before measuring an independent
    # anonymous request; keep the production brute-force policy intact.
    print("HARP_WAIT_FOR_DEFAULT_BLACKLIST_WINDOW", flush=True)
    time.sleep(305)
    assert readiness() == data, "Readiness unavailable before isolated anonymous probe"
    fresh_anonymous = browser.new_context()
    try:
        denied = request(fresh_anonymous, "/admin/api/files-connections")
        print("HARP_ANONYMOUS_FILES_READINESS_HTTP", denied.status, flush=True)
        assert marker not in denied.text(), "Credential exposed in anonymous response"
        # Preserve the strict acceptance criterion, but defer the assertion
        # until after credential removal and lifecycle checks for evidence.
        anonymous_readiness_status = denied.status
    finally:
        fresh_anonymous.close()
    # Distinguish application death from an unavailable HaRP frontend.
    # Inspect only process names and socket metadata; never dump env or logs.
    if anonymous_readiness_status == 502:
        for attempt in range(6):
            state = subprocess.check_output(
                ["docker", "inspect", "--format", "{{.State.Status}} {{.State.ExitCode}} {{.RestartCount}}", container],
                text=True, timeout=15).strip()
            print("HARP_POST_ANONYMOUS_CONTAINER", state, flush=True)
            processes = subprocess.run(["docker", "top", container, "-eo", "comm"],
                                       capture_output=True, text=True, timeout=15)
            names = processes.stdout.splitlines()
            print("HARP_POST_ANONYMOUS_PROCESS_COUNTS",
                  sum("frpc" in n for n in names),
                  sum("python" in n for n in names), flush=True)
            local = subprocess.run(
                ["docker", "exec", container, "python", "-c",
                 "import socket; s=socket.socket(socket.AF_UNIX); s.settimeout(3); s.connect('/tmp/exapp.sock'); s.close()"],
                capture_output=True, timeout=10)
            print("HARP_POST_ANONYMOUS_LOCAL_SOCKET", local.returncode, flush=True)
            try:
                probe = request(context, "/admin/api/files-connections", headers)
                print("HARP_POST_ANONYMOUS_AUTH_HTTP", probe.status, flush=True)
                if probe.status == 200:
                    break
            except ProbeTransportError:
                print("HARP_POST_ANONYMOUS_TRANSPORT_ERROR", flush=True)
            time.sleep(2)
    assert readiness() == data, "Readiness changed after anonymous probe"
    assert save_password(alice, alice_headers, "")["app_password_configured"] is False
    rows = {row["user_id"]: row for row in readiness()["users"]}
    assert rows["alice"]["connection"] == "not_connected"
    grant("alice,bob")
    print("HARP_ADMIN_FILES_READINESS_REDACTION_AND_REMOVAL_PASS", flush=True)
    # Verify the real administrator directory, including bounded pagination.
    # Run after the existing blacklist isolation window. The invalid query
    # responses originate in the ExApp; preserve the upstream rate policy.
    directory_path = "/admin/api/entitlement-directory"
    def directory(query):
        result = request(context, directory_path + "?" + query, headers)
        assert result.status == 200, "Directory HTTP " + str(result.status)
        return result.json()
    grants_before = request(context, "/admin/api/entitlements", headers)
    assert grants_before.status == 200
    assert directory("kind=user&q=ALICE") == {"items": ["alice"], "has_more": False}
    assert directory("kind=group&q=HARP-QA-ENTITLED") == {"items": [group], "has_more": False}
    all_users = directory("kind=user&limit=50")
    assert set(all_users["items"]) == {"admin", "alice", "bob"}
    assert all_users["items"] == sorted(all_users["items"], key=str.casefold)
    assert all_users["has_more"] is False
    for offset, identity in enumerate(all_users["items"]):
        assert directory("kind=user&limit=1&offset=" + str(offset)) == {
            "items": [identity], "has_more": offset + 1 < len(all_users["items"])}
    assert directory("kind=user&offset=3") == {"items": [], "has_more": False}
    for query in ("kind=user&limit=0", "kind=user&limit=51",
                  "kind=user&offset=-1", "kind=user&offset=100001",
                  "kind=user&q=" + "a" * 257):
        invalid = request(context, directory_path + "?" + query, headers)
        assert invalid.status == 422, "Invalid directory query HTTP " + str(invalid.status)
    for session, h in ((alice, alice_headers), (bob, bob_headers)):
        assert request(session, directory_path + "?kind=user", h).status == 403
    grants_after = request(context, "/admin/api/entitlements", headers)
    assert grants_after.status == 200 and grants_after.json() == grants_before.json()
    print("HARP_ADMIN_ENTITLEMENT_DIRECTORY_BOUNDARIES_PASS", flush=True)

    # Reuse the disposable Core's existing completion protocol. Its HaRP
    # adapter writes fixed PDF bytes using the signed submission's forwarded
    # WebDAV credential; this runner checks independently via Alice's browser.
    # This proves the HaRP/ExApp/Nextcloud wire, not a real Core worker.
    submission = {"url": HARP_DELIVERY_SOURCE, "engine": "generic",
                  "submission_id": HARP_DELIVERY_SUBMISSION}
    def submit(session, h, payload):
        return session.request.post(ROOT + "/user/api/jobs", headers=h, data=payload,
                                    timeout=60000, max_redirects=0)
    assert submit(alice, alice_headers, submission).status == 409
    assert submit(bob, bob_headers, submission).status == 409
    setup = alice.request.put(ROOT + "/user/api/settings", headers=alice_headers,
                              data={"app_password": alice_password, "destination_folder": "Downloads"},
                              timeout=15000, max_redirects=0)
    assert setup.status == 200 and setup.json()["app_password_configured"] is True
    assert alice_password not in setup.text()
    assert setup.json()["first_download_verified"] is False
    for forged in ({"owner_id": "bob"}, {"delivery": {"username": "bob"}}):
        assert submit(alice, alice_headers, {**submission, **forged}).status == 422
    path = "/user/api/jobs/" + HARP_DELIVERY_JOB_ID
    before_jobs = request(alice, "/user/api/jobs", alice_headers)
    assert before_jobs.status == 200
    assert [row["id"] for row in before_jobs.json()] == [job_ids["alice"]]
    created = submit(alice, alice_headers, submission)
    assert created.status == 202, "Signed submission HTTP " + str(created.status)
    assert alice_password not in created.text()
    job = created.json()
    assert job["id"] == HARP_DELIVERY_JOB_ID and job["owner_id"] == "alice"
    assert job["url"] == HARP_DELIVERY_SOURCE and job["engine"] == "generic"
    assert job["delivery"] == {"mode": "webdav", "folder": "Downloads"}
    assert job["status"] == "queued" and job["output_files"] == []
    queued = request(alice, path, alice_headers)
    assert queued.status == 200 and queued.json()["status"] == "queued"
    assert settings_snapshot(alice, alice_headers)["first_download_verified"] is False

    def fixture_transition(action, field, expected=True):
        # The fixture token stays inside its Docker container.
        script = (
            "import json,os;from urllib.request import Request,urlopen;"
            "response=urlopen(Request('http://127.0.0.1:8080/fixture/" + action + "',"
            "method='POST',headers={'X-API-Key':os.environ['MOCK_CORE_TOKEN']}),timeout=20);"
            "assert response.status==200 and json.load(response)[" + repr(field) + "] is " + repr(expected)
        )
        subprocess.run(["docker", "exec", "qa19-core", "python", "-c", script],
                       check=True, capture_output=True, timeout=30)

    # The mock deliberately enters a synthetic verification wait; only the
    # actual ExApp background tracker may publish the native notification.
    # Inspect the per-user Nextcloud OCS store, not a mock notification route.
    notifications_url = BASE + "/ocs/v2.php/apps/notifications/api/v2/notifications?format=json"

    def notices(session, h, subject):
        result = session.request.get(notifications_url,
                                     headers={**h, "OCS-APIRequest": "true"},
                                     timeout=15000, max_redirects=0)
        assert result.status == 200, "Native notification OCS HTTP " + str(result.status)
        rows = result.json()["ocs"]["data"]
        assert isinstance(rows, list)
        return [row for row in rows
                if row.get("app") == APP and
                subject in (row.get("subject"), row.get("subjectRich"))]

    verification_subject = "Download needs verification"
    assert not notices(alice, alice_headers, verification_subject)
    assert not notices(bob, bob_headers, verification_subject)
    fixture_transition("verification-wait", "fixture_waiting")
    try:
        # The 120-second synthetic challenge exceeds the bounded polling
        # window and one subsequent complete tracker interval.
        waiting = request(alice, path, alice_headers)
        assert waiting.status == 200 and waiting.json()["status"] == "captcha-waiting"
        deadline = time.monotonic() + 50
        while time.monotonic() < deadline:
            native = notices(alice, alice_headers, verification_subject)
            if native:
                break
            time.sleep(2)
        else:
            raise AssertionError("Native verification notification not received")
        assert len(native) == 1
        assert native[0]["user"] == "alice"
        assert native[0]["link"].endswith("/apps/downloader_bridge/library?job=" + HARP_DELIVERY_JOB_ID)
        assert HARP_DELIVERY_SOURCE not in str(native) and alice_password not in str(native)
        assert not notices(bob, bob_headers, verification_subject)
        time.sleep(10)  # More than one full tracker monitor interval.
        after = notices(alice, alice_headers, verification_subject)
        assert len(after) == 1 and after[0]["notification_id"] == native[0]["notification_id"]
        assert not notices(bob, bob_headers, verification_subject)
        print("HARP_NATIVE_OWNER_VERIFICATION_NOTIFICATION_FIXTURE_PASS", flush=True)
    finally:
        fixture_transition("verification-resume", "fixture_waiting", False)
    resumed = request(alice, path, alice_headers)
    assert resumed.status == 200 and resumed.json()["status"] == "queued"
    assert resumed.json()["engine"] == "generic"
    fixture_transition("mark-delivering", "fixture_delivering")
    delivering = request(alice, path, alice_headers)
    assert delivering.status == 200 and delivering.json()["status"] == "delivering"
    assert delivering.json()["output_files"] == []
    assert settings_snapshot(alice, alice_headers)["first_download_verified"] is False
    relative_file = "/Downloads/" + HARP_DELIVERY_JOB_ID + "/dummy.pdf"
    file_url = BASE + "/remote.php/dav/files/alice" + relative_file
    file_response = alice.request.get(file_url, headers=alice_headers, timeout=30000,
                                      max_redirects=0)
    assert file_response.status == 200, "WebDAV readback HTTP " + str(file_response.status)
    expected = fixture_pdf_bytes()
    actual = file_response.body()
    assert len(actual) == len(expected) and actual == expected
    assert hashlib.sha256(actual).digest() == hashlib.sha256(expected).digest()
    foreign_file = bob.request.get(file_url, headers=bob_headers, timeout=15000,
                                   max_redirects=0)
    assert foreign_file.status in (403, 404), "Foreign DAV HTTP " + str(foreign_file.status)
    assert request(bob, path, bob_headers).status in (403, 404)
    bob_jobs = request(bob, "/user/api/jobs", bob_headers)
    assert bob_jobs.status == 200 and [row["id"] for row in bob_jobs.json()] == [job_ids["bob"]]
    print("HARP_SIGNED_WEBDAV_BYTES_VERIFIED", len(actual),
          hashlib.sha256(actual).hexdigest(), flush=True)
    # No simulated verified-completion manifest is emitted before the real
    # GET, content equality, hash and independent owner boundary checks.
    fixture_transition("complete-after-dav-readback", "fixture_completed")
    # Prove background reconciliation without a history GET (which also
    # reconciles onboarding by design). Alice opted out of finished notices.
    deadline = time.monotonic() + 50
    while time.monotonic() < deadline:
        if settings_snapshot(alice, alice_headers)["first_download_verified"]:
            break
        time.sleep(2)
    else:
        raise AssertionError("Background tracker did not verify onboarding")
    assert not notices(alice, alice_headers, "Download complete")
    assert not notices(bob, bob_headers, "Download complete")
    assert settings_snapshot(bob, bob_headers)["first_download_verified"] is False
    print("HARP_BACKGROUND_VERIFIED_ONBOARDING_AND_FINISHED_OPTOUT_PASS", flush=True)
    completed = request(alice, "/user/api/jobs", alice_headers)
    assert completed.status == 200 and alice_password not in completed.text()
    rows = {row["id"]: row for row in completed.json()}
    assert set(rows) == {job_ids["alice"], HARP_DELIVERY_JOB_ID}
    delivered = rows[HARP_DELIVERY_JOB_ID]
    assert delivered["owner_id"] == "alice" and delivered["status"] == "completed"
    assert delivered["output_files"] == [{
        "filename": "dummy.pdf", "size_bytes": len(actual), "verified": True,
        "path": HARP_DAV_ROOT + relative_file,
    }]
    assert settings_snapshot(alice, alice_headers)["first_download_verified"] is True
    assert settings_snapshot(bob, bob_headers)["first_download_verified"] is False
    # Explicit unknown destination must be rejected by the real signed Files
    # preflight, not auto-created or forwarded to the fixture Core.
    missing = "qa19-explicit-missing-folder"
    denied = submit(alice, alice_headers, {**submission, "folder": missing,
                                          "submission_id": HARP_QUOTA_SUBMISSION})
    assert denied.status == 409, "Missing destination HTTP " + str(denied.status)
    assert "Destination folder is missing" in denied.json()["detail"]
    assert request(alice, "/user/api/folders?path=" + missing, alice_headers).status == 409
    unchanged = request(alice, "/user/api/jobs", alice_headers)
    assert unchanged.status == 200 and {row["id"] for row in unchanged.json()} == set(rows)
    print("HARP_EXPLICIT_MISSING_DESTINATION_REJECTED_PASS", flush=True)

    # Real Nextcloud quota enforcement; a separate accepted signed job is
    # returned failed only if the mock worker's actual DAV write saw 507.
    # Preserve the already completed record and use the real tracker/OCS.
    failure_subject = "Download could not be saved"
    assert not notices(alice, alice_headers, failure_subject)
    assert not notices(bob, bob_headers, failure_subject)
    occ("user:setting", "alice", "files", "quota", "1 KB")
    try:
        failed_response = submit(alice, alice_headers, {
            **submission, "submission_id": HARP_QUOTA_SUBMISSION})
        assert failed_response.status == 202, "Quota submission HTTP " + str(failed_response.status)
        failure = failed_response.json()
        assert failure["id"] == HARP_QUOTA_JOB_ID and failure["owner_id"] == "alice"
        assert failure["status"] == "failed" and failure["output_files"] == []
        assert failure["error"] == "WebDAV delivery returned HTTP 507"
        assert alice_password not in failed_response.text()
        failed_path = "/user/api/jobs/" + HARP_QUOTA_JOB_ID
        failed_read = request(alice, failed_path, alice_headers)
        assert failed_read.status == 200 and failed_read.json() == failure
        assert request(bob, failed_path, bob_headers).status in (403, 404)
        quota_file = BASE + "/remote.php/dav/files/alice/Downloads/" + HARP_QUOTA_JOB_ID + "/dummy.pdf"
        absent = alice.request.get(quota_file, headers=alice_headers, timeout=15000, max_redirects=0)
        assert absent.status == 404, "Failed quota file HTTP " + str(absent.status)
        deadline = time.monotonic() + 50
        while time.monotonic() < deadline:
            failures = notices(alice, alice_headers, failure_subject)
            if failures:
                break
            time.sleep(2)
        else:
            raise AssertionError("Quota failure notification not received")
        assert len(failures) == 1 and failures[0]["user"] == "alice"
        assert "quota exceeded" in failures[0].get("message", "").lower()
        assert "retry" in failures[0].get("message", "").lower()
        assert failures[0]["link"].endswith("/apps/downloader_bridge/library?job=" + HARP_QUOTA_JOB_ID)
        assert alice_password not in str(failures) and HARP_DELIVERY_SOURCE not in str(failures)
        assert not notices(bob, bob_headers, failure_subject)
        time.sleep(10)
        repeated = notices(alice, alice_headers, failure_subject)
        assert len(repeated) == 1 and repeated[0]["notification_id"] == failures[0]["notification_id"]
        remaining = request(alice, "/user/api/jobs", alice_headers)
        assert remaining.status == 200
        records = {row["id"]: row for row in remaining.json()}
        assert records[HARP_DELIVERY_JOB_ID] == delivered and records[HARP_QUOTA_JOB_ID] == failure
        bob_history = request(bob, "/user/api/jobs", bob_headers)
        assert bob_history.status == 200 and [row["id"] for row in bob_history.json()] == [job_ids["bob"]]
        print("HARP_REAL_DAV_QUOTA_507_AND_OWNER_NOTIFICATION_PASS", flush=True)
    finally:
        occ("user:setting", "alice", "files", "quota", "none")

    cleanup = alice.request.put(ROOT + "/user/api/settings", headers=alice_headers,
                                data={"app_password": "", "destination_folder": prefs["alice"]["destination_folder"]},
                                timeout=15000, max_redirects=0)
    assert cleanup.status == 200 and cleanup.json()["app_password_configured"] is False
    print("HARP_SIGNED_JOB_SUBMISSION_AND_WEBDAV_DELIVERY_FIXTURE_PASS", flush=True)

    grant("")
    assert request(alice, "/user/api/me", alice_headers).status == 403
    assert request(bob, "/user/api/me", bob_headers).status == 403
    print("HARP_ENTITLEMENT_REVOCATION_AND_IDENTITY_SWITCH_PASS", flush=True)
    # A restart must not resurrect a revoked entitlement, including for
    # a previously entitled browser session with a valid Nextcloud login.
    before = started_at()
    subprocess.run(["docker", "restart", "--time", "10", container],
                   check=True, timeout=60, capture_output=True)
    assert started_at() != before, "Container did not restart"
    for attempt in range(20):
        try:
            persisted = request(context, "/admin/api/entitlements", headers)
        except ProbeTransportError:
            if attempt == 19:
                raise
            time.sleep(2)
            continue
        if persisted.status not in (502, 503):
            break
        time.sleep(2)
    assert persisted.status == 200 and persisted.json()["allowed_users"] == ""
    for session, h, owner in ((alice, alice_headers, "alice"), (bob, bob_headers, "bob")):
        for path in ("/user/api/me", "/user/api/folders", "/user/api/jobs",
                     "/user/api/jobs/" + job_ids[owner]):
            denied = request(session, path, h)
            assert denied.status == 403, "Revoked session " + owner + " HTTP " + str(denied.status)
    grant("alice")
    me = request(alice, "/user/api/me", alice_headers)
    assert me.status == 200 and me.json() == {"user_id": "alice", "entitled": True}
    assert request(bob, "/user/api/me", bob_headers).status == 403
    grant("")
    assert request(alice, "/user/api/me", alice_headers).status == 403
    print("HARP_REVOKED_SESSION_RESTART_BOUNDARY_PASS", flush=True)
    alice.close()
    bob.close()
    occ("app_api:app:disable", APP)
    time.sleep(4)
    denied = request(context, "/api/v1/jobs", headers)
    assert denied.status in (401, 403, 404, 503), denied.status
    print("HARP_DOWNLOADER_DISABLED_PASS", flush=True)
    # The cumulative suite has intentionally made many denied requests from
    # one client address. The upstream default blacklist expires after 300s.
    # Isolate this lifecycle probe in a fresh default window; neither the
    # threshold nor the lifetime is changed. Keep the ExApp disabled during
    # the wait so no positive probe can be mistaken for re-enabled readiness.
    print("HARP_WAIT_FOR_DEFAULT_BLACKLIST_WINDOW_BEFORE_REENABLE", flush=True)
    time.sleep(305)
    occ("app_api:app:enable", APP)
    time.sleep(4)
    # Require the reserved-route denial AGAIN after re-enable, followed by
    # the same exact authenticated jobs marker. No denial retry or 5xx
    # acceptance on ordinary jobs. This does not certify availability under
    # sustained blacklist pressure from a shared client identity.
    enabled(probe_reserved_heartbeat=True)
    print("HARP_RESERVED_HEARTBEAT_AFTER_REENABLE_AND_AUTH_RECOVERY_PASS", flush=True)
    print("HARP_DOWNLOADER_REENABLED_PASS", flush=True)
    occ("app_api:app:unregister", APP)
    result = subprocess.run(["docker", "inspect", "nc_app_" + APP], capture_output=True)
    assert result.returncode != 0, "ExApp container still registered"
    time.sleep(4)
    denied = request(context, "/api/v1/jobs", headers)
    assert denied.status in (401, 403, 404, 503), denied.status
    print("HARP_DOWNLOADER_REMOVAL_PASS", flush=True)
    browser.close()
    assert anonymous_readiness_status in (401, 403, 404, 302), (
        "Anonymous readiness HTTP " + str(anonymous_readiness_status)
    )
    print("HARP_ANONYMOUS_FILES_READINESS_DENIAL_PASS", flush=True)

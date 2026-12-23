"""Deterministic disposable test origin for the Nextcloud AppAPI gateway.

Never deploy this fixture as a real core service: it only verifies that the
ExApp forwards a request with its server-side key, not user credentials.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError


# Controlled CI fixture state only, never a production core implementation.
# Completion is published only after the runner independently verifies an
# actual byte-for-byte Nextcloud WebDAV upload.
_STATE_LOCK = Lock()
_HARP_CANCELLED = set()
_HARP_JOB_IDS = {"alice": "a1111111-1111-4111-8111-111111111111", "bob": "b2222222-2222-4222-8222-222222222222"}
_TEST_JOB: dict | None = None
HARP_DELIVERY_JOB_ID = "c3333333-3333-4333-8333-333333333333"
HARP_DELIVERY_SUBMISSION = "8f07d4f4-e52a-4b70-892b-ced96dd9d000"
HARP_DELIVERY_SOURCE = "https://example.test/dummy.pdf"
HARP_QUOTA_JOB_ID = "c4444444-4444-4444-8444-444444444444"
HARP_QUOTA_SUBMISSION = "8f07d4f4-e52a-4b70-892b-ced96dd9d001"
_HARP_QUOTA_JOB: dict | None = None
HARP_DAV_ROOT = "http://qa19-nc/remote.php/dav/files/alice"


def fixture_pdf_bytes():
    data = b"%PDF-1.4\n" + b"Verified disposable Nextcloud fixture\n"
    return data + b"X" * (13264 - len(data))


def write_harp_dav_fixture(delivery, job_id=HARP_DELIVERY_JOB_ID):
    """Simulated worker: use only the exact disposable DAV destination and
    forwarded owner credential. The runner must independently GET the file.
    Never retain the credential or expose it in any result.
    """
    assert delivery["webdav_url"] == HARP_DAV_ROOT
    authorization = "Basic " + base64.b64encode(
        ("alice:" + delivery["app_password"]).encode()
    ).decode()
    directory = HARP_DAV_ROOT + "/Downloads/" + job_id + "/"
    with urlopen(Request(directory, method="MKCOL",
                         headers={"Authorization": authorization}), timeout=20) as response:
        if response.status != 201:
            raise RuntimeError("DAV fixture directory not created")
    with urlopen(Request(directory + "dummy.pdf", data=fixture_pdf_bytes(), method="PUT",
                         headers={"Authorization": authorization,
                                  "Content-Type": "application/pdf"}), timeout=20) as response:
        if response.status != 201:
            raise RuntimeError("DAV fixture file not created")

_COOKIE_RECORDS: dict[str, dict] = {}
_COOKIE_PREFIX = 'nc-' + hashlib.sha256(b'alice').hexdigest()[:24] + '-'
_COOKIE_NAMES = {_COOKIE_PREFIX + site + '.txt' for site in ('alpha.example', 'beta.example', 'provided-fixture.example')}
_SERVICE_MODES = {"pyload": "off", "cobalt": "off"}
# Disposable per-scope state, written only by the fixture connection route.
_TELEGRAM_CONNECTIONS = {"alice": {"configured": False, "pending": None},
                         None: {"configured": True, "pending": None}}
_VERIFICATION_CONFIGURED: set[str | None] = set()
_PROVIDED_COOKIE_HOST = "provided-fixture.example"
_PROVIDED_COOKIE_ROUTE = "/api/v1/provided-cookies/" + _PROVIDED_COOKIE_HOST
_PROVIDED_COOKIE_RECORDS: set[str] = set()
_SERVICE_ROUTES = {f"/api/v1/engines/{name}/settings": name for name in _SERVICE_MODES}


def service_fixture(name):
    mode = _SERVICE_MODES[name]
    return {"engine": name, "settings": {"mode": mode},
            "state": "running" if mode == "always" else "stopped",
            "service_error": None, "activation_available": name == "cobalt"}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/healthz":
            self.respond(200, {"ready": True})
            return
        if self.headers.get("X-API-Key") != os.environ["MOCK_CORE_TOKEN"]:
            self.respond(401, {"detail": "Not authenticated"})
            return
        if any(self.headers.get(header) for header in (
            "Authorization", "Cookie", "AUTHORIZATION-APP-API",
        )):
            self.respond(400, {"detail": "Browser credentials reached core"})
            return
        target = urlsplit(self.path)
        if target.path == "/api/v1/jobs" and target.query:
            owner = parse_qs(target.query).get("owner_id", [""])[0]
            with _STATE_LOCK:
                selected = dict(_TEST_JOB) if _TEST_JOB is not None else None
                quota_job = dict(_HARP_QUOTA_JOB) if _HARP_QUOTA_JOB is not None else None
            if os.environ.get("HARP_OWNER_FIXTURE") == "1":
                rows = [{"id": _HARP_JOB_IDS[who], "owner_id": who,
                         "status": "cancelled" if who in _HARP_CANCELLED else "queued",
                         "progress": {"state": "cancelled" if who in _HARP_CANCELLED else "queued"},
                         "output_files": []} for who in ("alice", "bob") if who == owner]
                if owner == "alice" and selected:
                    rows.append(selected)
                if owner == "alice" and quota_job:
                    rows.append(quota_job)
                self.respond(200, rows)
            else:
                self.respond(200, [selected] if owner == "alice" and selected else [])
        elif self.path == "/api/v1/jobs":
            self.respond(200, [{"id": "ci-proxy-verified", "status": "queued"}])
        elif os.environ.get("HARP_OWNER_FIXTURE") == "1" and target.path in {"/api/v1/jobs/" + identifier for identifier in _HARP_JOB_IDS.values()}:
            owner = next(who for who, identifier in _HARP_JOB_IDS.items()
                         if target.path == "/api/v1/jobs/" + identifier)
            state = "cancelled" if owner in _HARP_CANCELLED else "queued"
            self.respond(200, {"id": _HARP_JOB_IDS[owner], "owner_id": owner,
                               "status": state, "progress": {"state": state},
                               "output_files": []})
        elif (os.environ.get("HARP_OWNER_FIXTURE") == "1"
              and target.path == "/api/v1/jobs/" + HARP_QUOTA_JOB_ID):
            with _STATE_LOCK:
                selected = dict(_HARP_QUOTA_JOB) if _HARP_QUOTA_JOB is not None else None
            self.respond(200, selected) if selected else self.respond(404, {"detail": "No fixture job"})
        elif target.path == "/api/v1/jobs/" + (
                HARP_DELIVERY_JOB_ID if os.environ.get("HARP_OWNER_FIXTURE") == "1"
                else "ci-first-use-user-job"):
            with _STATE_LOCK:
                selected = dict(_TEST_JOB) if _TEST_JOB is not None else None
            if selected:
                self.respond(200, selected)
            else:
                self.respond(404, {"detail": "No fixture job"})
        elif self.path == "/api/v1/cookies":
            with _STATE_LOCK:
                rows = [dict(record) for record in _COOKIE_RECORDS.values()]
            self.respond(200, rows)
        elif self.path == "/api/v1/provided-cookies":
            with _STATE_LOCK:
                rows = [{"hostname": host, "stored": True}
                        for host in sorted(_PROVIDED_COOKIE_RECORDS)]
            self.respond(200, rows)
        elif target.path in _SERVICE_ROUTES and not target.query:
            with _STATE_LOCK:
                reply = service_fixture(_SERVICE_ROUTES[target.path])
            self.respond(200, reply)
        elif self.path == "/api/v1/engines/n-m3u8dl-re/options":
            self.respond(200, {"capabilities": ["origin-scoped-cookies-v1"]})
        elif self.path == "/api/v1/engines/gallery-dl/options":
            self.respond(200, {"capabilities": ["selected-chapter-cbz-v1"]})
        elif self.path == "/api/v1/engines/streamlink/options":
            self.respond(200, {"capabilities": ["domain-scoped-cookie-file-v1"]})
        elif self.path == "/api/v1/engines":
            self.respond(200, [{"name": "generic", "installed": True}])
        else:
            self.respond(404, {"detail": "Unknown endpoint"})

    def do_POST(self) -> None:
        global _TEST_JOB, _HARP_QUOTA_JOB
        if self.headers.get("X-API-Key") != os.environ["MOCK_CORE_TOKEN"]:
            self.respond(401, {"detail": "Not authenticated"})
            return
        if any(self.headers.get(header) for header in (
            "Authorization", "Cookie", "AUTHORIZATION-APP-API",
        )):
            self.respond(400, {"detail": "Browser credentials reached core"})
            return
        if os.environ.get("HARP_OWNER_FIXTURE") == "1" and self.path in {
                "/api/v1/jobs/" + identifier + "/cancel" for identifier in _HARP_JOB_IDS.values()}:
            owner = next(who for who, identifier in _HARP_JOB_IDS.items()
                         if self.path == "/api/v1/jobs/" + identifier + "/cancel")
            with _STATE_LOCK:
                _HARP_CANCELLED.add(owner)
            self.respond(202, {"id": _HARP_JOB_IDS[owner], "owner_id": owner,
                               "status": "cancelled", "progress": {"state": "cancelled"},
                               "output_files": []})
            return
        if self.path.startswith("/api/v1/verification/connection/"):
            # Disposable wire fixture; only presence is retained, no actual key.
            action = self.path.rsplit("/", 1)[-1]
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError()
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict) or "owner_id" not in data:
                    raise ValueError()
                owner = data.pop("owner_id")
                if owner not in ("alice", None):
                    raise ValueError()
                with _STATE_LOCK:
                    if action == "store" and data == {"api_key": "fixture-verification-only"}:
                        _VERIFICATION_CONFIGURED.add(owner)
                    elif action == "disconnect" and not data:
                        _VERIFICATION_CONFIGURED.discard(owner)
                    elif action != "status" or data:
                        raise ValueError()
                    result = {"configured": owner in _VERIFICATION_CONFIGURED,
                              "api_key": "synthetic-private-upstream-marker"}
            except (ValueError, TypeError):
                self.respond(422, {"detail": "synthetic-private-upstream-marker"})
                return
            self.respond(200, result)
            return
        if self.path.startswith("/api/v1/pyload/manual/"):
            # Disposable wire fixture only. Real ownership, expiry and replay
            # enforcement belong to Core, not this mock origin.
            action = self.path.rsplit("/", 1)[-1]
            scope = {"job_id": "f341a7e6-97dc-4fb9-91d2-8d61c9f39c87", "owner_id": "alice"}
            interactive_scope = {**scope, "job_id": "d341a7e6-97dc-4fb9-91d2-8d61c9f39c87"}
            token = "c" * 32
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError()
                data = json.loads(self.rfile.read(size))
                if action == "waiting" and data == {"owner_id": "alice"}:
                    result = [{"job_id": scope["job_id"], "seconds_remaining": 60,
                               "task_id": 41, "verification_id": token}]
                elif action == "task" and data == scope:
                    result = {"verification_id": token, "image_mime": "image/png",
                              "image_base64": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aA3sAAAAASUVORK5CYII=",
                              "seconds_remaining": 60, "task_id": 41}
                elif action == "answer" and data == {**scope, "verification_id": token, "answer": "fixture"}:
                    result = {"accepted": True, "task_id": 41}
                elif action == "task" and data == interactive_scope:
                    result = {"verification_id": "e" * 32, "kind": "interactive",
                              "prompt": "Choose the second fixture label.",
                              "choices": ["First label", "Second label"], "seconds_remaining": 60}
                elif action == "answer" and data == {**interactive_scope, "verification_id": "e" * 32,
                                                       "answer": "2"}:
                    result = {"accepted": True}
                else:
                    self.respond(404, {"detail": "synthetic-private-upstream-marker"})
                    return
            except (ValueError, TypeError):
                self.respond(422, {"detail": "Invalid manual fixture"})
                return
            self.respond(200, result)
            return
        if self.path.startswith("/api/v1/telegram/connection/"):
            # Disposable stateful contract fixture; the actual Core coordinator owns login state.
            action = self.path.rsplit("/", 1)[-1]
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError()
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict) or "owner_id" not in data:
                    raise ValueError()
                owner = data.pop("owner_id")
                if owner not in ("alice", None):
                    raise ValueError()
                with _STATE_LOCK:
                    view = _TELEGRAM_CONNECTIONS[owner]
                    if action == "status" and not data:
                        result = dict(view)
                    elif action == "eligibility" and owner == "alice" and data in (
                        {"url": "https://t.me/fixture_channel/123"},
                        {"url": "https://t.me/c/123456789/123"},
                    ):
                        result = {"required": not view["configured"] and (
                            "/c/" in data["url"] or not _TELEGRAM_CONNECTIONS[None]["configured"])}
                    elif action == "start" and not view["configured"] and view["pending"] is None and data == {
                        "api_id": 1, "api_hash": "0"*32, "phone": "+10000000000",
                    }:
                        view["pending"] = "code_required"
                        result = {"phase": "code_required"}
                    elif action == "complete" and view["pending"] == "code_required" and data == {"code": "00000"}:
                        view["pending"] = "password_required"
                        result = {"phase": "password_required"}
                    elif action == "complete" and view["pending"] == "password_required" and data == {"password": "dummy"}:
                        view.update(configured=True, pending=None)
                        result = {"phase": "connected"}
                    elif action == "cancel" and not data:
                        view["pending"] = None
                        result = {"cancelled": True}
                    elif action == "disconnect" and not data:
                        removed = view["configured"]
                        view.update(configured=False, pending=None)
                        result = {"removed": removed, "remote_revoked": True if removed else None}
                    else:
                        raise ValueError()
            except (ValueError, TypeError):
                self.respond(422, {"detail": "synthetic-private-upstream-marker"})
                return
            self.respond(200, {**result, "private_marker": "synthetic-private-upstream-marker"})
            return
        if self.path.startswith("/api/v1/cookies/") and self.path.endswith("/test"):
            name = self.path[len("/api/v1/cookies/"):-len("/test")]
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8192 or name not in _COOKIE_NAMES:
                    raise ValueError()
                data = json.loads(self.rfile.read(size))
                domain = name[len(_COOKIE_PREFIX):-4]
                if data != {"owner_id": "alice", "url": "https://" + domain + "/protected"}:
                    raise ValueError()
                with _STATE_LOCK:
                    if name not in _COOKIE_RECORDS:
                        raise ValueError()
                    _COOKIE_RECORDS[name]["authentication_status"] = "valid"
            except (ValueError, TypeError):
                self.respond(422, {"detail": "Invalid test fixture"})
                return
            self.respond(200, {"result": "valid"})
            return
        if self.path == "/fixture/mark-delivering":
            # An explicit test-only transition makes the native UI prove that
            # real signed AppAPI polling observes queued -> delivering.
            with _STATE_LOCK:
                if _TEST_JOB is None or _TEST_JOB["status"] != "queued":
                    self.respond(409, {"detail": "No queued fixture job"})
                    return
                _TEST_JOB = {
                    **_TEST_JOB, "status": "delivering",
                    "progress": {"state": "delivering", "percent": 85},
                }
            self.respond(200, {"fixture_delivering": True})
            return
        if self.path in ("/fixture/verification-wait", "/fixture/verification-resume"):
            # Only the disposable fixture control can synthesize this state.
            # The earlier signed submission registers the job with the real
            # ExApp tracker. No provider, real challenge or production engine.
            with _STATE_LOCK:
                if _TEST_JOB is None or _TEST_JOB.get("owner_id") != "alice":
                    self.respond(409, {"detail": "No owner fixture job"})
                    return
                waiting = self.path == "/fixture/verification-wait"
                if (waiting and _TEST_JOB.get("status") != "queued"
                        or not waiting and _TEST_JOB.get("status") != "captcha-waiting"):
                    self.respond(409, {"detail": "Unexpected fixture state"})
                    return
                _TEST_JOB = {**_TEST_JOB,
                             "engine": ("pyload" if waiting else
                                        "generic" if os.environ.get("HARP_OWNER_FIXTURE") == "1"
                                        else "telegram"),
                             "status": "captcha-waiting" if waiting else "queued",
                             "progress": {"state": "captcha-waiting",
                                          "verification_expires_at": time.time() + 120}
                                          if waiting else {"state": "queued"}}
            self.respond(200, {"fixture_waiting": waiting})
            return
        if self.path == "/fixture/complete-after-dav-readback":
            # The runner calls this **only after** uploading into disposable
            # Nextcloud and checking the actual returned bytes and checksum.
            with _STATE_LOCK:
                if _TEST_JOB is None or (
                        os.environ.get("HARP_OWNER_FIXTURE") == "1"
                        and _TEST_JOB["status"] != "delivering"):
                    self.respond(409, {"detail": "No eligible fixture job"})
                    return
                _TEST_JOB = {
                    **_TEST_JOB,
                    "status": "completed",
                    "progress": {"state": "completed", "percent": 100},
                    "output_files": [{
                        "filename": "dummy.pdf", "size_bytes": 13264,
                        "verified": True,
                        "path": ((HARP_DAV_ROOT if os.environ.get("HARP_OWNER_FIXTURE") == "1"
                                  else "http://downloader-appapi-nextcloud/remote.php/dav/files/alice")
                                 + "/" + quote(_TEST_JOB["delivery"]["folder"], safe="/")
                                 + "/" + _TEST_JOB["id"] + "/dummy.pdf"),
                    }],
                }
            self.respond(200, {"fixture_completed": True})
            return
        if self.path == "/api/v1/preview":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8192:
                    raise ValueError("Invalid length")
                data = json.loads(self.rfile.read(size))
            except (ValueError, TypeError):
                self.respond(422, {"detail": "Invalid preview fixture"})
                return
            if (isinstance(data, dict) and data.get("url") == "https://mangadex.org/title/01234567-89ab-cdef-0123-456789abcdef"
                    and data.get("engine") == "gallery-dl" and data.get("allow_chapter_listing") is True
                    and data.get("max_entries") == 2 and data.get("offset") in (0, 2)
                    and set(data) == {"url", "engine", "max_entries", "offset", "allow_chapter_listing"}):
                offset = data["offset"]
                if offset == 0:
                    entries = [{"index": 1, "title": "Chapter 1", "chapter_page_count": 3,
                                "chapter_source": "https://mangadex.org/chapter/00000000-0000-4000-8000-000000000001",
                                "private_marker": "synthetic-media-must-not-leak"}]
                else:
                    entries = [{"index": 3, "title": "Chapter 3", "chapter_page_count": 4,
                                "chapter_source": "https://mangadex.org/chapter/00000000-0000-4000-8000-000000000003"}]
                self.respond(200, {"extractor": "gallery-dl", "kind": "chapters", "title": "Synthetic series",
                                   "entries": entries, "offset": offset, "max_entries": 2,
                                   "has_more": offset == 0, "next_offset": 2 if offset == 0 else None,
                                   "private_marker": "synthetic-root-must-not-leak"})
            elif (isinstance(data, dict) and data.get("url") == "https://mangadex.org/title/01234567-89ab-cdef-0123-456789abcdef"
                    and data.get("engine") == "gallery-dl" and data.get("allow_chapter_listing") is True
                    and data.get("max_entries") == 24 and data.get("offset") in (0, 24)
                    and set(data) == {"url", "engine", "max_entries", "offset", "allow_chapter_listing"}):
                first = data["offset"] == 0
                suffix = 1 if first else 3
                self.respond(200, {"extractor": "gallery-dl", "kind": "chapters", "title": "Synthetic series",
                                   "entries": [{"index": 1 if first else 25, "title": f"Chapter {suffix}",
                                                "chapter_page_count": 3 if first else 4,
                                                "chapter_source": f"https://mangadex.org/chapter/00000000-0000-4000-8000-{suffix:012d}"}],
                                   "offset": data["offset"], "max_entries": 24,
                                   "has_more": first, "next_offset": 24 if first else None})
            elif (isinstance(data, dict) and data.get("url") in (
                    "https://mangadex.org/chapter/00000000-0000-4000-8000-000000000001",
                    "https://mangadex.org/chapter/00000000-0000-4000-8000-000000000003")
                    and data.get("engine") == "gallery-dl" and data.get("offset") == 0
                    and data.get("max_entries") == 24 and set(data) == {"url", "engine", "max_entries", "offset"}):
                letters = "abc" if data["url"].endswith("001") else "def0"
                self.respond(200, {"extractor": "gallery-dl", "kind": "playlist", "title": "Synthetic chapter",
                                   "entries": [{"index": i + 1, "title": f"Page {i + 1}", "selection_id": letter * 64}
                                               for i, letter in enumerate(letters)],
                                   "offset": 0, "has_more": False, "next_offset": None})
            elif (isinstance(data, dict) and data.get("url") == "https://mangadex.org/chapter/01234567-89ab-cdef-0123-456789abcdef"
                    and data.get("engine") == "gallery-dl" and data.get("offset") == 0
                    and data.get("max_entries") == 24 and set(data) == {"url", "engine", "max_entries", "offset"}):
                self.respond(200, {"extractor": "gallery-dl", "kind": "playlist", "title": "Synthetic chapter",
                                   "entries": [{"index": 1, "title": "Page 1", "selection_id": "a"*64},
                                               {"index": 2, "title": "Page 2", "selection_id": "b"*64}],
                                   "offset": 0, "has_more": False, "next_offset": None})
            elif data == {"url": "https://example.test/album", "engine": "gallery-dl",
                        "max_entries": 2, "offset": 100}:
                self.respond(200, {"extractor": "gallery-dl", "kind": "playlist",
                                   "entries": [{"index": 101, "title": "First"},
                                               {"index": 102, "title": "Second"}],
                                   "offset": 100, "has_more": True, "next_offset": 102})
            elif data == {"url": "https://example.test/old-core", "engine": "gallery-dl",
                          "max_entries": 2}:
                self.respond(200, {"extractor": "Generic", "kind": "video", "entries": []})
            elif data == {"url": "https://example.test/video", "max_entries": 2, "owner_id": "alice"}:
                self.respond(200, {"extractor": "Generic", "kind": "video", "entries": []})
            elif (isinstance(data, dict) and data.get("url") == "https://provided-fixture.example/media"
                  and data.get("owner_id") == "alice" and data.get("engine", "yt-dlp") == "yt-dlp"):
                # The native gateway must select the matching personal cookie
                # if present, without revealing administrator coverage.
                personal = _COOKIE_PREFIX + _PROVIDED_COOKIE_HOST + ".txt"
                with _STATE_LOCK:
                    has_personal = personal in _COOKIE_RECORDS
                    has_shared = _PROVIDED_COOKIE_HOST in _PROVIDED_COOKIE_RECORDS
                # The additive opt-in may now accompany a correctly scoped personal cookie.
                # This generic fixture must still return its normal video result.
                correct = (data.get("cookies_file") == personal) if has_personal else "cookies_file" not in data
                correct = correct and type(data.get("allow_original_fallback", False)) is bool
                if not correct:
                    self.respond(422, {"detail": "Incorrect synthetic credential selection",
                                       "reason_code": "could_not_check"})
                elif has_personal or has_shared:
                    self.respond(200, {"kind": "video", "extractor": "Generic", "title": "Synthetic covered clip",
                                       "entries": [], "subtitle_languages": [],
                                       "formats": [{"format_id": "fixture", "vcodec": "h264", "acodec": "aac"}]})
                else:
                    self.respond(422, {"detail": "Synthetic protected source",
                                       "reason_code": "cookie_auth_required"})
            elif (isinstance(data, dict) and set(data) == {"url", "owner_id", "max_entries", "offset", "allow_original_fallback"}
                  and data.get("owner_id") == "alice"
                  and data.get("url") == "https://www.instagram.com/p/ABC_123/"
                  and data.get("offset") == 0 and data.get("allow_original_fallback") is True
                  and data.get("max_entries") in (2, 24)):
                self.respond(200, {"kind": "original", "extractor": "cobalt",
                                   "original_item_count": 2, "entries": [], "formats": [],
                                   "has_more": False, "private_marker": "synthetic-transport-must-not-leak"})
            elif (isinstance(data, dict) and data.get("owner_id") == "alice"
                  and data.get("url") == "https://example.org/fixture-first-auth"
                  and data.get("engine", "yt-dlp") == "yt-dlp"):
                self.respond(422, {"detail": "Synthetic exact-source 401",
                                   "reason_code": "cookie_auth_required"})
            else:
                self.respond(422, {"detail": "Unsupported preview fixture",
                                   "reason_code": "could_not_check"})
            return
        if self.path == "/api/v1/cookie-remedy":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8192:
                    raise ValueError("Invalid length")
                data = json.loads(self.rfile.read(size))
            except (ValueError, TypeError):
                self.respond(422, {"detail": "Invalid remedy fixture"})
                return
            if (isinstance(data, dict) and data.get("owner_id") == "alice"
                    and set(data) == {"owner_id", "url", "engine"}
                    and (data.get("engine"), data.get("url")) in {
                        ("n-m3u8dl-re", "https://example.org/fixture.mpd"),
                        ("n-m3u8dl-re", "https://example.org/fixture-protected.mpd"),
                        ("yt-dlp", "https://example.org/fixture-protected-video"),
                        ("streamlink", "https://www.twitch.tv/synthetic_fixture"),
                        ("streamlink", "https://www.twitch.tv/synthetic_auth_fixture"),
                    }):
                self.respond(200, {"required": data["url"] not in {
                    "https://example.org/fixture.mpd", "https://www.twitch.tv/synthetic_fixture"}})
            else:
                self.respond(422, {"detail": "Unsupported remedy fixture"})
            return
        if self.path == "/api/v1/direct-metadata":
            # Signed gateway fixture only. Never perform external HTTP here.
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8192:
                    raise ValueError("Invalid length")
                data = json.loads(self.rfile.read(size))
            except (ValueError, TypeError):
                self.respond(422, {"detail": "Invalid metadata fixture request"})
                return
            if data == {"url": "https://example.test/dummy.pdf"}:
                self.respond(200, {"filename": "dummy.pdf", "mime": "application/pdf", "size": 13264})
            elif data == {"url": "https://example.test/not-a-file.pdf"}:
                self.respond(200, {"filename": None, "mime": "text/html", "size": 123})
            else:
                self.respond(422, {"detail": "Unsupported metadata fixture"})
            return
        if self.path != "/api/v1/jobs":
            self.respond(404, {"detail": "Unknown endpoint"})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 16384:
                raise ValueError("Invalid length")
            data = json.loads(self.rfile.read(size))
            if (data.get("owner_id") != "alice" or
                    data.get("delivery", {}).get("folder") not in
                    {"Downloads", "Downloads/Direct files"}):
                raise ValueError("Unscoped job")
            if not data.get("delivery", {}).get("app_password"):
                raise ValueError("Missing WebDAV password")
            if os.environ.get("HARP_OWNER_FIXTURE") == "1":
                delivery = data["delivery"]
                if (data.get("url") != HARP_DELIVERY_SOURCE
                        or data.get("engine") != "generic"
                        or data.get("submission_id") not in (HARP_DELIVERY_SUBMISSION, HARP_QUOTA_SUBMISSION)
                        or data.get("overrides") != {}
                        or delivery.get("mode") != "webdav"
                        or delivery.get("username") != "alice"
                        or delivery.get("folder") != "Downloads"
                        or delivery.get("webdav_url") != HARP_DAV_ROOT
                        or delivery.get("existing_file_behavior") != "skip"):
                    raise ValueError("Invalid signed HaRP fixture submission")
            if data.get("engine") == "telegram":
                delivery = data["delivery"]
                if (data.get("url") != "https://t.me/fixture_channel/123"
                        or data.get("submission_id") != "8f07d4f4-e52a-4b70-892b-ced96dd9d000"
                        or data.get("overrides") != {}
                        or delivery.get("mode") != "webdav"
                        or delivery.get("username") != "alice"
                        or delivery.get("folder") != "Downloads"
                        or not str(delivery.get("webdav_url", "")).endswith("/remote.php/dav/files/alice")):
                    raise ValueError("Invalid signed Telegram fixture submission")
        except (ValueError, AttributeError, TypeError):
            self.respond(422, {"detail": "Invalid user-scoped test job"})
            return
        # The legacy fixture is runner-driven. HaRP's fixture uses the actual
        # forwarded credential to deliver deterministic bytes without fetching
        # any external source. Completion remains independently runner-gated.
        harp = os.environ.get("HARP_OWNER_FIXTURE") == "1"
        if harp and data.get("submission_id") == HARP_QUOTA_SUBMISSION:
            # Only a real DAV HTTP 507 may produce this fixture failure.
            # Do not log, persist or return the forwarded app password.
            try:
                write_harp_dav_fixture(data["delivery"], HARP_QUOTA_JOB_ID)
            except HTTPError as exc:
                if exc.code != 507:
                    self.respond(502, {"detail": "Unexpected DAV quota probe status"})
                    return
            except (OSError, ValueError, RuntimeError):
                self.respond(502, {"detail": "DAV quota probe failed"})
                return
            else:
                self.respond(502, {"detail": "DAV quota probe unexpectedly succeeded"})
                return
            created = {
                "id": HARP_QUOTA_JOB_ID, "owner_id": "alice",
                "url": HARP_DELIVERY_SOURCE, "engine": "generic",
                "status": "failed", "progress": {"state": "failed"},
                "error": "WebDAV delivery returned HTTP 507",
                "output_files": [],
                "delivery": {"mode": "webdav", "folder": "Downloads"},
            }
            with _STATE_LOCK:
                _HARP_QUOTA_JOB = created
            self.respond(202, created)
            return
        if harp:
            try:
                write_harp_dav_fixture(data["delivery"])
            except (OSError, ValueError, RuntimeError):
                self.respond(502, {"detail": "Disposable DAV fixture delivery failed"})
                return
        created = {
            "id": HARP_DELIVERY_JOB_ID if harp else "ci-first-use-user-job", "owner_id": "alice",
            "url": data["url"], "engine": data.get("engine", "generic"),
            "status": "queued", "progress": {"state": "queued"},
            "output_files": [],
            "delivery": {"mode": "webdav", "folder": data["delivery"]["folder"]},
        }
        with _STATE_LOCK:
            _TEST_JOB = created
        self.respond(202, created)

    def _cookie_fixture_name(self) -> str | None:
        if self.headers.get("X-API-Key") != os.environ["MOCK_CORE_TOKEN"]:
            self.respond(401, {"detail": "Not authenticated"})
            return None
        if any(self.headers.get(header) for header in (
            "Authorization", "Cookie", "AUTHORIZATION-APP-API",
        )):
            self.respond(400, {"detail": "Browser credentials reached core"})
            return None
        prefix = "/api/v1/cookies/"
        if not self.path.startswith(prefix) or self.path[len(prefix):] not in _COOKIE_NAMES:
            self.respond(404, {"detail": "Unknown cookie fixture"})
            return None
        return self.path[len(prefix):]

    def _provided_cookie_fixture_mutation(self, method):
        if self.headers.get("X-API-Key") != os.environ["MOCK_CORE_TOKEN"]:
            self.respond(401, {"detail": "Not authenticated"})
            return
        if any(self.headers.get(header) for header in (
            "Authorization", "Cookie", "AUTHORIZATION-APP-API",
        )):
            self.respond(400, {"detail": "Browser credentials reached core"})
            return
        if method == "PUT":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError
                data = json.loads(self.rfile.read(size))
                if set(data) != {"content_base64"}:
                    raise ValueError
                raw = base64.b64decode(data["content_base64"], validate=True)
                if not raw.startswith(b"# Netscape HTTP Cookie File") or len(raw) > 2048:
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                self.respond(422, {"detail": "Invalid provision fixture"})
                return
            with _STATE_LOCK:
                _PROVIDED_COOKIE_RECORDS.add(_PROVIDED_COOKIE_HOST)
            self.respond(200, {"hostname": _PROVIDED_COOKIE_HOST, "stored": True})
        else:
            with _STATE_LOCK:
                existed = _PROVIDED_COOKIE_HOST in _PROVIDED_COOKIE_RECORDS
                _PROVIDED_COOKIE_RECORDS.discard(_PROVIDED_COOKIE_HOST)
            if existed:
                self.respond(200, {"hostname": _PROVIDED_COOKIE_HOST, "deleted": True})
            else:
                self.respond(404, {"detail": "No provision fixture"})

    def do_PUT(self) -> None:
        if self.path == _PROVIDED_COOKIE_ROUTE:
            self._provided_cookie_fixture_mutation("PUT")
            return
        if self.path in _SERVICE_ROUTES:
            if self.headers.get("X-API-Key") != os.environ["MOCK_CORE_TOKEN"]:
                self.respond(401, {"detail": "Not authenticated"})
                return
            if any(self.headers.get(header) for header in (
                "Authorization", "Cookie", "AUTHORIZATION-APP-API",
            )):
                self.respond(400, {"detail": "Browser credentials reached core"})
                return
            name = _SERVICE_ROUTES[self.path]
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError
                payload = json.loads(self.rfile.read(size))
                if (set(payload) != {"settings"} or set(payload["settings"]) != {"mode"}
                        or payload["settings"]["mode"] not in ("off", "always", "on-demand")):
                    raise ValueError
                mode = payload["settings"]["mode"]
            except (ValueError, KeyError, TypeError):
                self.respond(422, {"detail": "Invalid service mode fixture"})
                return
            if name == "pyload" and mode != "off":
                self.respond(409, {"detail": "Unavailable fixture"})
                return
            with _STATE_LOCK:
                _SERVICE_MODES[name] = mode
                reply = service_fixture(name)
            self.respond(200, reply)
            return
        name = self._cookie_fixture_name()
        if name is None:
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                raise ValueError("Invalid fixture length")
            payload = json.loads(self.rfile.read(size))
            raw = base64.b64decode(payload["content_base64"], validate=True)
            if not raw.startswith(b"# Netscape HTTP Cookie File") or len(raw) > 2048:
                raise ValueError("Invalid synthetic cookie fixture")
        except (ValueError, TypeError, KeyError):
            self.respond(422, {"detail": "Invalid synthetic cookie fixture"})
            return
        record = {"filename": name, "size_bytes": len(raw)}
        # Retain metadata only, never the supplied value.
        with _STATE_LOCK:
            _COOKIE_RECORDS[name] = record
        self.respond(200, {**record, "stored": True})

    def do_DELETE(self) -> None:
        if self.path == _PROVIDED_COOKIE_ROUTE:
            self._provided_cookie_fixture_mutation("DELETE")
            return
        name = self._cookie_fixture_name()
        if name is None:
            return
        with _STATE_LOCK:
            _COOKIE_RECORDS.pop(name, None)
        self.respond(200, {"deleted": True, "filename": name})

    def respond(self, status: int, data: object) -> None:
        payload = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: object) -> None:
        # No paths, headers, token, or signed URLs appear in CI logs.
        return


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()

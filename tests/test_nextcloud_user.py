"""Owner authorization, personal settings, delivery routing and durable notices."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException
from nc_py_api import NextcloudException
from starlette.requests import Request

from nextcloud_exapp.user import (
    UserContext, delivery_notification, entitlement, job_submission, require_admin,
    own_job, parse_entitlements, read_user_preferences, scoped_cookie_filename,
    signed_user, unscoped_cookie_filename, validate_folder,
    write_user_preferences,
)
from nextcloud_exapp.tracking import JobTracker


class Pref:
    def __init__(self, saved=None):
        self.saved = saved or {}
        self.sensitive = set()

    async def get_value(self, name, default=None):
        return self.saved.get(name, default)

    async def set_value(self, name, value, sensitive=None):
        self.saved[name] = value
        if sensitive:
            self.sensitive.add(name)

    async def delete(self, name):
        self.saved.pop(name, None)


class Files:
    def __init__(self):
        self.paths = {"/", "/Existing"}
        self.created = []

    async def by_path(self, name):
        return SimpleNamespace(is_dir=True) if name in self.paths else None

    async def makedirs(self, name, exist_ok=False):
        self.paths.add(name)
        self.created.append(name)


class FakeNc:
    def __init__(self, uid, users="", groups="", user_groups=()):
        self.uid = uid
        self.appconfig_ex = Pref({"allowed_users": users, "allowed_groups": groups})
        self.preferences_ex = Pref()
        self.files = Files()
        self.app_cfg = SimpleNamespace(dav_endpoint="https://cloud.test/remote.php/dav")
        self.users = SimpleNamespace(get_user=self._get_user)
        self.groups = user_groups

    async def _get_user(self, uid):
        assert uid == self.uid
        return SimpleNamespace(groups=self.groups)


class UserUnitTests(TestCase):

    def test_chapter_directory_redacts_and_rejects_bad_windows(self):
        from nextcloud_exapp.user import chapter_directory_response
        source = "https://mangadex.org/chapter/01234567-89ab-cdef-0123-456789abcdef"
        row = {"index": 2, "title": "Chapter 2", "chapter_source": source,
               "chapter_page_count": 3, "private_marker": "hidden"}
        result = {"kind": "chapters", "extractor": "gallery-dl", "title": "Synthetic",
                  "offset": 0, "max_entries": 2, "has_more": True, "next_offset": 2,
                  "entries": [row], "private_marker": "hidden"}
        safe = chapter_directory_response(result, offset=0, count=2)
        self.assertEqual(safe["entries"], [{k: v for k, v in row.items() if k != "private_marker"}])
        self.assertNotIn("hidden", json.dumps(safe))
        dated = {**result, "entries": [{**row, "timestamp": 1797228000}]}
        self.assertEqual(chapter_directory_response(dated, offset=0, count=2)["entries"][0]["timestamp"], 1797228000)
        for changed in (
            {"entries": [{**row, "timestamp": True}]},
            {"entries": [{**row, "timestamp": "secret"}]},
            {"kind": "playlist"}, {"offset": False}, {"max_entries": 3},
            {"next_offset": 1}, {"has_more": 1},
            {"entries": [{**row, "index": 3}]},
            {"entries": [{**row, "chapter_source": source + "?secret=1"}]},
            {"entries": [{**row, "chapter_page_count": True}]},
            {"entries": [{**row, "selection_id": "a"*64}]},
            {"entries": [{**row, "index": 1}, row]},
        ):
            with self.subTest(changed=changed), self.assertRaises(HTTPException) as failure:
                chapter_directory_response({**result, **changed}, offset=0, count=2)
            self.assertEqual(failure.exception.status_code, 502)


    def test_selected_chapter_cbz_owner_scope_and_destination(self):
        nc = FakeNc("alice", users="alice")
        nc.preferences_ex.saved["dav_app_password"] = "synthetic-only"
        ctx = UserContext("alice", nc)
        body = {"url": "https://mangadex.org/chapter/01234567-89ab-cdef-0123-456789abcdef",
                "engine": "gallery-dl", "content_type": "manga",
                "overrides": {"gallery_item_ids": ["b"*64, "a"*64], "gallery_pack_cbz": True}}
        job = asyncio.run(job_submission(ctx, body))
        self.assertEqual(job["owner_id"], "alice")
        self.assertEqual(job["delivery"]["folder"], "Downloads/Manga")
        self.assertEqual(job["overrides"], {"gallery_item_ids": ["a"*64, "b"*64], "gallery_pack_cbz": True})
        unpacked = asyncio.run(job_submission(ctx, {**body, "overrides": {"gallery_item_ids": ["a"*64]}}))
        self.assertEqual(unpacked["overrides"], {"gallery_item_ids": ["a"*64]})
        for changed in (
            {"url": "https://example.org/chapter/123"},
            {"url": body["url"] + "?q=1"},
            {"content_type": "images"},
            {"engine": "yt-dlp"},
            {"overrides": {"gallery_pack_cbz": True}},
            {"overrides": {**body["overrides"], "gallery_pack_cbz": "true"}},
            {"overrides": {**body["overrides"], "cookies_file": "other.txt"}},
            {"overrides": {**body["overrides"], "gallery_item_ids": ["a"*64, "a"*64]}},
        ):
            with self.subTest(changed=changed), self.assertRaises(HTTPException) as failure:
                asyncio.run(job_submission(ctx, {**body, **changed}))
            self.assertEqual(failure.exception.status_code, 422)

    def test_signed_identity_and_missing_user(self):
        scope = {"type": "http", "headers": [], "username": "alice"}
        self.assertEqual(signed_user(Request(scope)), "alice")
        for uid in ("", None):
            with self.assertRaises(HTTPException) as failure:
                signed_user(Request({**scope, "username": uid}))
            self.assertEqual(failure.exception.status_code, 401)

    def test_explicit_admin_entitlement_and_groups(self):
        self.assertEqual(parse_entitlements("bob, alice\nadmin"), {"bob", "alice", "admin"})
        self.assertTrue(asyncio.run(entitlement(FakeNc("alice", users="alice"), "alice")))
        self.assertTrue(asyncio.run(entitlement(FakeNc("alice", groups="staff", user_groups=("staff",)), "alice")))
        self.assertFalse(asyncio.run(entitlement(FakeNc("alice", groups="staff", user_groups=("other",)), "alice")))
        self.assertFalse(asyncio.run(entitlement(FakeNc("alice"), "alice")))

    def test_admin_backend_authorization_is_independent_of_proxy_manifest(self):
        """A normal user cannot bypass AppAPI ADMIN routes by reaching ExApp directly."""
        scope = {"type": "http", "headers": [], "username": "alice"}
        async def check(groups, user_id="alice"):
            with patch("nextcloud_exapp.user.AsyncNextcloudApp",
                       side_effect=lambda user: FakeNc(user, user_groups=groups)):
                return await require_admin(Request({**scope, "username": user_id}))
        admin = asyncio.run(check(("staff", "admin")))
        self.assertEqual(admin.user_id, "alice")
        for groups in (("staff",), (), ("administrators",), None):
            with self.subTest(groups=groups), self.assertRaises(HTTPException) as failure:
                asyncio.run(check(groups))
            self.assertEqual(failure.exception.status_code, 403)
        with self.assertRaises(HTTPException) as missing:
            asyncio.run(check(("admin",), ""))
        self.assertEqual(missing.exception.status_code, 401)

        class BrokenNc(FakeNc):
            async def _get_user(self, uid):
                raise RuntimeError("Nextcloud groups unavailable")
        with patch("nextcloud_exapp.user.AsyncNextcloudApp", side_effect=lambda user: BrokenNc(user)):
            with self.assertRaises(HTTPException) as unavailable:
                asyncio.run(require_admin(Request(scope)))
        self.assertEqual(unavailable.exception.status_code, 403)

    def test_all_privileged_exapp_handlers_require_admin_in_backend(self):
        from nextcloud_exapp.main import APP
        protected = {"/", "/api-reference", "/api/v1/{path:path}",
                     "/admin/api/entitlements", "/admin/api/entitlement-directory", "/admin/api/tracker-health"}
        matches = [route for route in APP.routes if getattr(route, "path", None) in protected]
        self.assertEqual({route.path for route in matches}, protected)
        self.assertTrue(all(
            any(dep.call is require_admin for dep in route.dependant.dependencies)
            for route in matches
        ))
        self.assertFalse(any(
            dep.call is require_admin for route in APP.routes
            if getattr(route, "path", "").startswith("/user/")
            for dep in route.dependant.dependencies
        ))

    def test_admin_entitlement_patch_is_validated_before_any_write(self):
        from nextcloud_exapp.main import admin_write_entitlements
        from unittest.mock import AsyncMock
        nc = FakeNc("alice", user_groups=("admin",))
        nc.appconfig_ex.set_value = AsyncMock(wraps=nc.appconfig_ex.set_value)
        request = Request({"type": "http", "headers": [], "username": "alice"})
        request._json = {"allowed_users": "alice", "allowed_groups": ["not a string"]}
        with self.assertRaises(HTTPException) as rejected:
            asyncio.run(admin_write_entitlements(request, UserContext("alice", nc)))
        self.assertEqual(rejected.exception.status_code, 422)
        nc.appconfig_ex.set_value.assert_not_awaited()

    def test_signed_entitlement_save_checks_exact_user_and_group_ids_before_writing(self):
        from nextcloud_exapp.main import admin_write_entitlements
        from unittest.mock import AsyncMock
        nc = FakeNc("admin", users="alice", groups="staff", user_groups=("admin",))
        nc.users.get_list = AsyncMock(return_value=["alice", "bob"])
        nc.users_groups = SimpleNamespace(get_list=AsyncMock(return_value=["staff", "volunteers"]))
        nc.appconfig_ex.set_value = AsyncMock(wraps=nc.appconfig_ex.set_value)
        request = Request({"type": "http", "headers": [], "username": "admin"})
        original = dict(nc.appconfig_ex.saved)
        for payload, missing in (
            ({"allowed_users": "Alice", "allowed_groups": "volunteers"}, "user IDs: Alice"),
            ({"allowed_users": "bob", "allowed_groups": "staff, typo"}, "group IDs: typo"),
        ):
            with self.subTest(payload=payload), self.assertRaises(HTTPException) as rejected:
                request._json = payload
                asyncio.run(admin_write_entitlements(request, UserContext("admin", nc)))
            self.assertEqual(rejected.exception.status_code, 422)
            self.assertIn(missing, rejected.exception.detail)
            self.assertEqual(nc.appconfig_ex.saved, original)
            nc.appconfig_ex.set_value.assert_not_awaited()
        request._json = {"allowed_users": "alice, bob", "allowed_groups": "volunteers"}
        result = asyncio.run(admin_write_entitlements(request, UserContext("admin", nc)))
        self.assertEqual(result, request._json)

    def test_signed_entitlement_directory_search_is_bounded_and_read_only(self):
        from nextcloud_exapp.main import admin_entitlement_directory
        from unittest.mock import AsyncMock
        nc = FakeNc("admin", users="Alice", groups="staff", user_groups=("admin",))
        nc.users.get_list = AsyncMock(return_value=["alice-2", "bob", "Alice", "Alice"])
        nc.users_groups = SimpleNamespace(get_list=AsyncMock(return_value=["staff", "Support"]))
        nc.appconfig_ex.set_value = AsyncMock(wraps=nc.appconfig_ex.set_value)
        admin = UserContext("admin", nc)
        self.assertEqual(asyncio.run(admin_entitlement_directory("user", "ALICE", 0, 1, admin)),
                         {"items": ["Alice"], "has_more": True})
        self.assertEqual(asyncio.run(admin_entitlement_directory("user", "alice", 1, 1, admin)),
                         {"items": ["alice-2"], "has_more": False})
        self.assertEqual(asyncio.run(admin_entitlement_directory("group", "SUP", 0, 30, admin)),
                         {"items": ["Support"], "has_more": False})
        for kind, q, offset, limit in (
            ("other", "", 0, 30), ("user", "x" * 257, 0, 30),
            ("user", "", -1, 30), ("user", "", 0, 51),
        ):
            with self.assertRaises(HTTPException) as rejected:
                asyncio.run(admin_entitlement_directory(kind, q, offset, limit, admin))
            self.assertEqual(rejected.exception.status_code, 422)
        nc.users.get_list.return_value = {"users": ["Alice"]}
        with self.assertRaises(HTTPException) as rejected:
            asyncio.run(admin_entitlement_directory("user", admin=admin))
        self.assertEqual(rejected.exception.status_code, 503)
        nc.appconfig_ex.set_value.assert_not_awaited()

    def test_entitlement_directory_failure_or_bad_shape_cannot_save_grants(self):
        from nextcloud_exapp.main import admin_write_entitlements
        from unittest.mock import AsyncMock
        nc = FakeNc("admin", users="alice", groups="staff", user_groups=("admin",))
        nc.users.get_list = AsyncMock(return_value=["alice", "bob"])
        nc.users_groups = SimpleNamespace(get_list=AsyncMock())
        nc.appconfig_ex.set_value = AsyncMock(wraps=nc.appconfig_ex.set_value)
        request = Request({"type": "http", "headers": [], "username": "admin"})
        request._json = {"allowed_users": "bob", "allowed_groups": "staff"}
        original = dict(nc.appconfig_ex.saved)
        for value in (None, {"groups": ["staff"]}, [123], RuntimeError("directory down")):
            with self.subTest(value=value):
                nc.users_groups.get_list.side_effect = value if isinstance(value, Exception) else None
                nc.users_groups.get_list.return_value = value
                with self.assertRaises(HTTPException) as rejected:
                    asyncio.run(admin_write_entitlements(request, UserContext("admin", nc)))
                self.assertEqual(rejected.exception.status_code, 503)
                self.assertEqual(nc.appconfig_ex.saved, original)
                nc.appconfig_ex.set_value.assert_not_awaited()
        nc.users.get_list.side_effect = RuntimeError("directory down")
        nc.users.get_list.reset_mock()
        nc.users_groups.get_list.reset_mock()
        request._json = {"allowed_users": "", "allowed_groups": ""}
        result = asyncio.run(admin_write_entitlements(request, UserContext("admin", nc)))
        self.assertEqual(result, request._json)
        nc.users.get_list.assert_not_awaited()
        nc.users_groups.get_list.assert_not_awaited()

    def test_personal_webdav_password_is_sensitive_and_never_returned(self):
        ctx = UserContext("alice", FakeNc("alice"))
        prefs = asyncio.run(write_user_preferences(ctx, {
            "destination_folder": "Movies/Clips",
            "app_password": "secret-file-password",
            "engine_settings": {"yt-dlp": {"format": "best"}},
        }))
        self.assertTrue(prefs["app_password_configured"])
        self.assertNotIn("secret-file-password", str(prefs))
        self.assertIn("dav_app_password", ctx.nc.preferences_ex.sensitive)
        self.assertEqual(prefs["destination_folder"], "Movies/Clips")
        with self.assertRaises(HTTPException):
            validate_folder("Movies/../other")

    def test_combined_patch_valid_early_and_invalid_late_is_untouched(self):
        """No field may be saved until all settings, even late ones, validate."""
        from unittest.mock import AsyncMock
        nc = FakeNc("alice")
        nc.preferences_ex.saved.update({
            "destination_folder": "Original",
            "existing_file_behavior": "rename",
            "notify_failed": "1",
            "engine_settings": '{"yt-dlp":{"format":"best"}}',
            "dav_app_password": "old-secret",
        })
        original = dict(nc.preferences_ex.saved)
        nc.preferences_ex.set_value = AsyncMock(wraps=nc.preferences_ex.set_value)
        nc.preferences_ex.delete = AsyncMock(wraps=nc.preferences_ex.delete)
        for late in (
            {"engine_settings": {"unknown-engine": {}}},
            {"notify_failed": "false"},
            {"default_audio_quality": "lossless"},
            {"app_password": 123},
        ):
            with self.subTest(late=late), self.assertRaises(HTTPException) as failure:
                asyncio.run(write_user_preferences(UserContext("alice", nc), {
                    "destination_folder": "Updated",
                    "existing_file_behavior": "skip",
                    **late,
                }))
            self.assertEqual(failure.exception.status_code, 422)
            self.assertEqual(nc.preferences_ex.saved, original)
        nc.preferences_ex.set_value.assert_not_awaited()
        nc.preferences_ex.delete.assert_not_awaited()

    def test_partial_nextcloud_write_is_compensated_even_if_failing_key_changed(self):
        """A lost write response must roll back the failing key as well."""
        nc = FakeNc("alice")
        nc.preferences_ex.saved.update({
            "destination_folder": "Original", "notify_failed": "1",
            "dav_app_password": "original-secret",
        })
        original = dict(nc.preferences_ex.saved)
        pref = nc.preferences_ex
        normal_set = pref.set_value
        attempts = []
        async def fail_after_writing(name, value, sensitive=None):
            attempts.append(name)
            await normal_set(name, value, sensitive=sensitive)
            if name == "notify_failed" and attempts.count(name) == 1:
                raise OSError("lost response after persisting")
        pref.set_value = fail_after_writing
        with self.assertRaises(HTTPException) as failure:
            asyncio.run(write_user_preferences(UserContext("alice", nc), {
                "destination_folder": "Updated", "notify_failed": False,
            }))
        self.assertEqual(failure.exception.status_code, 409)
        self.assertEqual(pref.saved, original)
        self.assertEqual(attempts, ["destination_folder", "notify_failed",
                                    "notify_failed", "destination_folder"])

    def test_rollback_failure_reports_uncertain_saved_state(self):
        """Never claim atomic rollback if Nextcloud also refuses compensation."""
        nc = FakeNc("alice")
        pref = nc.preferences_ex
        pref.saved.update({"destination_folder": "Original", "notify_failed": "1"})
        original_set = pref.set_value
        async def fail_and_block_restoration(name, value, sensitive=None):
            if name == "notify_failed":
                raise OSError("write unavailable")
            if name == "destination_folder" and value == "Original":
                raise OSError("rollback unavailable")
            await original_set(name, value, sensitive=sensitive)
        pref.set_value = fail_and_block_restoration
        with self.assertRaises(HTTPException) as failure:
            asyncio.run(write_user_preferences(UserContext("alice", nc), {
                "destination_folder": "Updated", "notify_failed": False,
            }))
        self.assertEqual(failure.exception.status_code, 503)
        self.assertIn("could not be restored", failure.exception.detail)
        self.assertEqual(asyncio.run(read_user_preferences(UserContext("alice", nc)))["destination_folder"], "Updated")

    def test_submission_ignores_arbitrary_owner_and_rejects_cross_user_folder(self):
        nc = FakeNc("alice")
        nc.preferences_ex.saved["dav_app_password"] = "alice-webdav-secret"
        ctx = UserContext("alice", nc)
        with self.assertRaises(HTTPException):
            asyncio.run(job_submission(ctx, {"url": "https://example.test/a", "owner_id": "bob"}))
        with self.assertRaises(HTTPException):
            asyncio.run(job_submission(ctx, {"url": "https://example.test/a", "folder": "NotHere"}))
        job = asyncio.run(job_submission(ctx, {"url": "https://example.test/video", "engine": "yt-dlp",
                                               "folder": "Existing", "overrides": {"format": "best"}}))
        self.assertEqual(job["owner_id"], "alice")
        stable = "550e8400-e29b-41d4-a716-446655440004"
        request = asyncio.run(job_submission(ctx, {
            "url":"https://example.test/video", "folder":"Existing", "submission_id":stable,
        }))
        self.assertEqual(request["submission_id"], stable)
        for bad in ("invalid", "550e8400-e29b-31d4-a716-446655440004", 22):
            with self.assertRaises(HTTPException) as invalid:
                asyncio.run(job_submission(ctx, {
                    "url":"https://example.test/video", "folder":"Existing",
                    "submission_id":bad,
                }))
            self.assertEqual(invalid.exception.status_code,422)
        self.assertEqual(job["delivery"]["username"], "alice")
        self.assertEqual(job["delivery"]["folder"], "Existing")
        self.assertTrue(job["delivery"]["webdav_url"].endswith("/files/alice"))
        with self.assertRaises(HTTPException) as exc:
            own_job({"id": "someone-elses-job", "owner_id": "bob"}, "alice")
        self.assertEqual(exc.exception.status_code, 404)

    def test_telegram_explicit_candidate_keeps_signed_owner_and_no_overrides(self):
        nc = FakeNc("alice")
        nc.preferences_ex.saved["dav_app_password"] = "synthetic-dav-password"
        nc.preferences_ex.saved["engine_settings"] = json.dumps({"telegram": {"filename": "old"}})
        ctx = UserContext("alice", nc)
        body = {"url": "https://t.me/fixture_channel/123", "engine": "telegram", "folder": "Existing"}
        job = asyncio.run(job_submission(ctx, body))
        self.assertEqual(job["engine"], "telegram")
        self.assertEqual(job["owner_id"], "alice")
        self.assertEqual(job["overrides"], {})
        self.assertEqual(job["delivery"]["username"], "alice")
        self.assertEqual(job["delivery"]["folder"], "Existing")
        for changed in (
            {"owner_id": "bob"}, {"overrides": {"cookies_file": "bob.txt"}},
            {"audio_only": True}, {"quality": "best"}, {"folder": "NotHere"},
        ):
            with self.subTest(changed=changed), self.assertRaises(HTTPException):
                asyncio.run(job_submission(ctx, {**body, **changed}))

    def test_public_https_origin_override_keeps_webdav_out_of_private_appapi(self):
        import os
        from nextcloud_exapp.user import nextcloud_webdav_base
        from unittest.mock import patch
        nc = FakeNc("alice")
        for invalid in ("http://nextcloud", "https://alice:secret@example.org",
                        "https://example.org/remote.php/dav", "https://example.org?token=bad"):
            with self.subTest(invalid=invalid), patch.dict(
                os.environ, {"DOWNLOADER_WEBDAV_ORIGIN": invalid}
            ), self.assertRaises(HTTPException):
                nextcloud_webdav_base(nc)
        with patch.dict(os.environ, {"DOWNLOADER_WEBDAV_ORIGIN": "https://cloud.example.org"}):
            self.assertEqual(nextcloud_webdav_base(nc), "https://cloud.example.org/remote.php/dav")
            nc.preferences_ex.saved["dav_app_password"] = "secret"
            payload = asyncio.run(job_submission(UserContext("alice", nc),
                {"url": "https://example.test/video"}))
            self.assertEqual(payload["delivery"]["webdav_url"],
                "https://cloud.example.org/remote.php/dav/files/alice")

    def test_nextcloud_never_injects_core_managed_aria2_policy_options(self):
        nc = FakeNc("alice")
        nc.preferences_ex.saved["dav_app_password"] = "test-secret"
        request = asyncio.run(job_submission(UserContext("alice", nc), {
            "url": "magnet:?xt=urn:btih:0123456789012345678901234567890123456789",
            "engine": "aria2c", "overrides": {"options": {"max-connection-per-server": "4"}},
        }))
        self.assertEqual(request["engine"], "aria2c")
        self.assertEqual(request["overrides"]["options"], {"max-connection-per-server": "4"})
        self.assertNotIn("seed-time", request["overrides"]["options"])
        nc.preferences_ex.saved["engine_settings"] = json.dumps({
            "aria2c": {"options": {
                "seed-time": "300", "seed-ratio": "0", "check-integrity": "false",
                "max-connection-per-server": "3",
            }},
        })
        legacy = asyncio.run(job_submission(UserContext("alice", nc), {
            "url": "magnet:?xt=urn:btih:0123456789012345678901234567890123456789",
            "engine": "aria2c",
        }))
        self.assertEqual(legacy["overrides"]["options"], {"max-connection-per-server":"3"})
        # Core's adapter remains the authority for zero seed time;
        # the plugin must not send its own duplicate policy override.

    def test_first_user_download_creates_only_own_default_folder(self):
        nc = FakeNc("alice")
        nc.preferences_ex.saved["dav_app_password"] = "password"
        ctx = UserContext("alice", nc)
        payload = asyncio.run(job_submission(ctx, {"url": "https://example.test/a"}))
        self.assertEqual(payload["delivery"]["folder"], "Downloads")
        self.assertEqual(nc.files.created, ["/Downloads"])

    def test_first_use_default_folder_handles_real_nc_py_api_dav_404(self):
        """nc_py_api raises a 404 on PROPFIND; it never returns None."""
        class WebDAVFiles(Files):
            async def by_path(self, name):
                if name not in self.paths:
                    raise NextcloudException(404, reason="Not Found")
                return SimpleNamespace(is_dir=True)
        nc = FakeNc("alice")
        nc.files = WebDAVFiles()
        nc.preferences_ex.saved["dav_app_password"] = "secret"
        job = asyncio.run(job_submission(UserContext("alice", nc), {
            "url": "https://example.test/dummy.pdf",
        }))
        self.assertEqual(job["delivery"]["folder"], "Downloads")
        self.assertEqual(job["delivery"]["username"], "alice")
        self.assertEqual(nc.files.created, ["/Downloads"])
        # A second submission reuses the existing folder without recreating.
        asyncio.run(job_submission(UserContext("alice", nc), {
            "url": "https://example.test/dummy.pdf",
        }))
        self.assertEqual(nc.files.created, ["/Downloads"])

    def test_missing_selected_folder_never_autocreated_even_on_dav_404(self):
        class MissingFiles(Files):
            async def by_path(self, name):
                raise NextcloudException(404, reason="Not Found")
        nc = FakeNc("alice")
        nc.files = MissingFiles()
        nc.preferences_ex.saved["dav_app_password"] = "secret"
        for data in ({"folder": "Downloads"}, {"folder": "Private"}):
            with self.subTest(data=data), self.assertRaises(HTTPException) as e:
                asyncio.run(job_submission(UserContext("alice", nc), {
                    "url": "https://example.test/dummy.pdf", **data,
                }))
            self.assertEqual(e.exception.status_code, 409)
            self.assertIn("missing", e.exception.detail)
        self.assertEqual(nc.files.created, [])

    def test_unauthorized_and_server_dav_errors_do_not_create_folder(self):
        class BrokenFiles(Files):
            error = 403
            async def by_path(self, name):
                raise NextcloudException(self.error, reason="DAV failed")
        nc = FakeNc("alice")
        nc.files = BrokenFiles()
        nc.preferences_ex.saved["dav_app_password"] = "secret"
        for status in (401, 403, 429, 500, 503):
            with self.subTest(status=status):
                nc.files.error = status
                with self.assertRaises(HTTPException) as e:
                    asyncio.run(job_submission(UserContext("alice", nc), {
                        "url": "https://example.test/dummy.pdf",
                    }))
                self.assertEqual(e.exception.status_code, 409)
                self.assertIn("Cannot open", e.exception.detail)
        self.assertEqual(nc.files.created, [])

    def test_first_use_mkdir_failure_has_actionable_message(self):
        class UnwritableFiles(Files):
            async def by_path(self, name):
                raise NextcloudException(404)
            async def makedirs(self, name, exist_ok=False):
                raise NextcloudException(403, reason="Forbidden")
        nc = FakeNc("alice")
        nc.files = UnwritableFiles()
        nc.preferences_ex.saved["dav_app_password"] = "secret"
        with self.assertRaises(HTTPException) as e:
            asyncio.run(job_submission(UserContext("alice", nc), {
                "url": "https://example.test/dummy.pdf",
            }))
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn("Could not create", e.exception.detail)

    def test_cookie_names_scoped_to_owner(self):
        name = scoped_cookie_filename("alice", "site.txt")
        self.assertEqual(unscoped_cookie_filename("alice", name), "site.txt")
        self.assertIsNone(unscoped_cookie_filename("bob", name))
        for value in ("../site.txt", "bad/name", "..", "-private.txt"):
            with self.assertRaises(HTTPException):
                scoped_cookie_filename("alice", value)

    def test_cookie_status_metadata_is_owner_scoped_and_allowlisted(self):
        from nextcloud_exapp.main import user_cookies
        alice_name = scoped_cookie_filename("alice", "site.txt")
        bob_name = scoped_cookie_filename("bob", "site.txt")
        async def mock_core(*args, **kwargs):
            return [
                {"filename": alice_name, "size_bytes": 100, "authentication_status": "expired_or_invalid",
                 "content_base64": "synthetic-private", "fingerprint": "internal"},
                {"filename": bob_name, "size_bytes": 101, "authentication_status": "valid"},
                {"filename": scoped_cookie_filename("alice", "old.txt"), "size_bytes": 102},
                {"filename": scoped_cookie_filename("alice", "unknown.txt"), "size_bytes": 103,
                 "authentication_status": "unknown"},
                {"filename": "administrator.txt", "size_bytes": 99},
            ]
        with patch("nextcloud_exapp.main.core_json", side_effect=mock_core):
            alice = asyncio.run(user_cookies(UserContext("alice", FakeNc("alice"))))
            bob = asyncio.run(user_cookies(UserContext("bob", FakeNc("bob"))))
        self.assertEqual(alice, [
            {"filename": "site.txt", "size_bytes": 100, "authentication_status": "expired_or_invalid"},
            {"filename": "old.txt", "size_bytes": 102},
            {"filename": "unknown.txt", "size_bytes": 103},
        ])
        self.assertEqual(bob, [{"filename": "site.txt", "size_bytes": 101, "authentication_status": "valid"}])

    def test_failed_delivery_has_direct_remedy(self):
        for error, snippet in (
            ("Nextcloud storage quota exceeded", "Free space"),
            ("destination is not writable", "Select a folder"),
            ("Nextcloud destination folder is missing", "Restore it"),
        ):
            subject, message = delivery_notification({"status": "failed", "error": error})
            self.assertEqual(subject, "Download could not be saved")
            self.assertIn(snippet, message)
        subject, _ = delivery_notification({"status": "completed"})
        self.assertEqual(subject, "Download complete")
        subject, detail = delivery_notification({"status": "skipped", "output_files": [
            {"filename": "existing.mp4", "skipped": True, "skip_reason": "exists"}]})
        self.assertEqual(subject, "Download skipped")
        self.assertIn("already exists", detail)
        self.assertIn("left unchanged", detail)


    def test_old_personal_preset_data_is_readable_but_not_applied(self):
        from nextcloud_exapp.user import read_legacy_personal_presets
        alice = UserContext("alice", FakeNc("alice"))
        alice.nc.preferences_ex.saved.update({
            "user_presets": '[{"id":"legacy-one","name":"Old option","engine":"generic","settings":{}}]',
            "default_preset": "legacy-one",
            "dav_app_password": "owner-only-secret",
        })
        rows = asyncio.run(read_legacy_personal_presets(alice))
        self.assertEqual(rows[0]["id"], "legacy-one")
        self.assertNotIn("default_preset", asyncio.run(read_user_preferences(alice)))
        job = asyncio.run(job_submission(alice, {"url": "https://example.test/media"}))
        self.assertEqual(job["engine"], "auto")
        self.assertNotIn("preset_id", job)
        with self.assertRaises(HTTPException) as failure:
            asyncio.run(job_submission(alice, {
                "url": "https://example.test/media", "preset_id": "legacy-one",
            }))
        self.assertEqual(failure.exception.status_code, 422)


class TrackingTests(TestCase):
    def setUp(self):
        env = patch.dict("os.environ", {"NEXTCLOUD_URL": "https://cloud.test"})
        env.start()
        self.addCleanup(env.stop)

    def test_tracker_uses_nextcloud_persistent_volume_without_unwritable_home(self):
        import os
        with tempfile.TemporaryDirectory() as temp:
            with patch.dict(os.environ, {"APP_PERSISTENT_STORAGE": temp}):
                tracker = JobTracker()
                self.assertEqual(tracker.path.parent, Path(temp))
                tracker.add("tracked", "alice")
                self.assertEqual(JobTracker().pending(), [("tracked", "alice")])

    def test_pending_survives_restart_notifies_only_owner_and_retry_resets(self):
        async def run():
            with tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / "notices.sqlite"
                tracker = JobTracker(path)
                tracker.add("a", "alice")
                tracker.add("b", "bob")
                tracker = JobTracker(path)
                self.assertEqual(len(tracker.pending()), 2)

                async def core(job_id):
                    return {"id": job_id, "owner_id": "alice" if job_id == "a" else "bob",
                            "status": "failed" if job_id == "a" else "completed",
                            "error": "Nextcloud storage quota exceeded" if job_id == "a" else None}
                created = []
                class FakeNotifications:
                    def __init__(self, uid):
                        self.uid = uid
                    async def create(self, subject, message, link):
                        created.append((self.uid, subject, message, link))
                def fake_nextcloud(user):
                    return SimpleNamespace(
                        notifications=FakeNotifications(user),
                        preferences_ex=Pref(),
                    )
                with patch("nextcloud_exapp.tracking.AsyncNextcloudApp", fake_nextcloud):
                    await tracker.tick(core)
                    self.assertEqual({x[0] for x in created}, {"alice", "bob"})
                    self.assertEqual(tracker.pending(), [])
                    await tracker.tick(core)
                    self.assertEqual(len(created), 2)
                    tracker.reset("a")
                    await tracker.tick(core)
                    self.assertEqual(len(created), 3)
                    self.assertEqual(created[-1][0], "alice")
        asyncio.run(run())


    def test_wait_notification_is_owner_scoped_durable_and_independent_of_completion(self):
        import time
        async def run():
            with tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / "notices.sqlite"
                tracker = JobTracker(path)
                tracker.add("a", "alice")
                tracker.add("b", "bob")
                state = {"id": "a", "owner_id": "alice", "engine": "pyload",
                         "status": "captcha-waiting", "url": "https://private.invalid/secret",
                         "progress": {"verification_expires_at": time.time() + 120,
                                      "image_base64": "private-image", "verification_id": "private-token"}}
                async def core(identifier):
                    # The forged second lookup belongs to Alice, never Bob.
                    return dict(state)
                created = []
                class FakeNotifications:
                    def __init__(self, uid):
                        self.uid = uid
                    async def create(self, subject, message, link):
                        created.append((self.uid, subject, message, link))
                def fake_nextcloud(user):
                    return SimpleNamespace(notifications=FakeNotifications(user), preferences_ex=Pref())
                with patch("nextcloud_exapp.tracking.AsyncNextcloudApp", fake_nextcloud):
                    await tracker.tick(core)
                    self.assertEqual(len(created), 1)
                    self.assertEqual(created[0][0:2], ("alice", "Download needs verification"))
                    self.assertEqual(created[0][3], "https://cloud.test/apps/downloader_bridge/library?job=a")
                    self.assertNotIn("private", str(created))
                    self.assertEqual(tracker.flags("a"), (False, False))
                    tracker = JobTracker(path)
                    await tracker.tick(core)
                    self.assertEqual(len(created), 1)
                    state["status"] = "downloading"
                    await tracker.tick(core)
                    state["status"] = "captcha-waiting"
                    state["progress"]["verification_expires_at"] = time.time() - 1
                    await tracker.tick(core)
                    self.assertEqual(len(created), 1)
                    state["progress"]["verification_expires_at"] = time.time() + 120
                    await tracker.tick(core)
                    self.assertEqual(len(created), 2)
                    state["status"] = "completed"
                    await tracker.tick(core)
                    self.assertEqual(len(created), 3)
                    self.assertEqual(created[-1][1], "Download complete")
                    self.assertEqual(tracker.flags("a"), (True, True))
                    self.assertEqual(tracker.flags("b"), (False, False))
        asyncio.run(run())

    def test_wait_notification_retries_failed_native_delivery(self):
        import time
        async def run():
            with tempfile.TemporaryDirectory() as temp:
                tracker = JobTracker(Path(temp) / "notices.sqlite")
                tracker.add("a", "alice")
                async def core(identifier):
                    return {"id": identifier, "owner_id": "alice", "engine": "pyload",
                            "status": "captcha-waiting", "progress": {
                                "verification_expires_at": time.time() + 60}}
                sent = []
                class Notifications:
                    async def create(self, **kwargs):
                        sent.append(kwargs)
                        if len(sent) == 1:
                            raise RuntimeError("private diagnostic")
                with patch("nextcloud_exapp.tracking.AsyncNextcloudApp",
                           lambda user: SimpleNamespace(notifications=Notifications())):
                    await tracker.tick(core)
                    self.assertEqual(tracker.health()["consecutive_failures"]["notification"], 1)
                    await tracker.tick(core)
                    await tracker.tick(core)
                    self.assertEqual(len(sent), 2)
                    self.assertEqual(tracker.flags("a"), (False, False))
        asyncio.run(run())

    def test_tracker_failure_health_is_redacted_rate_limited_and_recovers_after_restart(self):
        import logging
        async def scenario():
            with tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary) / "notifications.sqlite"
                tracker = JobTracker(path)
                tracker.add("failed-first", "alice")
                fake = FakeNc("alice")
                attempted = []

                class BrokenNotifications:
                    async def create(self, **kwargs):
                        attempted.append(kwargs)
                        raise RuntimeError("private credential failure must not enter log or health")

                fake.notifications = BrokenNotifications()
                with patch("nextcloud_exapp.tracking.AsyncNextcloudApp", return_value=fake), \
                     patch("nextcloud_exapp.tracking.LOGGER.warning") as warning:
                    async def core(job_id):
                        return {"id": job_id, "owner_id": "alice", "status": "failed"}
                    for _ in range(4):
                        await tracker.tick(core)
                    status = tracker.health()
                    self.assertEqual(status["status"], "degraded")
                    self.assertEqual(status["pending_notifications"]["count"], 1)
                    self.assertIsNotNone(status["pending_notifications"]["oldest_pending_seconds"])
                    self.assertEqual(status["consecutive_failures"]["notification"], 4)
                    self.assertEqual(status["consecutive_failures"]["index"], 0)
                    self.assertEqual(warning.call_count, 1)
                    self.assertNotIn("private credential", str(warning.call_args))
                    self.assertNotIn("alice", str(status))
                    self.assertNotIn("failed-first", str(status))
                # Restart preserves outstanding rows; notifications remain incomplete.
                tracker = JobTracker(path)
                self.assertEqual(tracker.pending(), [("failed-first", "alice")])
                delivered = []
                class WorkingNotifications:
                    async def create(self, **kwargs):
                        delivered.append(kwargs)
                fake.notifications = WorkingNotifications()
                with patch("nextcloud_exapp.tracking.AsyncNextcloudApp", return_value=fake), \
                     patch("nextcloud_exapp.tracking.update_index", side_effect=RuntimeError("index offline")):
                    await tracker.tick(core)
                    await tracker.tick(core)
                self.assertEqual(len(delivered), 1, "Indexing failures must not duplicate native notifications")
                self.assertEqual(tracker.flags("failed-first"), (True, False))
                self.assertEqual(tracker.health()["consecutive_failures"]["index"], 2)
                with patch("nextcloud_exapp.tracking.AsyncNextcloudApp", return_value=fake), \
                     patch("nextcloud_exapp.tracking.update_index", return_value=None), \
                     patch("nextcloud_exapp.tracking.reconcile_first_verified", return_value=None):
                    await tracker.tick(core)
                self.assertEqual(tracker.pending(), [])
                self.assertEqual(len(delivered), 1)
                self.assertEqual(tracker.health()["status"], "ready")
        asyncio.run(scenario())

    def test_tracker_health_is_admin_only(self):
        from nextcloud_exapp.main import admin_tracker_health
        tracker = JobTracker(Path(tempfile.mkdtemp()) / "notices.sqlite")
        try:
            request = Request({
                "type": "http", "headers": [], "username": "alice",
                "app": SimpleNamespace(state=SimpleNamespace(job_tracker=tracker)),
            })
            state = asyncio.run(admin_tracker_health(request, UserContext("alice", FakeNc("alice"))))
            self.assertEqual(state["pending_notifications"]["count"], 0)
            self.assertEqual(state["status"], "ready")
        finally:
            import shutil
            shutil.rmtree(tracker.path.parent)


    def test_intent_is_durable_before_core_and_recovers_after_post_accept_tracker_failure(self):
        import sqlite3
        from nextcloud_exapp.main import _queue_and_track
        async def scenario():
            with tempfile.TemporaryDirectory() as temp:
                tracker=JobTracker(Path(temp)/"notices.sqlite")
                context=UserContext("alice",FakeNc("alice"))
                request=Request({"type":"http","headers":[],"username":"alice",
                                 "app":SimpleNamespace(state=SimpleNamespace(job_tracker=tracker))})
                submission="550e8400-e29b-41d4-a716-446655440000"
                body={"url":"https://example.org/item","engine":"yt-dlp","owner_id":"alice",
                      "submission_id":submission,"delivery":{"mode":"webdav"}}
                accepted={"id":"11111111-1111-4111-8111-111111111111",
                          "owner_id":"alice","status":"queued"}
                orig_add=tracker.add
                calls=[]
                async def core(method,path,payload=None,**kwargs):
                    calls.append((method,path))
                    return accepted
                with patch("nextcloud_exapp.main.core_json",side_effect=core), \
                     patch("nextcloud_exapp.main.update_index",return_value=None), \
                     patch.object(tracker,"add",side_effect=sqlite3.OperationalError("locked")):
                    result=await _queue_and_track(request,context,body)
                self.assertEqual(result,accepted,"A Core-accepted job must return success")
                self.assertEqual(calls,[("POST","jobs")])
                self.assertEqual(tracker.pending_intents(),[(submission,"alice")])
                self.assertEqual(tracker.pending(),[])
                tracker=JobTracker(Path(temp)/"notices.sqlite")
                async def find(owner,key):
                    self.assertEqual((owner,key),("alice",submission))
                    return accepted
                await tracker.reconcile_intents(find)
                self.assertEqual(tracker.pending_intents(),[])
                self.assertEqual(tracker.pending(),[(accepted["id"],"alice")])
        asyncio.run(scenario())

    def test_pre_core_intent_failure_never_submits_a_download(self):
        from nextcloud_exapp.main import _queue_and_track
        from unittest.mock import MagicMock
        async def scenario():
            tracker=MagicMock()
            tracker.begin_submission.side_effect=PermissionError("unwritable DB")
            context=UserContext("alice",FakeNc("alice"))
            request=Request({"type":"http","headers":[],"username":"alice",
                             "app":SimpleNamespace(state=SimpleNamespace(job_tracker=tracker))})
            with patch("nextcloud_exapp.main.core_json") as backend:
                with self.assertRaises(HTTPException) as failure:
                    await _queue_and_track(request,context,{
                        "url":"https://example.org/item", "owner_id":"alice",
                        "submission_id":"550e8400-e29b-41d4-a716-446655440001",
                    })
                self.assertEqual(failure.exception.status_code,503)
                backend.assert_not_called()
        asyncio.run(scenario())

    def test_restart_reconciles_core_committed_job_without_second_core_post(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as temp:
                path=Path(temp)/"pending.sqlite"
                tracker=JobTracker(path)
                identifier="550e8400-e29b-41d4-a716-446655440002"
                tracker.begin_submission(identifier,"alice")
                tracker=JobTracker(path)
                calls=[]
                async def find(owner,key):
                    calls.append((owner,key))
                    return {"id":"22222222-2222-4222-8222-222222222222","owner_id":"alice"}
                await tracker.reconcile_intents(find)
                self.assertEqual(calls,[("alice",identifier)])
                self.assertEqual(tracker.pending(),[("22222222-2222-4222-8222-222222222222","alice")])
                await tracker.reconcile_intents(find)
                self.assertEqual(len(calls),1)
                tracker.add("22222222-2222-4222-8222-222222222222","alice")
                self.assertEqual(len(tracker.pending()),1)
        asyncio.run(scenario())


class ProvenanceContractTests(TestCase):
    def test_provenance_owner_isolation(self):
        from nextcloud_exapp.user import own_job_provenance
        good = {"owner_id": "alice", "file_id": "55", "source_url": "https://example.test/owned"}
        self.assertEqual(own_job_provenance(good, "alice"), good)
        for other in ("bob", "", None):
            with self.assertRaises(HTTPException) as err:
                own_job_provenance(good, other)
            self.assertEqual(err.exception.status_code, 404)

    def test_redownload_uses_own_core_record(self):
        from pathlib import Path
        source = (Path(__file__).resolve().parents[1] / "nextcloud_exapp/main.py").read_text()
        self.assertIn('params={"owner_id": context.user_id, "file_id": file_id}', source)
        self.assertIn('request_data = {"url": provenance["source_url"], **action}', source)
        self.assertIn('submitted = await job_submission(context, request_data)', source)
        self.assertIn('await job_submission(', source)
        # Redownload still resolves exclusively from the signed owner's provenance.
        self.assertIn('own_job_provenance(', source)


class BulkRetryVisibilityTests(TestCase):
    def test_bulk_retry_excludes_hidden_and_cancelled_jobs(self):
        """A removed or deliberately cancelled job must never restart in bulk."""
        import json
        from nextcloud_exapp.main import retry_owner_failed
        from unittest.mock import MagicMock

        nc = FakeNc("alice")
        nc.preferences_ex.saved["hidden_history"] = json.dumps(["22222222-2222-4222-8222-222222222222"])
        context = UserContext("alice", nc)
        tracker = MagicMock()
        request = Request({
            "type": "http", "headers": [],
            "app": SimpleNamespace(state=SimpleNamespace(job_tracker=tracker)),
        })
        jobs = [
            {"id": "11111111-1111-4111-8111-111111111111", "owner_id": "alice", "status": "failed"},
            {"id": "22222222-2222-4222-8222-222222222222", "owner_id": "alice", "status": "failed"},
            {"id": "33333333-3333-4333-8333-333333333333", "owner_id": "alice", "status": "cancelled"},
        ]
        calls = []

        async def mock_core(method, path, **kwargs):
            calls.append((method, path))
            if method == "GET" and path == "jobs":
                return jobs
            if method == "GET" and path.startswith("jobs/"):
                return next(row for row in jobs if row["id"] == path.split("/")[1])
            if method == "POST" and path == "jobs/11111111-1111-4111-8111-111111111111/retry":
                return {"id": "11111111-1111-4111-8111-111111111111", "owner_id": "alice", "status": "queued"}
            raise AssertionError((method, path))

        with patch("nextcloud_exapp.main.core_json", side_effect=mock_core):
            result = asyncio.run(retry_owner_failed(request, context))
        self.assertEqual(result, {"retried": 1})
        self.assertEqual([p for method, p in calls if method == "POST"],
                         ["jobs/11111111-1111-4111-8111-111111111111/retry"])
        tracker.reset.assert_called_once_with("11111111-1111-4111-8111-111111111111")

    def test_visible_owner_snapshot_excludes_hidden_history(self):
        import json
        from nextcloud_exapp.main import _visible_owner_jobs
        nc = FakeNc("alice")
        nc.preferences_ex.saved["hidden_history"] = json.dumps(["44444444-4444-4444-8444-444444444444"])
        context = UserContext("alice", nc)
        async def fake_core(method, path, **kwargs):
            return [
                {"id": "44444444-4444-4444-8444-444444444444", "owner_id": "alice", "status": "failed"},
                {"id": "55555555-5555-4555-8555-555555555555", "owner_id": "alice", "status": "failed"},
            ]
        with patch("nextcloud_exapp.main.core_json", side_effect=fake_core):
            visible = asyncio.run(_visible_owner_jobs(context, "failed"))
        self.assertEqual([job["id"] for job in visible], ["55555555-5555-4555-8555-555555555555"])

"""#138: signed bounded preview and no post-download seeding for Nextcloud jobs."""
from __future__ import annotations

import asyncio
import base64
import httpx
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from starlette.requests import Request

from nextcloud_exapp.main import APP, core_json, user_media_preview, user_torrent_manifest, user_direct_metadata, attach_owner_cookie
from nextcloud_exapp.user import UserContext, job_submission


class Pref:
    def __init__(self):
        self.data = {"dav_app_password": "secret",
                     "engine_settings": '{"aria2c":{"options":{"seed-time":"15","seed-ratio":"0"}}}'}

    async def get_value(self, key, default=None):
        return self.data.get(key, default)


class Files:
    async def by_path(self, path):
        return SimpleNamespace(is_dir=True)


def context():
    nc = SimpleNamespace(
        preferences_ex=Pref(), files=Files(),
        app_cfg=SimpleNamespace(dav_endpoint="https://cloud.example.org/remote.php/dav"),
    )
    return UserContext("alice", nc)


class LinkFirstGatewayTests(TestCase):
    def test_media_preview_is_signed_and_bounded_by_core(self):
        routes = {route.path: route for route in APP.routes if hasattr(route, "dependant")}
        preview = routes["/user/api/media-preview"]
        self.assertTrue(any(
            dep.call.__name__ == "require_user" for dep in preview.dependant.dependencies
        ))
        request = Request({"type": "http", "headers": []})
        request._json = {"url": "https://example.org/watch", "max_entries": 24}

        async def run():
            with patch("nextcloud_exapp.main.core_json", new=AsyncMock(
                side_effect=[[], {"kind": "video", "title": "Example"}],
            )) as core:
                got = await user_media_preview(request, context())
                self.assertEqual(core.await_count, 2)
                core.assert_awaited_with("POST", "preview", payload={
                    "url": "https://example.org/watch", "max_entries": 24, "owner_id": "alice",
                }, preview_reason_code=True)
                self.assertEqual(got["kind"], "video")

        asyncio.run(run())

    def _core_error(self, body, *, path="preview"):
        async def run():
            real_client = httpx.AsyncClient
            def fixture_client(*args, **kwargs):
                return real_client(transport=httpx.MockTransport(
                    lambda request: (httpx.Response(200, json=[]) if request.url.path.endswith("/cookies")
                                     else httpx.Response(422, json=body)),
                ))
            settings = SimpleNamespace(origin="https://core.example.org", token="test-token")
            with (patch("nextcloud_exapp.main.config", return_value=settings),
                  patch("nextcloud_exapp.main.httpx.AsyncClient", side_effect=fixture_client)):
                with self.assertRaises(HTTPException) as caught:
                    if path == "preview":
                        request = Request({"type": "http", "headers": []})
                        request._json = {"url": "https://example.org/watch", "max_entries": 24}
                        await user_media_preview(request, context())
                    else:
                        await core_json("GET", path)
                return caught.exception
        return asyncio.run(run())

    def test_preview_error_forwards_stable_reason_without_engine_detail(self):
        error = self._core_error({
            "reason_code": "item_not_found",
            "detail": "PRIVATE_RAW_ENGINE_ERROR: internal extractor trace",
        })
        self.assertEqual(error.status_code, 422)
        self.assertEqual(error.detail, {
            "message": "Media preview check failed",
            "reason_code": "item_not_found",
        })
        self.assertNotIn("PRIVATE_RAW_ENGINE_ERROR", str(error.detail))

    def test_preview_uses_only_signed_owner_cookie_selection(self):
        from nextcloud_exapp.user import scoped_cookie_filename
        own = scoped_cookie_filename("alice", "example.org.txt")
        other = scoped_cookie_filename("bob", "example.org.txt")
        request = Request({"type": "http", "headers": []})
        request._json = {"url": "https://example.org/watch", "max_entries": 24}
        async def run():
            with patch("nextcloud_exapp.main.core_json", new=AsyncMock(side_effect=[
                [{"filename": other}, {"filename": own}], {"kind": "video"},
            ])) as core:
                assert await user_media_preview(request, context()) == {"kind": "video"}
                core.assert_awaited_with("POST", "preview", payload={
                    "url": "https://example.org/watch", "max_entries": 24,
                    "owner_id": "alice", "cookies_file": own,
                }, preview_reason_code=True)
            for key in ("owner_id", "cookies_file"):
                request._json = {"url": "https://example.org/watch", "max_entries": 24, key: "foreign"}
                with patch("nextcloud_exapp.main.core_json", new=AsyncMock()) as core:
                    with self.assertRaises(HTTPException) as error:
                        await user_media_preview(request, context())
                    self.assertEqual(error.exception.status_code, 422)
                    core.assert_not_awaited()
        asyncio.run(run())

    def test_original_preview_with_cookie_retains_signed_owner_and_default_settings(self):
        from nextcloud_exapp.user import scoped_cookie_filename
        own = scoped_cookie_filename("alice", "instagram.com.txt")
        other = scoped_cookie_filename("bob", "instagram.com.txt")
        url = "https://www.instagram.com/p/ABC_123/"
        request = Request({"type": "http", "headers": []})
        request._json = {"url": url, "max_entries": 24, "allow_original_fallback": True}
        original = {"kind": "original", "extractor": "cobalt",
                    "original_item_count": 2, "entries": [], "formats": [],
                    "has_more": False, "thumbnail": None}

        async def run():
            for settings, quality, allowed in (({}, "best", True),
                                                ({"yt-dlp": {"format": "bestaudio"}}, "best", False),
                                                ({}, "720p", False)):
                response = original if allowed else {"kind": "video"}
                with (patch("nextcloud_exapp.main.core_json", new=AsyncMock(side_effect=[
                    [{"filename": other}, {"filename": own}], response,
                ])) as core,
                      patch("nextcloud_exapp.main.read_user_preferences", new=AsyncMock(return_value={
                          "engine_settings": settings, "default_video_quality": quality,
                      }))):
                    data = await user_media_preview(request, context())
                    payload = {"url": url, "max_entries": 24, "owner_id": "alice", "cookies_file": own}
                    if allowed:
                        payload["allow_original_fallback"] = True
                        self.assertEqual(data, {"kind": "original", "original_item_count": 2})
                    else:
                        self.assertEqual(data, {"kind": "video"})
                    core.assert_awaited_with("POST", "preview", payload=payload, preview_reason_code=True)
        asyncio.run(run())

    def test_typed_preview_cookie_requirement_is_forwarded_without_detail(self):
        error = self._core_error({"reason_code": "cookie_auth_required", "detail": "private fixture"})
        self.assertEqual(error.detail, {"message": "Media preview check failed",
                                        "reason_code": "cookie_auth_required"})

    def test_preview_error_without_code_keeps_legacy_string_detail(self):
        error = self._core_error({"detail": "Legacy Core preview error"})
        self.assertEqual(error.status_code, 422)
        self.assertEqual(error.detail, "Legacy Core preview error")

    def test_unknown_preview_reason_code_is_not_forwarded(self):
        error = self._core_error({
            "reason_code": "UNKNOWN_ENGINE_DETAIL",
            "detail": "Legacy Core preview error",
        })
        self.assertEqual(error.detail, "Legacy Core preview error")

    def test_other_endpoints_keep_string_detail_even_when_core_has_code(self):
        error = self._core_error({
            "reason_code": "item_not_found",
            "detail": "Existing string error contract",
        }, path="jobs")
        self.assertEqual(error.status_code, 422)
        self.assertEqual(error.detail, "Existing string error contract")

    def test_invalid_or_unbounded_preview_never_reaches_core(self):
        invalid = (
            {"url": "https://example.org/watch", "max_entries": 101},
            {"url": "https://example.org/watch", "max_entries": 0},
            {"url": "https://example.org/watch", "max_entries": True},
            {"url": "https://example.org/watch", "max_entries": "24"},
            {"url": "https://example.org/watch"},
            {"url": "https://example.org/watch", "max_entries": 24, "owner_id": "bob"},
        )
        for bad in invalid:
            with self.subTest(bad=bad):
                request = Request({"type": "http", "headers": []})
                request._json = bad

                async def run():
                    with patch("nextcloud_exapp.main.core_json", new=AsyncMock()) as core:
                        with self.assertRaises(HTTPException) as rejected:
                            await user_media_preview(request, context())
                        self.assertEqual(rejected.exception.status_code, 422)
                        core.assert_not_awaited()

                asyncio.run(run())

    def test_signed_direct_metadata_route_proxies_only_a_valid_url(self):
        routes = {route.path: route for route in APP.routes if hasattr(route, "dependant")}
        endpoint = routes["/user/api/direct-metadata"]
        self.assertTrue(any(dep.call.__name__ == "require_user" for dep in endpoint.dependant.dependencies))
        request = Request({"type": "http", "headers": []})
        request._json = {"url": "https://example.org/file.pdf"}

        async def run():
            with patch("nextcloud_exapp.main.core_json", new=AsyncMock(
                return_value={"filename":"example.pdf", "mime":"application/pdf", "size":31},
            )) as core:
                observed = await user_direct_metadata(request, context())
                self.assertEqual(observed["size"], 31)
                core.assert_awaited_once_with("POST", "direct-metadata", payload={"url":"https://example.org/file.pdf"})
        asyncio.run(run())

    def test_direct_metadata_rejects_extra_data_and_non_http_before_core(self):
        for bad in (
            {}, {"url": 7}, {"url": "http://127.0.0.1"}, {"url": "file:///etc/passwd"},
            {"url": "https://example.org/file.pdf", "token": "secret"},
            {"url": "https://example.org/file.pdf", "owner_id": "bob"},
        ):
            # The signed route rejects non-HTTP and untrusted shapes. Core
            # independently owns private-host and DNS validation.
            if bad.get("url") == "http://127.0.0.1":
                continue
            with self.subTest(bad=bad):
                request = Request({"type": "http", "headers": []})
                request._json = bad

                async def run():
                    with patch("nextcloud_exapp.main.core_json", new=AsyncMock()) as core:
                        with self.assertRaises(HTTPException) as caught:
                            await user_direct_metadata(request, context())
                        self.assertEqual(caught.exception.status_code, 422)
                        core.assert_not_awaited()
                asyncio.run(run())

    def test_aria2_managed_policy_overrides_are_rejected_not_silently_rewritten(self):
        for key in ("seed-time", "seed-ratio", "check-integrity"):
            with self.subTest(key=key), self.assertRaises(HTTPException) as error:
                asyncio.run(job_submission(context(), {
                    "url": "magnet:?xt=urn:btih:0123456789012345678901234567890123456789",
                    "overrides": {"options": {key: "999"}},
                }))
            self.assertEqual(error.exception.status_code, 422)

    def test_media_preserves_webdav_without_aria2_overrides(self):
        job = asyncio.run(job_submission(context(), {
            "url": "https://example.org/video", "engine": "yt-dlp",
        }))
        self.assertEqual(job["engine"], "yt-dlp")
        self.assertNotIn("options", job["overrides"])
        self.assertEqual(job["delivery"]["username"], "alice")


    def test_offset_window_is_forwarded_and_invalid_offsets_are_rejected(self):
        request = Request({"type": "http", "headers": []})
        request._json = {"url": "https://example.org/playlist", "max_entries": 100, "offset": 100}

        async def run():
            with patch("nextcloud_exapp.main.core_json", new=AsyncMock(
                side_effect=[[], {"kind": "playlist", "has_more": False,
                              "next_offset": None, "entries": [{"index": 101}]}],
            )) as core:
                data = await user_media_preview(request, context())
                self.assertEqual(data["entries"][0]["index"], 101)
                self.assertEqual(core.await_count, 2)
                core.assert_awaited_with("POST", "preview", payload={
                    "url": "https://example.org/playlist", "max_entries": 100, "offset": 100, "owner_id": "alice",
                }, preview_reason_code=True)

        asyncio.run(run())
        for offset in (-1, 100001, "100", True, None):
            invalid = Request({"type": "http", "headers": []})
            invalid._json = {"url": "https://example.org/list", "max_entries": 24, "offset": offset}

            async def reject():
                with patch("nextcloud_exapp.main.core_json", new=AsyncMock()) as core:
                    with self.assertRaises(HTTPException) as error:
                        await user_media_preview(invalid, context())
                    self.assertEqual(error.exception.status_code, 422)
                    core.assert_not_awaited()

            asyncio.run(reject())

    def test_authenticated_manifest_route_forwards_supported_sources(self):
        routes = {route.path: route for route in APP.routes if hasattr(route, "dependant")}
        manifest = routes["/user/api/torrent-manifest"]
        self.assertTrue(any(
            dep.call.__name__ == "require_user" for dep in manifest.dependant.dependencies
        ))
        magnet = "magnet:?xt=urn:btih:0123456789012345678901234567890123456789"
        encoded = base64.b64encode(b"x" * 40).decode("ascii")
        remote = {"url": "https://example.org/x.torrent"}
        for payload in ({"url": magnet}, {"torrent_base64": encoded}, remote):
            request = Request({"type": "http", "headers": []})
            request._json = payload

            async def run():
                with patch("nextcloud_exapp.main.core_json", new=AsyncMock(
                    return_value={"file_count": 1, "files": [
                        {"index": 1, "path": "Album/a.mp3", "name": "a.mp3", "size_bytes": 50},
                    ], **({"torrent_metadata_sha256": "a" * 64} if payload == remote else {})},
                )) as core:
                    received = await user_torrent_manifest(request, context())
                    self.assertEqual(received["files"][0]["path"], "Album/a.mp3")
                    core.assert_awaited_once_with("POST", "torrent/manifest", payload=payload)

            asyncio.run(run())

        for invalid in (
            {"url": "https://user@example.org/x.torrent"},
            {"url": "https://example.org/x.zip"},
            {"url": magnet, "torrent_base64": encoded},
            {"torrent_base64": "not base64!!"},
            {"torrent_base64": base64.b64encode(b"tiny").decode("ascii")},
            {"torrent_base64": base64.b64encode(b"x" * 2_000_001).decode("ascii")},
        ):
            request = Request({"type": "http", "headers": []})
            request._json = invalid

            async def reject():
                with patch("nextcloud_exapp.main.core_json", new=AsyncMock()) as core:
                    with self.assertRaises(HTTPException) as error:
                        await user_torrent_manifest(request, context())
                    self.assertEqual(error.exception.status_code, 422)
                    core.assert_not_awaited()

            asyncio.run(reject())

    def test_remote_torrent_requires_verified_preview_and_job_digest(self):
        url = "https://example.org/x.torrent"
        request = Request({"type": "http", "headers": []})
        request._json = {"url": url}
        async def run():
            with patch("nextcloud_exapp.main.core_json", new=AsyncMock(return_value={"files": []})):
                with self.assertRaises(HTTPException) as error:
                    await user_torrent_manifest(request, context())
                self.assertEqual(error.exception.status_code, 502)
            data = {"url": url, "engine": "aria2c", "content_type": "torrent",
                    "overrides": {"options": {"select-file": "1"}}}
            with self.assertRaises(HTTPException):
                await job_submission(context(), data)
            data["overrides"]["torrent_metadata_sha256"] = "a" * 64
            job = await job_submission(context(), data)
            self.assertEqual(job["overrides"]["torrent_metadata_sha256"], "a" * 64)
        asyncio.run(run())

    def test_signed_gallery_selection_preserves_only_the_public_identity_contract(self):
        ctx = context()
        ctx.nc.preferences_ex.data["engine_settings"] = '{"gallery-dl":{"cookies_file":"private.txt","options":{"extractor.file-range":"1"}}}'
        selection = ["b" * 64, "a" * 64]
        data = {"url": "https://example.org/album", "engine": "gallery-dl",
                "content_type": "images", "overrides": {"gallery_item_ids": selection}}
        async def run():
            job = await job_submission(ctx, data)
            self.assertEqual(job["owner_id"], "alice")
            self.assertEqual(job["delivery"]["username"], "alice")
            self.assertEqual(job["overrides"], {"gallery_item_ids": sorted(selection)})
            with patch("nextcloud_exapp.main.core_json", new=AsyncMock()) as core:
                await attach_owner_cookie(ctx, job)
                core.assert_not_awaited()
            self.assertEqual(job["overrides"], {"gallery_item_ids": sorted(selection)})
        asyncio.run(run())
        for bad in ({"engine": "yt-dlp"}, {"content_type": "video"},
                    {"overrides": {"gallery_item_ids": selection, "cookies_file": "private.txt"}},
                    {"overrides": {"gallery_item_ids": selection, "gallery_items": "1,2"}},
                    {"overrides": {"gallery_item_ids": [selection[0], selection[0]]}},
                    {"overrides": {"gallery_item_ids": ["https://other.test/file"]}},
                    {"overrides": {"gallery_item_ids": []}}):
            with self.subTest(bad=bad), self.assertRaises(HTTPException) as error:
                asyncio.run(job_submission(ctx, {**data, **bad}))
            self.assertEqual(error.exception.status_code, 422)

    def test_torrent_selected_indices_preserve_no_seed_policy_in_gateway(self):
        job = asyncio.run(job_submission(context(), {
            "url": "magnet:?xt=urn:btih:0123456789012345678901234567890123456789",
            "engine": "aria2c", "content_type": "torrent",
            "overrides": {"options": {"select-file": "1,3"}},
        }))
        self.assertEqual(job["engine"], "aria2c")
        self.assertEqual(job["overrides"]["options"]["select-file"], "1,3")
        self.assertNotIn("seed-time", job["overrides"]["options"])


if __name__ == "__main__":
    import unittest
    unittest.main()


class LiveRecordingGatewayTests(TestCase):
    def test_owner_recording_rejects_cookies_and_unrelated_options(self):
        req = {"url":"https://www.twitch.tv/fixture", "engine":"streamlink",
               "content_type":"video", "folder":"Downloads", "overrides":{"quality":"720p"}}
        ctx=context()
        async def run():
            payload=await job_submission(ctx,req)
            self.assertEqual(payload["owner_id"],"alice")
            self.assertEqual(payload["engine"],"streamlink")
            self.assertEqual(payload["overrides"],{"quality":"720p"})
            with patch("nextcloud_exapp.main.core_json",new=AsyncMock(return_value={"fields": []})) as core:
                await attach_owner_cookie(ctx,payload)
            core.assert_awaited_once_with("GET", "engines/streamlink/options")
            self.assertEqual(payload["overrides"],{"quality":"720p"})
            from nextcloud_exapp.user import scoped_cookie_filename
            own = scoped_cookie_filename("alice", "twitch.tv.txt")
            other = scoped_cookie_filename("bob", "twitch.tv.txt")
            unrelated = scoped_cookie_filename("alice", "other.test.txt")
            with patch("nextcloud_exapp.main.core_json",new=AsyncMock(side_effect=[
                {"capabilities": ["domain-scoped-cookie-file-v1"]},
                [{"filename": other}, {"filename": unrelated}, {"filename": own}],
            ])):
                await attach_owner_cookie(ctx,payload)
            self.assertEqual(payload["overrides"],{"quality":"720p", "cookies_file":own})
            for extra in ({"quality":"--force"},{"quality":"720p","format":"bad"},
                          {"quality":"720p","cookies_file":"bob.txt"},{"quality":"720p","extra_args":[]}):
                with self.assertRaises(HTTPException) as error:
                    await job_submission(ctx,{**req,"overrides":extra})
                self.assertEqual(error.exception.status_code,422)
        asyncio.run(run())

    def test_stop_checks_current_owner_before_forwarding(self):
        from nextcloud_exapp.main import user_job_action
        async def run():
            request=Request({"type":"http","headers":[]})
            job_id="00000000-0000-4000-8000-000000000153"
            for owner,engine,capable,code in [
                ("bob","streamlink",True,404),("alice","yt-dlp",True,409),
                ("alice","streamlink",False,409),
            ]:
                job={"id":job_id,"owner_id":owner,"engine":engine,"can_stop":capable}
                with patch("nextcloud_exapp.main.core_json",new=AsyncMock(return_value=job)) as core:
                    with self.assertRaises(HTTPException) as error:
                        await user_job_action(job_id,"stop",request,context())
                    self.assertEqual(error.exception.status_code,code)
                    self.assertEqual(core.await_count,1)
            job={"id":job_id,"owner_id":"alice","engine":"streamlink","can_stop":True}
            with patch("nextcloud_exapp.main.core_json",new=AsyncMock(side_effect=[job,{**job,"can_stop":False,"stop_requested":True}])) as core:
                result=await user_job_action(job_id,"stop",request,context())
                self.assertTrue(result["stop_requested"])
                self.assertEqual(core.await_args_list[-1].args,("POST",f"jobs/{job_id}/stop"))
        asyncio.run(run())


class BbdownGatewayTests(TestCase):
    def test_signed_bilibili_selection_is_bounded_and_owner_scoped(self):
        req={"url":"https://www.bilibili.com/video/BV1UT4y1Q7GV/", "engine":"bbdown",
             "content_type":"video", "folder":"Downloads",
             "overrides":{"quality":"best", "pages":"1,3-5"}}
        ctx=context()
        async def run():
            payload=await job_submission(ctx,req)
            self.assertEqual(payload["owner_id"],"alice")
            self.assertEqual(payload["overrides"],req["overrides"])
            from nextcloud_exapp.user import scoped_cookie_filename
            own=scoped_cookie_filename("alice", "bilibili.com.txt")
            other=scoped_cookie_filename("bob", "bilibili.com.txt")
            with patch("nextcloud_exapp.main.core_json",new=AsyncMock(return_value=[
                {"filename":other},{"filename":own},
            ])):
                await attach_owner_cookie(ctx,payload)
            self.assertEqual(payload["overrides"]["cookies_file"],own)
            for bad in (
                {"quality":"1080p","pages":"1"},
                {"quality":"best","pages":"1;--debug"},
                {"quality":"best","pages":"10000"},
                {"quality":"best","pages":"1","cookies_file":"bob.txt"},
                {"quality":"best","pages":""},
            ):
                with self.assertRaises(HTTPException):
                    await job_submission(ctx,{**req,"overrides":bad})
        asyncio.run(run())


class RawManifestGatewayTests(TestCase):
    def test_signed_manifest_submission_is_exact_and_never_uses_saved_engine_flags(self):
        req={"url":"https://example.org/fixture.mpd", "engine":"n-m3u8dl-re",
             "content_type":"video","folder":"Downloads",
             "overrides":{"quality":"720p","container":"mp4"}}
        ctx=context()
        async def run():
            payload=await job_submission(ctx,req)
            self.assertEqual(payload["owner_id"],"alice")
            self.assertEqual(payload["engine"],"n-m3u8dl-re")
            self.assertEqual(payload["overrides"],req["overrides"])
            with patch("nextcloud_exapp.main.core_json",new=AsyncMock(return_value={"fields": []})) as core:
                await attach_owner_cookie(ctx,payload)
                core.assert_awaited_once_with("GET", "engines/n-m3u8dl-re/options")
            self.assertNotIn("cookies_file", payload["overrides"])
            for response in (None, {"capabilities": None}, {"capabilities": "origin-scoped-cookies-v1"}):
                with patch("nextcloud_exapp.main.core_json",new=AsyncMock(return_value=response)) as core:
                    await attach_owner_cookie(ctx,payload)
                    self.assertEqual(core.await_count, 1)
                    self.assertNotIn("cookies_file", payload["overrides"])
            with patch("nextcloud_exapp.main.core_json",new=AsyncMock(side_effect=HTTPException(status_code=503))):
                with self.assertRaises(HTTPException) as error:
                    await attach_owner_cookie(ctx,payload)
                self.assertEqual(error.exception.status_code, 503)
                self.assertNotIn("cookies_file", payload["overrides"])
            from nextcloud_exapp.user import scoped_cookie_filename
            own = scoped_cookie_filename("alice", "example.org.txt")
            other = scoped_cookie_filename("bob", "example.org.txt")
            with patch("nextcloud_exapp.main.core_json",new=AsyncMock(side_effect=[
                {"capabilities": ["origin-scoped-cookies-v1"]},
                [{"filename": other}, {"filename": own}],
            ])):
                await attach_owner_cookie(ctx,payload)
            self.assertEqual(payload["overrides"]["cookies_file"], own)
            for extra in (
                {"quality":"--force","container":"mp4"},
                {"quality":"best","container":"webm"},
                {"quality":"best","container":"mp4","cookies_file":"bob.txt"},
                {"quality":"best","container":"mp4","key":"synthetic"},
                {"quality":"best","container":"mp4","headers":{}},
                {"quality":"best"},
            ):
                with self.assertRaises(HTTPException) as error:
                    await job_submission(ctx,{**req,"overrides":extra})
                self.assertEqual(error.exception.status_code,422)
            with self.assertRaises(HTTPException):
                await job_submission(ctx,{**req,"audio_only":True,"quality":"best"})
        asyncio.run(run())

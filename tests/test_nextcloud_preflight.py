from __future__ import annotations

import json
import unittest
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener
from unittest.mock import patch

from scripts.nextcloud_preflight import (
    PreflightClient, PreflightError, parse_dav_length, run_preflight, validate_dav_collection, validate_folder,
)

TARGET = "https://example.test/cloud/remote.php/dav/files/user/Downloads/probe.bin"
DAV_SIZE = (
    b'<?xml version="1.0"?>'
    b'<d:multistatus xmlns:d="DAV:"><d:response><d:href>__FILE__</d:href><d:propstat>'
    b'<d:prop><d:getcontentlength>38</d:getcontentlength></d:prop>'
    b'<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response></d:multistatus>'
)


class FakeResponse:
    def __init__(self, status: int, data: bytes = b""):
        self.status = status
        self.data = data

    def read(self, size=-1):
        return self.data if size < 0 else self.data[:size]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class FakeOpener:
    def __init__(self):
        self.calls = []
        self.payload = None
        self.bad_size = False
        self.fail_put = False

    def open(self, req, timeout):
        method, url = req.get_method(), req.full_url
        self.calls.append((method, url, dict(req.headers)))
        if method == "GET" and url.endswith("/status.php"):
            assert "Authorization" not in req.headers
            return FakeResponse(200, json.dumps({"installed": True, "versionstring": "35.0.2", "maintenance": False}).encode())
        assert req.get_header("Authorization") == "Basic dXNlcjpzZWNyZXQ="
        if method == "PROPFIND" and url.endswith("/probe.bin"):
            size = len(self.payload or b"") + (1 if self.bad_size else 0)
            return FakeResponse(207, DAV_SIZE.replace(b"__FILE__", urlsplit(url).path.encode()).replace(b">38<", f">{size}<".encode()))
        if method == "PROPFIND":
            assert b"<d:resourcetype/>" in req.data
            folder_url = urlsplit(url).path
            xml = (
                "<d:multistatus xmlns:d='DAV:'><d:response>"
                "<d:href>" + folder_url + "</d:href>"
                "<d:propstat><d:prop><d:resourcetype><d:collection/>"
                "</d:resourcetype></d:prop><d:status>HTTP/1.1 200 OK</d:status>"
                "</d:propstat></d:response></d:multistatus>"
            )
            return FakeResponse(207, xml.encode())
        if method == "MKCOL":
            return FakeResponse(201)
        if method == "PUT":
            if self.fail_put:
                raise HTTPError(url, 500, "failed", {}, None)
            self.payload = req.data
            return FakeResponse(201)
        if method == "GET":
            return FakeResponse(200, self.payload or b"")
        if method == "DELETE":
            return FakeResponse(204)
        raise AssertionError((method, url))


def client():
    result = PreflightClient("https://example.test/cloud", "user", "secret")
    fake = FakeOpener()
    result._opener = fake
    return result, fake


class PreflightTests(unittest.TestCase):
    def test_response_body_is_bounded_before_parsing(self):
        from scripts.nextcloud_preflight import MAX_RESPONSE_BYTES
        runner, fake = client()
        for method, status in (("GET", 200), ("PROPFIND", 207)):
            response = FakeResponse(status, b"x" * (MAX_RESPONSE_BYTES + 10))
            with self.subTest(method=method), patch.object(fake, "open", return_value=response), patch.object(
                response, "read", wraps=response.read
            ) as read:
                with self.assertRaisesRegex(PreflightError, "size limit"):
                    runner.request(method, runner.dav_url, expected=(status,))
                read.assert_called_once_with(MAX_RESPONSE_BYTES + 1)

    def test_response_at_limit_is_accepted(self):
        from scripts.nextcloud_preflight import MAX_RESPONSE_BYTES
        runner, fake = client()
        payload = b"x" * MAX_RESPONSE_BYTES
        with patch.object(fake, "open", return_value=FakeResponse(200, payload)):
            self.assertEqual(runner.request("GET", runner.dav_url), payload)

    def test_read_only_does_not_mutate_files(self):
        runner, fake = client()
        result = run_preflight(runner, folder="Downloads")
        self.assertEqual(result["webdav_read"], "passed")
        self.assertEqual(result["webdav_write"], "not tested")
        self.assertEqual(result["nextcloud"]["version"], "35.0.2")
        self.assertEqual([call[0] for call in fake.calls], ["GET", "PROPFIND"])
        self.assertTrue(fake.calls[-1][1].endswith("/remote.php/dav/files/user/Downloads"))

    def test_write_is_verified_and_cleans_up(self):
        runner, fake = client()
        result = run_preflight(runner, folder="Media/Downloads", write_test=True)
        self.assertTrue(result["webdav_write"]["sha256_verified"])
        self.assertTrue(result["webdav_write"]["cleaned_up"])
        methods = [call[0] for call in fake.calls]
        self.assertEqual(methods, ["GET", "PROPFIND", "MKCOL", "PUT", "PROPFIND", "GET", "DELETE", "DELETE"])
        self.assertIn("/Media/Downloads/.downloader-preflight-", fake.calls[2][1])

    def test_bad_size_cleans_up(self):
        runner, fake = client()
        fake.bad_size = True
        with self.assertRaisesRegex(PreflightError, "size mismatch"):
            run_preflight(runner, write_test=True)
        self.assertEqual([call[0] for call in fake.calls][-2:], ["DELETE", "DELETE"])

    def test_put_error_still_removes_probe_directory(self):
        runner, fake = client()
        fake.fail_put = True
        with self.assertRaisesRegex(PreflightError, "HTTP 500"):
            run_preflight(runner, write_test=True)
        self.assertEqual([call[0] for call in fake.calls][-1], "DELETE")

    def test_folder_segments_cannot_escape_destination(self):
        for folder in ("..", "hello/../world", "./hello", "hello//world", "/root", "root/", "root\\nested"):
            with self.subTest(folder=folder), self.assertRaises(PreflightError):
                validate_folder(folder)
        self.assertEqual(validate_folder("Photos/2026"), ["Photos", "2026"])

    def test_webdav_preflight_ignores_ambient_proxy_environment(self):
        with patch.dict("os.environ", {
            "HTTPS_PROXY": "http://untrusted-proxy.invalid:8080",
            "HTTP_PROXY": "http://untrusted-proxy.invalid:8080",
            "ALL_PROXY": "socks5://untrusted-proxy.invalid:1080",
        }), patch("scripts.nextcloud_preflight.build_opener", wraps=build_opener) as factory:
            PreflightClient("https://example.test/cloud", "user", "secret")
        # urllib omits an empty ProxyHandler from opener.handlers; inspect the
        # explicit handler passed to its factory instead.
        self.assertIsInstance(factory.call_args.args[0], ProxyHandler)
        self.assertEqual(factory.call_args.args[0].proxies, {})

    def test_url_requires_https_and_never_embeds_credentials(self):
        with self.assertRaises(PreflightError):
            PreflightClient("http://example.test", "user", "secret")
        with self.assertRaises(PreflightError):
            PreflightClient("https://user:secret@example.test", "user", "secret")
        self.assertEqual(PreflightClient("http://localhost:8080", "user", "secret", allow_http=True).dav_url,
                         "http://localhost:8080/remote.php/dav/files/user")

    def test_request_never_sends_credentials_to_another_origin(self):
        runner, fake = client()
        for url in (
            "https://other.invalid/cloud",
            "http://example.test/cloud",
            "https://example.test:444/cloud",
            "https://example.test@other.invalid/cloud",
            "https://example.test/cloud#fragment",
        ):
            with self.subTest(url=url), self.assertRaisesRegex(PreflightError, "outside"):
                runner.request("GET", url)
        self.assertEqual(fake.calls, [])

    def test_read_access_rejects_misleading_multistatus(self):
        target = "https://example.test/cloud/remote.php/dav/files/user/Downloads"
        valid = (
            "<d:multistatus xmlns:d='DAV:'><d:response>"
            "<d:href>/cloud/remote.php/dav/files/user/Downloads/</d:href>"
            "<d:propstat><d:prop><d:resourcetype><d:collection/>"
            "</d:resourcetype></d:prop><d:status>HTTP/1.1 200 OK</d:status>"
            "</d:propstat></d:response></d:multistatus>"
        ).encode()
        validate_dav_collection(valid, target)
        for invalid in (
            valid.replace(b"Downloads/", b"Different/"),
            valid.replace(b"200 OK", b"404 Not Found"),
            valid.replace(b"<d:collection/>", b""),
            b"<d:multistatus xmlns:d='DAV:'/>",
            b"not XML",
        ):
            with self.subTest(invalid=invalid[:40]), self.assertRaises(PreflightError):
                validate_dav_collection(invalid, target)

    def test_webdav_response_must_match_exact_uploaded_file(self):
        valid = DAV_SIZE.replace(b"__FILE__", urlsplit(TARGET).path.encode())
        unrelated = DAV_SIZE.replace(b"__FILE__", b"/unrelated/probe.bin")
        with self.assertRaises(PreflightError):
            parse_dav_length(unrelated, TARGET)
        with self.assertRaises(PreflightError):
            parse_dav_length(valid.replace(b"200 OK", b"403 Forbidden"), TARGET)
        reply = valid.split(b"<d:response>", 1)[1].split(b"</d:response>", 1)[0]
        duplicate = valid.replace(
            b"</d:multistatus>",
            b"<d:response>" + reply + b"</d:response></d:multistatus>",
        )
        with self.assertRaises(PreflightError):
            parse_dav_length(duplicate, TARGET)
        with self.assertRaises(PreflightError):
            parse_dav_length(b"x" * 1_000_001, TARGET)

    def test_webdav_metadata_must_be_successful(self):
        self.assertEqual(parse_dav_length(DAV_SIZE.replace(b"__FILE__", urlsplit(TARGET).path.encode()), TARGET), 38)
        with self.assertRaises(PreflightError):
            parse_dav_length(b"<invalid", TARGET)
        with self.assertRaises(PreflightError):
            parse_dav_length(DAV_SIZE.replace(b"__FILE__", urlsplit(TARGET).path.encode()).replace(b"200 OK", b"404 Not Found"), TARGET)


if __name__ == "__main__":
    unittest.main()

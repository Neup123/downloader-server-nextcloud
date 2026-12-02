"""Offline contracts for the disposable AppAPI diagnostic collector."""
import io
import json
import unittest
from types import SimpleNamespace
from contextlib import redirect_stdout
from unittest.mock import patch

from appapi_diagnostic_summary import BrowserTrace, PROXY_PREFIX, PROXY_ROUTES, main, proxy_route, request_key, summarize


class AppApiDiagnosticTests(unittest.TestCase):
    def test_proxy_exception_matches_without_bridge_marker(self):
        record = {
            "app": "app_api", "method": "GET",
            "url": "/index.php/apps/app_api/proxy/downloader-server-nextcloud/user/api/settings?secret=fixture-secret",
            "message": "Error during request to ExApp downloader-server-nextcloud: cURL error 56: fixture-secret",
            "exception": {"Exception": "GuzzleHttp\\Exception\\ConnectException",
                          "Message": "fixture-secret", "Trace": ["fixture-secret"]},
            "reqId": "fixtureRequest123", "time": "2026-11-29T20:58:12+00:00",
            "user": "fixture-secret",
        }
        result = summarize(record)
        self.assertEqual(result["source"], "appapi")
        self.assertEqual(result["route"], "settings")
        self.assertEqual(result["curl_code"], 56)
        self.assertEqual(result["exception"], "GuzzleHttp\\Exception\\ConnectException")
        self.assertEqual(result["request"], request_key("fixtureRequest123"))
        self.assertNotIn("fixture-secret", json.dumps(result))
        self.assertNotIn("fixtureRequest123", json.dumps(result))

    def test_me_route_and_exapp_warning_without_proxy_url(self):
        self.assertEqual(summarize({"url": "/apps/app_api/proxy/downloader-server-nextcloud/user/api/me"})["route"], "me")
        warning = summarize({"app": "app_api", "message": "Error during request to ExApp downloader-server-nextcloud: cURL error 7"})
        self.assertEqual(warning["route"], "other")
        self.assertEqual(warning["curl_code"], 7)
        self.assertTrue(warning["exapp_warning"])

    def test_unrelated_records_and_malformed_identifiers(self):
        self.assertIsNone(summarize({"app": "app_api", "url": "/unrelated", "message": "other app"}))
        self.assertIsNone(summarize({"app": "files", "url": "/apps/app_api/proxy/downloader-server-nextcloud/user/api/settings-extra"}))
        self.assertIsNone(summarize([]))
        self.assertIsNone(request_key("raw secret/token"))
        self.assertIsNone(request_key(None))
        self.assertEqual(request_key("fixtureRequest123"), request_key("fixtureRequest123"))
        self.assertNotEqual(request_key("fixtureRequest123"), request_key("fixtureRequest124"))

    def test_unknown_fields_do_not_escape(self):
        record = {"app": "downloader_bridge", "url": "/private/fixture-secret",
                  "method": "fixture-secret", "reqId": "fixture secret",
                  "exception": {"Exception": "fixture-secret"},
                  "time": "fixture-secret", "message": "fixture-secret"}
        result = summarize(record)
        self.assertEqual(result["route"], "other")
        self.assertEqual(result["exception"], "other")
        self.assertEqual(result["method"], "other")
        self.assertIsNone(result["time"])
        self.assertNotIn("fixture-secret", json.dumps(result))

    def test_stream_counts_and_never_echoes_invalid_lines(self):
        out = io.StringIO()
        data = 'invalid fixture-secret\n{"app":"unrelated"}\n{"app":"downloader_bridge"}\n'
        with patch("sys.stdin", io.StringIO(data)), redirect_stdout(out):
            main()
        self.assertIn("matched=1 malformed=1", out.getvalue())
        self.assertNotIn("fixture-secret", out.getvalue())

    def test_exact_four_routes_and_queries(self):
        for name in PROXY_ROUTES:
            with self.subTest(name=name):
                url = "/index.php" + PROXY_PREFIX + name + "?secret=fixture-secret"
                self.assertEqual(proxy_route(url), name)
                self.assertEqual(proxy_route("http://localhost" + url), name)
                row = summarize({"url": url, "method": "GET"})
                self.assertEqual(row["route"], name)
                self.assertNotIn("fixture-secret", json.dumps(row))
        self.assertIsNone(proxy_route(PROXY_PREFIX + "jobs/123"))
        self.assertIsNone(proxy_route(PROXY_PREFIX + "cookies/fixture-secret"))
        self.assertIsNone(proxy_route("/other/user/api/settings"))
        self.assertIsNone(proxy_route(None))

    def test_browser_finished_http_errors_and_no_response_abort(self):
        class Request:
            def __init__(self, name, failure=None, method="GET"):
                self.url = "http://localhost" + PROXY_PREFIX + name + "?fixture-secret=1"
                self.failure = failure
                self.method = method
        rows = []
        trace = BrowserTrace(rows.append)
        trace.phase = "fixture"
        a, b = Request("cookies"), Request("jobs", "net::ERR_ABORTED")
        trace.started(a)
        trace.started(b)
        trace.response(SimpleNamespace(request=a, status=500,
                                        headers={"x-request-id": "fixtureRequest123"}))
        trace.finished(a)
        trace.failed(b)
        self.assertEqual([row["sequence"] for row in rows], [1, 2])
        self.assertEqual((rows[0]["outcome"], rows[0]["http_status"], rows[0]["request"]),
                         ("finished", 500, request_key("fixtureRequest123")))
        self.assertEqual((rows[1]["outcome"], rows[1]["http_status"], rows[1]["request"]),
                         ("aborted", None, None))
        self.assertEqual(rows[1]["transport"], "net::ERR_ABORTED")
        self.assertFalse(trace.pending)
        self.assertNotIn("fixture-secret", json.dumps(rows))
        self.assertNotIn("fixtureRequest123", json.dumps(rows))

    def test_cache_provenance_is_route_scoped_and_redacted(self):
        class CDP:
            def __init__(self):
                self.handlers = {}
                self.sent = []
            def send(self, name):
                self.sent.append(name)
            def on(self, name, callback):
                self.handlers[name] = callback
        class Context:
            def __init__(self):
                self.cdp = CDP()
            def new_cdp_session(self, page):
                return self.cdp
        class Page:
            def __init__(self):
                self.context = Context()
                self.handlers = {}
            def on(self, name, callback):
                self.handlers[name] = callback
        rows = []
        trace = BrowserTrace(rows.append)
        page = Page()
        trace.attach(page)
        self.assertEqual(page.context.cdp.sent, ["Network.enable"])
        callback = page.context.cdp.handlers["Network.responseReceived"]
        callback({"response": {
            "url": "https://nc.invalid" + PROXY_PREFIX + "jobs?token=fixture-secret",
            "status": 500, "fromDiskCache": True, "fromServiceWorker": False,
            "fromPrefetchCache": False,
            "headers": {"x-request-id": "fixtureRequest123",
                        "Cache-Control": "private, max-age=0", "Content-Type": "application/json; charset=utf-8",
                        "Age": "0", "Set-Cookie": "fixture-secret"},
        }})
        callback({"response": {
            "url": "https://nc.invalid" + PROXY_PREFIX + "settings-extra",
            "status": 200, "fromDiskCache": False, "headers": {},
        }})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["route"], "jobs")
        self.assertEqual(rows[0]["status"], 500)
        self.assertTrue(rows[0]["from_disk_cache"])
        self.assertEqual(rows[0]["request"], request_key("fixtureRequest123"))
        self.assertEqual(rows[0]["cache_headers"],
                         {"cache-control": "private, max-age=0", "age": "0",
                          "content-type": "application/json; charset=utf-8"})
        self.assertNotIn("fixture-secret", json.dumps(rows))
        self.assertNotIn("fixtureRequest123", json.dumps(rows))

    def test_browser_body_failure_after_headers_and_exclusions(self):
        class Request:
            url = PROXY_PREFIX + "settings"
            method = "GET"
            failure = "net::ERR_CONNECTION_RESET"
        req = Request()
        rows = []
        trace = BrowserTrace(rows.append)
        trace.started(req)
        trace.response(SimpleNamespace(request=req, status=200,
                                        headers={"x-request-id": "fixtureRequest124"}))
        trace.failed(req)
        trace.finished(req)  # no duplicate terminal event
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["outcome"], "failed")
        self.assertEqual(rows[0]["http_status"], 200)
        self.assertEqual(rows[0]["request"], request_key("fixtureRequest124"))
        req.method = "PUT"
        trace.started(req)
        trace.failed(req)
        self.assertEqual(len(rows), 1)


if __name__ == "__main__":
    unittest.main()

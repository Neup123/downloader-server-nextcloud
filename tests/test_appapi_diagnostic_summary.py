"""Offline contracts for the disposable AppAPI diagnostic collector."""
import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from appapi_diagnostic_summary import main, request_key, summarize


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


if __name__ == "__main__":
    unittest.main()
